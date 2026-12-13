/* No persistent credentials or network calls. Websites reach this script only for passkeys,
 * after the user turned them on, through passkeys-relay.js. */
const api = typeof browser === "undefined" ? chrome : browser;
const HOST = "app.localpassword.browser";
// Safari has no helper program: it hands each native message to the extension inside the
// Local Password Mac app, which answers it once.
const SAFARI = api.runtime.getURL("").startsWith("safari-web-extension:");

function fillDocument(origin, username, password) {
  if (window.top !== window || location.origin !== origin || location.protocol !== "https:") return false;
  const visible = el => !el.disabled && !el.readOnly && el.getClientRects().length > 0;
  const passwords = [...document.querySelectorAll('input[type="password"]')].filter(visible);
  // Ambiguous forms and password-change pages require manual entry.
  if (passwords.length !== 1 || passwords[0].autocomplete === "new-password") return false;
  const passwordInput = passwords[0];
  const scope = passwordInput.form || document;
  const usernames = [...scope.querySelectorAll('input')].filter(el =>
    visible(el) && ["text", "email"].includes(el.type) &&
    !["one-time-code", "new-password"].includes(el.autocomplete));
  const marked = usernames.filter(el => el.autocomplete === "username");
  const usernameInput = marked.length === 1 ? marked[0] : (usernames.length === 1 ? usernames[0] : null);
  if (username && !usernameInput) return false;
  const setValue = (el, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, value);
    el.dispatchEvent(new Event("input", {bubbles: true}));
    el.dispatchEvent(new Event("change", {bubbles: true}));
  };
  if (usernameInput && username) setValue(usernameInput, username);
  setValue(passwordInput, password);
  return true;
}

let activeRequest = null;
const REQUEST_TIMEOUT_MS = 120000;
// Passkeys need access to every site, which the user grants only when turning them on.
const PASSKEY_ORIGINS = ["https://*/*", "http://localhost/*"];
const PASSKEY_SCRIPTS = [
  {id: "passkeys-page", js: ["passkeys-page.js"], world: "MAIN"},
  {id: "passkeys-relay", js: ["passkeys-relay.js"]}
].map(script => ({...script, matches: PASSKEY_ORIGINS, runAt: "document_start", allFrames: false}));
let passkeyActive = false;

function nativeLogin(request, origin) {
  return nativeRequest(request, {version: 1, action: "fill", origin});
}

function nativeRequest(request, message) {
  return new Promise(resolve => {
    let port;
    let settled = false;
    const finish = result => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (port) {
        port.onMessage.removeListener(onMessage);
        port.onDisconnect.removeListener(onDisconnect);
        try { port.disconnect(); } catch {}
      }
      resolve(result);
    };
    const onMessage = result => finish(result);
    const onDisconnect = closed => {
      // Chrome reports a failed connection in runtime.lastError, Firefox in the port's own
      // error property. Read lastError either way so a closed host leaves no unchecked error.
      const lastError = api.runtime.lastError;
      const failed = lastError || closed?.error;
      finish({ok: false, error: failed ? "connection_failed" : "cancelled"});
    };
    const timer = setTimeout(() => {
      request.cancelled = true;
      if (activeRequest === request) activeRequest = null;
      finish({ok: false, error: "timed_out"});
    }, REQUEST_TIMEOUT_MS);
    request.abort = () => finish({ok: false, error: "cancelled"});
    if (SAFARI) {
      // A reply that arrives after a cancel or the time limit finds the request settled and is dropped.
      Promise.resolve()
        .then(() => api.runtime.sendNativeMessage(HOST, message))
        .then(finish, () => finish({ok: false, error: "safari_unreachable"}));
      return;
    }
    try {
      port = api.runtime.connectNative(HOST);
      port.onMessage.addListener(onMessage);
      port.onDisconnect.addListener(onDisconnect);
      port.postMessage(message);
    } catch { finish({ok: false, error: "connection_failed"}); }
  });
}

async function passkeysEnabled() {
  if (SAFARI || !api.permissions || !api.scripting?.registerContentScripts) return false;
  try { return await api.permissions.contains({origins: PASSKEY_ORIGINS}); } catch { return false; }
}

/** Register the passkey scripts while the user allows them, and remove them otherwise. */
async function syncPasskeyScripts() {
  if (SAFARI || !api.scripting?.registerContentScripts) return;
  const enabled = await passkeysEnabled();
  let registered = [];
  try { registered = await api.scripting.getRegisteredContentScripts({ids: PASSKEY_SCRIPTS.map(s => s.id)}); } catch {}
  const have = new Set(registered.map(script => script.id));
  if (enabled) {
    const missing = PASSKEY_SCRIPTS.filter(script => !have.has(script.id));
    if (missing.length) await api.scripting.registerContentScripts(missing).catch(() => {});
  } else if (have.size) {
    await api.scripting.unregisterContentScripts({ids: [...have]}).catch(() => {});
  }
}

