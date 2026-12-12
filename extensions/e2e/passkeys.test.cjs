/* Passkeys through the built extension in a real Chromium: a local HTTPS page creates a
 * passkey and signs in with it. A stand-in native host answers with the desktop app's own
 * passkey code (passkey_requests.py), so the page gets real WebAuthn answers and checks
 * the signature with WebCrypto. Run from the repository root after
 * `python3 extensions/build.py`: node --test extensions/e2e/passkeys.test.cjs */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const https = require('node:https');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright');

const ROOT = path.resolve(__dirname, '..', '..');
const EXTENSION = path.join(ROOT, 'dist', 'extensions', 'chromium');
const EXTENSION_ID = 'cnkniohdnbolmkjadoefbbbpdbbajdip';
const HOST_NAME = 'app.localpassword.browser';

const PAGE = `<!doctype html><title>Passkeys</title><p>Synthetic passkey test page</p>`;

// Turning passkeys on asks for access to all sites, which a test cannot click through.
// This copy has that access from the start; everything else is unchanged.
function testCopy(folder) {
  const copy = path.join(folder, 'extension');
  fs.cpSync(EXTENSION, copy, {recursive: true});
  const manifestPath = path.join(copy, 'manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  manifest.host_permissions = manifest.optional_host_permissions;
  fs.writeFileSync(manifestPath, JSON.stringify(manifest));
  return copy;
}

function certificate(folder) {
  const key = path.join(folder, 'key.pem');
  const cert = path.join(folder, 'cert.pem');
  execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=localhost',
    '-keyout', key, '-out', cert], {stdio: 'ignore'});
  return {key: fs.readFileSync(key), cert: fs.readFileSync(cert)};
}

// Answers like the desktop app does after the user approves, with its real passkey code.
function standInHost(folder) {
  const host = path.join(folder, 'host.py');
  const log = path.join(folder, 'requests.jsonl');
  const store = path.join(folder, 'passkey.json');
  fs.writeFileSync(host, `#!/usr/bin/env python3
import json, struct, sys
sys.path.insert(0, ${JSON.stringify(ROOT)})
import passkey_requests as requests
size = struct.unpack('=I', sys.stdin.buffer.read(4))[0]
message = json.loads(sys.stdin.buffer.read(size))
with open(${JSON.stringify(log)}, 'a') as out:
    out.write(json.dumps({key: message[key] for key in ('version', 'action', 'origin')}) + '\\n')
origin, rules = message['origin'], requests.suffix_rules()
if message['action'] == 'passkey-create':
    create = requests.parse_create(message['options'], origin, rules)
    passkey = requests.new_passkey(create)
    with open(${JSON.stringify(store)}, 'w') as out:
        json.dump(passkey, out)
    credential = requests.registration(passkey, create, origin, user_verified=True)
else:
    get = requests.parse_get(message['options'], origin, rules)
    with open(${JSON.stringify(store)}) as saved:
        passkey = json.load(saved)
    credential = requests.sign_in(passkey, get, origin, user_verified=True)
reply = json.dumps({'ok': True, 'origin': origin, 'credential': credential}).encode()
sys.stdout.buffer.write(struct.pack('=I', len(reply)) + reply)
sys.stdout.buffer.flush()
`, {mode: 0o755});
  return {host, log};
}

