/* Runs beside the page (the extension's isolated world), only when passkeys are turned on.
 *
 * It passes passkey requests from passkeys-page.js to the extension's background, which
 * takes the page's origin from the browser, and passes the answer back. It reads nothing
 * else from the page. */
(() => {
  const api = typeof browser === "undefined" ? chrome : browser;
  const REQUEST = "localpassword-passkey-request";
  const RESPONSE = "localpassword-passkey-response";
  if (window.top !== window) return;
  window.addEventListener(REQUEST, event => {
    let request;
    try { request = JSON.parse(event.detail); } catch { return; }
    if (typeof request?.id !== "string" || !["create", "get"].includes(request.kind) ||
        typeof request.options !== "object" || request.options === null) return;
    const reply = result => window.dispatchEvent(new CustomEvent(RESPONSE, {
      detail: JSON.stringify({id: request.id, result})
    }));
    Promise.resolve()
      .then(() => api.runtime.sendMessage({action: "passkey", kind: request.kind, options: request.options}))
      .then(result => reply(result ?? {ok: false, error: "request_failed"}),
            () => reply({ok: false, error: "connection_failed"}));
  });
})();