/** The page's origin as the browser reports it; never what the page says about itself. */
function senderOrigin(sender) {
  try {
    const origin = sender.origin && sender.origin !== "null" ? sender.origin : new URL(sender.url).origin;
    const url = new URL(origin);
    if (url.protocol === "https:" || (url.protocol === "http:" && url.hostname === "localhost")) return url.origin;
  } catch {}
  return null;
}

function answerPasskey(message, sender, respond) {
  const reply = result => { try { respond(result); } catch {} };
  (async () => {
    if (!["create", "get"].includes(message.kind) || typeof message.options !== "object" || message.options === null) {
      return {ok: false, error: "request_failed"};
    }
    if (sender.frameId !== 0 || !(await passkeysEnabled())) return {ok: false, error: "request_failed"};
    const origin = senderOrigin(sender);
    if (!origin) return {ok: false, error: "passkey_refused"};
    if (passkeyActive) return {ok: false, error: "busy"};
    passkeyActive = true;
    try {
      const request = {cancelled: false, abort: null};
      const action = message.kind === "create" ? "passkey-create" : "passkey-get";
      const result = await nativeRequest(request, {version: 2, action, origin, options: message.options});
      if (result?.ok) {
        if (result.origin !== origin || typeof result.credential !== "object" || result.credential === null) {
          return {ok: false, error: "request_failed"};
        }
        return {ok: true, credential: result.credential};
      }
      return {ok: false, error: result?.error || "request_failed"};
    } finally {
      passkeyActive = false;
    }
  })().then(reply, () => reply({ok: false, error: "connection_failed"}));
  return true;
}

if (api.permissions?.onAdded) {
  api.permissions.onAdded.addListener(() => { syncPasskeyScripts(); });
  api.permissions.onRemoved.addListener(() => { syncPasskeyScripts(); });
}
syncPasskeyScripts();

api.runtime.onMessage.addListener((message, sender, respond) => {
  if (sender.id === api.runtime.id && sender.tab && message?.action === "passkey") {
    return answerPasskey(message, sender, respond);
  }
  if (sender.id !== api.runtime.id || sender.tab || sender.url !== api.runtime.getURL("popup.html")) return false;
  if (message?.action === "status") { respond({pending: activeRequest !== null}); return false; }
  if (message?.action === "cancel") {
    const request = activeRequest;
    activeRequest = null;
    if (request) {
      request.cancelled = true;
      request.abort?.();
    }
    respond({ok: true});
    return false;
  }
  if (message?.action !== "fill") return false;
  if (activeRequest) { respond({ok: false, error: "busy"}); return false; }
  const request = {cancelled: false, abort: null};
  activeRequest = request;
  const isCurrent = () => !request.cancelled && activeRequest === request;
  const reply = result => { try { respond(result); } catch {} };
  (async () => {
    const [tab] = await api.tabs.query({active: true, currentWindow: true});
    if (!isCurrent()) return {ok: false, error: "cancelled"};
    const url = new URL(tab.url);
    if (url.protocol !== "https:" || url.username || url.password) throw new Error("https_required");
    const origin = url.origin;
    // Keep the host connection in the background when its approval window closes the popup.
    const login = await nativeLogin(request, origin);
    if (!isCurrent()) return {ok: false, error: login?.error || "cancelled"};
    if (!login?.ok) return {ok: false, error: login?.error || "request_failed"};
    const current = await api.tabs.get(tab.id);
    if (!isCurrent()) { login.password = ""; return {ok: false, error: "cancelled"}; }
    if (new URL(current.url).origin !== origin || login.origin !== origin) throw new Error("site_changed");
    if (typeof login.username !== "string" || typeof login.password !== "string") throw new Error("request_failed");
    const results = await api.scripting.executeScript({
      target: {tabId: tab.id, frameIds: [0]},
      func: fillDocument, args: [origin, login.username, login.password]
    });
    login.password = "";
    return {ok: results[0]?.result === true, error: "form_not_supported"};
  })().then(result => {
    if (activeRequest === request) activeRequest = null;
    reply(result);
  }, () => {
    if (activeRequest === request) activeRequest = null;
    reply({ok: false, error: "connection_failed"});
  });
  return true;
});

if (typeof module !== "undefined") module.exports = {fillDocument, senderOrigin, PASSKEY_ORIGINS};
