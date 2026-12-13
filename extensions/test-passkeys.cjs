/* Run with node --test extensions/test-passkeys.cjs. Synthetic requests only. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

const PAGE = fs.readFileSync(path.join(__dirname, 'shared/passkeys-page.js'), 'utf8');
const BACKGROUND = fs.readFileSync(path.join(__dirname, 'shared/background.js'), 'utf8');
// Values from the script's own context have that context's prototypes, so compare them as JSON.
const plain = value => value === undefined ? undefined : JSON.parse(JSON.stringify(value));
const REQUEST = 'localpassword-passkey-request';
const RESPONSE = 'localpassword-passkey-response';

const CREDENTIAL = {
  id: 'AQIDBA', rawId: 'AQIDBA', type: 'public-key', authenticatorAttachment: 'platform',
  response: {clientDataJSON: 'e30', attestationObject: 'oA', authenticatorData: 'AAAA', publicKey: 'BBBB',
    publicKeyAlgorithm: -7, transports: ['internal'], signature: 'MEUC', userHandle: 'dXNlci0x'},
  clientExtensionResults: {credProps: {rk: true}}
};

/** The page script in a page-like context: navigator.credentials and window events. */
function page(answer) {
  const window = new EventTarget();
  const calls = [];
  const original = {
    create: async options => { calls.push(['browser-create', options]); return 'browser-credential'; },
    get: async options => { calls.push(['browser-get', options]); return 'browser-credential'; }
  };
  class PublicKeyCredential {}
  class AuthenticatorAttestationResponse {}
  class AuthenticatorAssertionResponse {}
  const context = {window, navigator: {credentials: {...original}}, CustomEvent, DOMException, btoa, atob, ArrayBuffer,
    Uint8Array, JSON, Date, Math, Promise, Object, Array, String, TypeError, PublicKeyCredential,
    AuthenticatorAttestationResponse, AuthenticatorAssertionResponse};
  context.globalThis = context;
  // The relay script stands in for the extension: it answers each request.
  window.addEventListener(REQUEST, event => {
    const request = JSON.parse(event.detail);
    calls.push(['local-password', request.kind, request.options]);
    queueMicrotask(() => window.dispatchEvent(new CustomEvent(RESPONSE, {
      detail: JSON.stringify({id: request.id, result: answer(request)})
    })));
  });
  vm.runInNewContext(PAGE, context);
  return {credentials: context.navigator.credentials, calls, context};
}

const bytes = text => new TextEncoder().encode(text);
const createOptions = (extra = {}) => ({publicKey: {
  rp: {id: 'example.com', name: 'Example'},
  user: {id: bytes('user-1'), name: 'ana@example.com', displayName: 'Ana'},
  challenge: bytes('challenge').buffer,
  pubKeyCredParams: [{type: 'public-key', alg: -7}],
  excludeCredentials: [{type: 'public-key', id: new Uint8Array([1, 2, 3])}],
  authenticatorSelection: {residentKey: 'required', userVerification: 'preferred'},
  ...extra
}});

test('a create request reaches Local Password as JSON and the answer is a PublicKeyCredential', async () => {
  const {credentials, calls, context} = page(() => ({ok: true, credential: CREDENTIAL}));
  const credential = await credentials.create(createOptions());
  const [, kind, options] = calls[0];
  assert.equal(kind, 'create');
  assert.deepEqual(plain(options.user), {id: 'dXNlci0x', name: 'ana@example.com', displayName: 'Ana'});
  assert.equal(options.challenge, 'Y2hhbGxlbmdl');
  assert.deepEqual(plain(options.excludeCredentials), [{type: 'public-key', id: 'AQID'}]);
  assert.deepEqual(plain(options.authenticatorSelection), {residentKey: 'required', userVerification: 'preferred'});
  assert.ok(credential instanceof context.PublicKeyCredential);
  assert.ok(credential.response instanceof context.AuthenticatorAttestationResponse);
  assert.equal(credential.id, 'AQIDBA');
  assert.deepEqual(plain([...new Uint8Array(credential.rawId)]), [1, 2, 3, 4]);
  assert.equal(new TextDecoder().decode(credential.response.clientDataJSON), '{}');
  assert.equal(credential.response.getPublicKeyAlgorithm(), -7);
  assert.deepEqual(plain(credential.response.getTransports()), ['internal']);
  assert.deepEqual(plain(credential.getClientExtensionResults()), {credProps: {rk: true}});
  assert.equal(credential.toJSON().id, 'AQIDBA');
  assert.equal(calls.length, 1);
});

