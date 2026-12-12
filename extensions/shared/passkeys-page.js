/* Runs in the page (MAIN world), only when the user has turned on passkeys in the extension.
 *
 * It wraps navigator.credentials.create and .get for passkey requests and hands them, as
 * JSON, to the extension's relay script through DOM events. The Local Password desktop app
 * answers after the user approves; the browser, not this page, tells it the page's origin.
 * Anything Local Password does not answer (cancelled, no passkey, app closed, a security
 * key, the address bar's passkey suggestions) goes to the browser's own WebAuthn as before.
 * No network calls; nothing secret ever reaches this script, only the public answer. */
(() => {
  const REQUEST = "localpassword-passkey-request";
  const RESPONSE = "localpassword-passkey-response";
  const credentials = typeof navigator !== "undefined" ? navigator.credentials : undefined;

  function bytes(value) {
    if (value instanceof ArrayBuffer) return new Uint8Array(value);
    if (ArrayBuffer.isView(value)) return new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
    throw new TypeError("expected an ArrayBuffer or a view of one");
  }

  function toB64url(value) {
    let text = "";
    for (const byte of bytes(value)) text += String.fromCharCode(byte);
    return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function fromB64url(text) {
    const plain = String(text).replace(/-/g, "+").replace(/_/g, "/");
    const binary = atob(plain + "=".repeat((4 - plain.length % 4) % 4));
    const out = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i);
    return out.buffer;
  }

  const descriptors = list => Array.isArray(list) ? list.map(entry => ({
    type: entry.type, id: toB64url(entry.id), ...(entry.transports ? {transports: [...entry.transports]} : {})
  })) : undefined;

  /** PublicKeyCredentialCreationOptions as JSON (what the desktop app reads). */
  function creationJSON(options) {
    return {
      rp: {...options.rp},
      user: {id: toB64url(options.user.id), name: options.user.name, displayName: options.user.displayName},
      challenge: toB64url(options.challenge),
      pubKeyCredParams: (options.pubKeyCredParams || []).map(param => ({type: param.type, alg: param.alg})),
      ...(options.timeout !== undefined ? {timeout: options.timeout} : {}),
      ...(options.excludeCredentials ? {excludeCredentials: descriptors(options.excludeCredentials)} : {}),
      ...(options.authenticatorSelection ? {authenticatorSelection: {...options.authenticatorSelection}} : {}),
      ...(options.attestation ? {attestation: options.attestation} : {})
    };
  }

  /** PublicKeyCredentialRequestOptions as JSON. */
  function requestJSON(options) {
    return {
      challenge: toB64url(options.challenge),
      ...(options.rpId !== undefined ? {rpId: options.rpId} : {}),
      ...(options.timeout !== undefined ? {timeout: options.timeout} : {}),
      ...(options.allowCredentials ? {allowCredentials: descriptors(options.allowCredentials)} : {}),
      ...(options.userVerification ? {userVerification: options.userVerification} : {})
    };
  }

  function withPrototype(value, type) {
    if (typeof type === "function" && type.prototype) Object.setPrototypeOf(value, type.prototype);
    return value;
  }

  /** A PublicKeyCredential built from the desktop app's JSON answer. */
  function credentialFromJSON(json, kind) {
    const answer = json.response;
    let response;
    if (kind === "create") {
      response = {
        clientDataJSON: fromB64url(answer.clientDataJSON),
        attestationObject: fromB64url(answer.attestationObject),
        getAuthenticatorData: () => fromB64url(answer.authenticatorData),
        getPublicKey: () => fromB64url(answer.publicKey),
        getPublicKeyAlgorithm: () => answer.publicKeyAlgorithm,
        getTransports: () => [...(answer.transports || [])],
        toJSON: () => JSON.parse(JSON.stringify(answer))
      };
      withPrototype(response, globalThis.AuthenticatorAttestationResponse);
    } else {
      response = {
        clientDataJSON: fromB64url(answer.clientDataJSON),
        authenticatorData: fromB64url(answer.authenticatorData),
        signature: fromB64url(answer.signature),
        userHandle: answer.userHandle ? fromB64url(answer.userHandle) : null,
        toJSON: () => JSON.parse(JSON.stringify(answer))
      };
      withPrototype(response, globalThis.AuthenticatorAssertionResponse);
    }
    const credential = {
      id: json.id,
      rawId: fromB64url(json.rawId),
      type: "public-key",
      authenticatorAttachment: json.authenticatorAttachment || "platform",
      response,
      getClientExtensionResults: () => JSON.parse(JSON.stringify(json.clientExtensionResults || {})),
      toJSON: () => JSON.parse(JSON.stringify(json))
    };
    return withPrototype(credential, globalThis.PublicKeyCredential);
  }

  /** Whether Local Password should try this request; otherwise the browser answers it. */
  function handles(kind, options) {
    const publicKey = options && options.publicKey;
    if (!publicKey || typeof publicKey !== "object") return false;
    // Suggestions in the address field and mixed requests stay with the browser.
    if (options.mediation === "conditional" || options.password || options.federated || options.identity) return false;
    if (kind === "create") {
      return publicKey.authenticatorSelection?.authenticatorAttachment !== "cross-platform";
    }
    return true;
  }

  let counter = 0;
  function ask(kind, json, signal) {
    return new Promise((resolve, reject) => {
      const id = `${Date.now()}-${++counter}-${Math.random().toString(36).slice(2)}`;
      const onResponse = event => {
        let reply;
        try { reply = JSON.parse(event.detail); } catch { return; }
        if (reply?.id !== id) return;
        cleanup();
        resolve(reply.result);
      };
      const onAbort = () => {
        cleanup();
        reject(signal.reason ?? new DOMException("The operation was aborted.", "AbortError"));
      };
      const cleanup = () => {
        window.removeEventListener(RESPONSE, onResponse);
        signal?.removeEventListener?.("abort", onAbort);
      };
      window.addEventListener(RESPONSE, onResponse);
      signal?.addEventListener?.("abort", onAbort);
      window.dispatchEvent(new CustomEvent(REQUEST, {detail: JSON.stringify({id, kind, options: json})}));
    });
  }

  function wrap(kind, original) {
    return async function (options) {
      if (!handles(kind, options)) return original(options);
      if (options.signal?.aborted) throw options.signal.reason ?? new DOMException("The operation was aborted.", "AbortError");
      let json;
      try { json = kind === "create" ? creationJSON(options.publicKey) : requestJSON(options.publicKey); }
      catch { return original(options); }
      const result = await ask(kind, json, options.signal);
      if (result?.ok && result.credential) return credentialFromJSON(result.credential, kind);
      if (result?.error === "passkey_exists") {
        throw new DOMException("A passkey for this account is already saved in Local Password.", "InvalidStateError");
      }
      return original(options);
    };
  }

  if (credentials && !credentials.__localPasswordWrapped) {
    const create = credentials.create.bind(credentials);
    const get = credentials.get.bind(credentials);
    Object.defineProperty(credentials, "create", {value: wrap("create", create), configurable: true, writable: true});
    Object.defineProperty(credentials, "get", {value: wrap("get", get), configurable: true, writable: true});
    Object.defineProperty(credentials, "__localPasswordWrapped", {value: true});
  }

  if (typeof module !== "undefined") {
    module.exports = {toB64url, fromB64url, creationJSON, requestJSON, credentialFromJSON, handles, wrap};
  }
})();