test('a page creates a passkey and signs in with it through the desktop app', async t => {
  assert.ok(fs.existsSync(path.join(EXTENSION, 'manifest.json')), 'run python3 extensions/build.py first');
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'lp-passkeys-'));
  t.after(() => fs.rmSync(folder, {recursive: true, force: true}));
  const profile = path.join(folder, 'profile');
  const extension = testCopy(folder);
  const {host, log} = standInHost(folder);
  fs.mkdirSync(path.join(profile, 'NativeMessagingHosts'), {recursive: true});
  fs.writeFileSync(path.join(profile, 'NativeMessagingHosts', `${HOST_NAME}.json`), JSON.stringify({
    name: HOST_NAME, description: 'Stand-in host for the passkey test', path: host, type: 'stdio',
    allowed_origins: [`chrome-extension://${EXTENSION_ID}/`],
  }));

  const server = https.createServer(certificate(folder), (request, response) => {
    response.writeHead(200, {'content-type': 'text/html'});
    response.end(PAGE);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => server.close());
  const origin = `https://localhost:${server.address().port}`;

  const context = await chromium.launchPersistentContext(profile, {
    channel: 'chromium',
    headless: true,
    ignoreHTTPSErrors: true,
    args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`,
      '--host-resolver-rules=MAP localhost 127.0.0.1'],
  });
  t.after(() => context.close());
  let [worker] = context.serviceWorkers();
  worker ??= await context.waitForEvent('serviceworker');
  // The background registers its passkey scripts once it sees the access is granted.
  for (let attempt = 0; attempt < 50; attempt++) {
    const ids = await worker.evaluate(async () => (await chrome.scripting.getRegisteredContentScripts()).map(s => s.id));
    if (ids.length === 2) break;
    await new Promise(resolve => setTimeout(resolve, 100));
  }

  const page = await context.newPage();
  await page.goto(`${origin}/`);
  const result = await page.evaluate(async () => {
    const encoder = new TextEncoder();
    const buffer = view => view.buffer.slice(view.byteOffset, view.byteOffset + view.byteLength);
    const created = await navigator.credentials.create({publicKey: {
      rp: {name: 'Synthetic test'},
      user: {id: encoder.encode('user-1'), name: 'synthetic@example.com', displayName: 'Synthetic'},
      challenge: encoder.encode('create-challenge'),
      pubKeyCredParams: [{type: 'public-key', alg: -7}],
    }});
    const createData = JSON.parse(new TextDecoder().decode(created.response.clientDataJSON));
    const publicKey = await crypto.subtle.importKey('spki', created.response.getPublicKey(),
      {name: 'ECDSA', namedCurve: 'P-256'}, false, ['verify']);

    const challenge = encoder.encode('sign-in-challenge');
    const assertion = await navigator.credentials.get({publicKey: {challenge, allowCredentials: [{type: 'public-key', id: created.rawId}]}});
    const response = assertion.response;
    const getData = JSON.parse(new TextDecoder().decode(response.clientDataJSON));
    // WebCrypto wants the signature as r || s; WebAuthn sends it as DER.
    const der = new Uint8Array(response.signature);
    const part = offset => {
      let value = der.slice(offset + 2, offset + 2 + der[offset + 1]);
      while (value.length > 32 && value[0] === 0) value = value.slice(1);
      const out = new Uint8Array(32);
      out.set(value, 32 - value.length);
      return [out, offset + 2 + der[offset + 1]];
    };
    const [r, next] = part(2);
    const [s] = part(next);
    const raw = new Uint8Array(64);
    raw.set(r);
    raw.set(s, 32);
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', response.clientDataJSON));
    const signed = new Uint8Array([...new Uint8Array(response.authenticatorData), ...hash]);
    const valid = await crypto.subtle.verify({name: 'ECDSA', hash: 'SHA-256'}, publicKey, raw, buffer(signed));
    return {
      createdIsCredential: created instanceof PublicKeyCredential,
      attestation: created.response instanceof AuthenticatorAttestationResponse,
      createType: createData.type, createOrigin: createData.origin,
      sameId: assertion.id === created.id,
      assertionIsCredential: assertion instanceof PublicKeyCredential,
      getType: getData.type, getOrigin: getData.origin,
      userHandle: new TextDecoder().decode(response.userHandle),
      valid,
    };
  });
  assert.deepEqual(result, {
    createdIsCredential: true, attestation: true, createType: 'webauthn.create', createOrigin: origin, sameId: true,
    assertionIsCredential: true, getType: 'webauthn.get', getOrigin: origin, userHandle: 'user-1', valid: true,
  });
  const requests = fs.readFileSync(log, 'utf8').trim().split('\n').map(line => JSON.parse(line));
  assert.deepEqual(requests, [
    {version: 2, action: 'passkey-create', origin},
    {version: 2, action: 'passkey-get', origin},
  ]);
});