test('a sign-in request is answered with an assertion', async () => {
  const {credentials, calls, context} = page(() => ({ok: true, credential: CREDENTIAL}));
  const credential = await credentials.get({publicKey: {challenge: bytes('c'), rpId: 'example.com',
    allowCredentials: [{type: 'public-key', id: new Uint8Array([255, 254])}], userVerification: 'required'}});
  assert.deepEqual(plain(calls[0][2]), {challenge: 'Yw', rpId: 'example.com',
    allowCredentials: [{type: 'public-key', id: '__4'}], userVerification: 'required'});
  assert.ok(credential.response instanceof context.AuthenticatorAssertionResponse);
  assert.equal(new TextDecoder().decode(credential.response.userHandle), 'user-1');
});

test('whatever Local Password does not answer goes to the browser', async () => {
  for (const error of ['cancelled', 'no_matching_passkey', 'app_not_running', 'connection_failed', 'busy', 'passkey_refused']) {
    const {credentials, calls} = page(() => ({ok: false, error}));
    assert.equal(await credentials.get({publicKey: {challenge: bytes('c')}}), 'browser-credential', error);
    assert.deepEqual(plain(calls.map(call => call[0])), ['local-password', 'browser-get']);
  }
});

test('the browser keeps suggestions, security keys and non-passkey requests', async () => {
  const {credentials, calls} = page(() => assert.fail('Local Password was asked'));
  await credentials.get({mediation: 'conditional', publicKey: {challenge: bytes('c')}});
  await credentials.get({password: true});
  await credentials.create(createOptions({authenticatorSelection: {authenticatorAttachment: 'cross-platform'}}));
  assert.deepEqual(plain(calls.map(call => call[0])), ['browser-get', 'browser-get', 'browser-create']);
});

test('a passkey Local Password already has is reported as the site expects', async () => {
  const {credentials, calls} = page(() => ({ok: false, error: 'passkey_exists'}));
  await assert.rejects(credentials.create(createOptions()), error => error.name === 'InvalidStateError');
  assert.equal(calls.length, 1);
});

test('an aborted request rejects without waiting', async () => {
  const {credentials} = page(() => ({ok: true, credential: CREDENTIAL}));
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(credentials.get({publicKey: {challenge: bytes('c')}, signal: controller.signal}),
    error => error.name === 'AbortError');
});

/** The background with a stand-in native host, permissions and scripting API. */
function background({granted = true} = {}) {
  let listener;
  const sent = [];
  const registered = [];
  const reply = {value: null};
  const event = () => ({addListener() {}, removeListener() {}});
  const context = {module: {exports: {}}, URL, setTimeout, clearTimeout, queueMicrotask,
    window: {}, location: {}, document: {}, Event: class {}, HTMLInputElement: class {},
    chrome: {
      runtime: {id: 'trusted', getURL: name => 'chrome-extension://trusted/' + name,
        onMessage: {addListener: fn => { listener = fn; }},
        connectNative: () => {
          const listeners = new Set();
          return {onMessage: {addListener: fn => listeners.add(fn), removeListener: fn => listeners.delete(fn)},
            onDisconnect: event(), disconnect() {},
            postMessage(message) {
              sent.push(message);
              const answer = reply.value ?? {ok: true, origin: message.origin, credential: CREDENTIAL};
              queueMicrotask(() => [...listeners].forEach(fn => fn(answer)));
            }};
        }},
      permissions: {contains: async () => granted, onAdded: event(), onRemoved: event()},
      scripting: {
        registerContentScripts: async scripts => { registered.push(...scripts); },
        unregisterContentScripts: async () => {},
        getRegisteredContentScripts: async () => []
      }
    }};
  vm.runInNewContext(BACKGROUND, context);
  const ask = (message, sender) => new Promise(resolve => {
    const kept = listener(message, {id: 'trusted', frameId: 0, tab: {id: 1}, ...sender}, resolve);
    if (!kept) resolve(undefined);
  });
  return {ask, sent, registered, reply};
}

test('the background sends the origin the browser reports, never one from the page', async () => {
  const {ask, sent} = background();
  const result = await ask({action: 'passkey', kind: 'create', options: {challenge: 'AA', origin: 'https://evil.example'}},
    {origin: 'https://example.com', url: 'https://example.com/signup'});
  assert.deepEqual(plain(result), {ok: true, credential: CREDENTIAL});
  assert.deepEqual(plain(sent), [{version: 2, action: 'passkey-create', origin: 'https://example.com',
    options: {challenge: 'AA', origin: 'https://evil.example'}}]);
  await ask({action: 'passkey', kind: 'get', options: {challenge: 'AA'}}, {url: 'http://localhost:8080/login'});
  assert.equal(sent[1].origin, 'http://localhost:8080');
  assert.equal(sent[1].action, 'passkey-get');
});

test('the background refuses frames, insecure pages, other extensions and when passkeys are off', async () => {
  const {ask, sent} = background();
  const options = {challenge: 'AA'};
  assert.deepEqual(plain(await ask({action: 'passkey', kind: 'get', options}, {url: 'https://example.com/', frameId: 2})),
    {ok: false, error: 'request_failed'});
  assert.deepEqual(plain(await ask({action: 'passkey', kind: 'get', options}, {url: 'http://example.com/'})),
    {ok: false, error: 'passkey_refused'});
  assert.deepEqual(plain(await ask({action: 'passkey', kind: 'export', options}, {url: 'https://example.com/'})),
    {ok: false, error: 'request_failed'});
  assert.equal(await ask({action: 'passkey', kind: 'get', options}, {id: 'other', url: 'https://example.com/'}), undefined);
  const off = background({granted: false});
  assert.deepEqual(plain(await off.ask({action: 'passkey', kind: 'get', options}, {url: 'https://example.com/'})),
    {ok: false, error: 'request_failed'});
  assert.deepEqual(plain([...sent, ...off.sent]), []);
});

test('a reply for another origin is dropped', async () => {
  const {ask, reply} = background();
  reply.value = {ok: true, origin: 'https://evil.example', credential: CREDENTIAL};
  assert.deepEqual(plain(await ask({action: 'passkey', kind: 'get', options: {challenge: 'AA'}}, {url: 'https://example.com/'})),
    {ok: false, error: 'request_failed'});
  reply.value = {ok: false, error: 'no_matching_passkey'};
  assert.deepEqual(plain(await ask({action: 'passkey', kind: 'get', options: {challenge: 'AA'}}, {url: 'https://example.com/'})),
    {ok: false, error: 'no_matching_passkey'});
});

test('the passkey scripts are registered only while access is granted', async () => {
  const {registered} = background();
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.deepEqual(plain(registered.map(script => [script.id, script.world, script.runAt, script.allFrames])),
    [['passkeys-page', 'MAIN', 'document_start', false], ['passkeys-relay', null, 'document_start', false]]);
  assert.deepEqual(plain(registered[0].matches), ['https://*/*', 'http://localhost/*']);
  const off = background({granted: false});
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.deepEqual(plain(off.registered), []);
});
