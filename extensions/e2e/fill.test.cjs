/* The built extension in a real Chromium: a local HTTPS login page, the popup, and a
 * stand-in native host that answers with a synthetic login. Run from the repository
 * root after `python3 extensions/build.py`: node --test extensions/e2e/fill.test.cjs */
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

const LOGIN_PAGE = `<!doctype html><title>Sign in</title>
<form><input id="user" type="email" autocomplete="username">
<input id="pass" type="password" autocomplete="current-password"></form>`;

// The toolbar click that grants activeTab cannot be automated, so this copy of the
// built extension may also reach the local test page. Everything else is unchanged.
function testCopy(folder) {
  const copy = path.join(folder, 'extension');
  fs.cpSync(EXTENSION, copy, {recursive: true});
  const manifestPath = path.join(copy, 'manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  assert.ok(manifest.key, 'the development build keeps its fixed ID');
  manifest.host_permissions = ['https://localhost/*'];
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

// Answers every fill request with a synthetic login for the origin it was asked about,
// and records the request so the test can check what the extension sent.
function standInHost(folder) {
  const host = path.join(folder, 'host.py');
  const log = path.join(folder, 'requests.jsonl');
  fs.writeFileSync(host, `#!/usr/bin/env python3
import json, struct, sys
size = struct.unpack('=I', sys.stdin.buffer.read(4))[0]
request = json.loads(sys.stdin.buffer.read(size))
with open(${JSON.stringify(log)}, 'a') as out:
    out.write(json.dumps(request) + '\\n')
reply = json.dumps({'ok': True, 'origin': request['origin'],
                    'username': 'synthetic@example.com', 'password': 'Synthetic-only-946!'}).encode()
sys.stdout.buffer.write(struct.pack('=I', len(reply)) + reply)
sys.stdout.buffer.flush()
`, {mode: 0o755});
  return {host, log};
}

test('the popup fills a login from the native host into an HTTPS page', async t => {
  assert.ok(fs.existsSync(path.join(EXTENSION, 'manifest.json')), 'run python3 extensions/build.py first');
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'lp-extension-'));
  t.after(() => fs.rmSync(folder, {recursive: true, force: true}));
  const profile = path.join(folder, 'profile');
  const extension = testCopy(folder);
  const {host, log} = standInHost(folder);
  // A custom profile folder keeps its own NativeMessagingHosts on Linux.
  fs.mkdirSync(path.join(profile, 'NativeMessagingHosts'), {recursive: true});
  fs.writeFileSync(path.join(profile, 'NativeMessagingHosts', `${HOST_NAME}.json`), JSON.stringify({
    name: HOST_NAME, description: 'Stand-in host for the extension test', path: host, type: 'stdio',
    allowed_origins: [`chrome-extension://${EXTENSION_ID}/`],
  }));

  const server = https.createServer(certificate(folder), (request, response) => {
    response.writeHead(200, {'content-type': 'text/html'});
    response.end(LOGIN_PAGE);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => server.close());
  const origin = `https://localhost:${server.address().port}`;

  const context = await chromium.launchPersistentContext(profile, {
    channel: 'chromium',
    headless: true,
    ignoreHTTPSErrors: true,
    args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`,
      '--host-resolver-rules=MAP localhost 127.0.0.1', '--remote-debugging-port=0'],
  });
  t.after(() => context.close());
  let [worker] = context.serviceWorkers();
  worker ??= await context.waitForEvent('serviceworker');
  assert.equal(new URL(worker.url()).host, EXTENSION_ID, 'the development build has the fixed ID');

  const page = await context.newPage();
  await page.goto(`${origin}/login`);
  await page.bringToFront();
  // Open the real toolbar popup for the active tab. Playwright's own connection does not
  // list action popups, so find it through a second connection to the same browser.
  await worker.evaluate(() => chrome.action.openPopup());
  const port = fs.readFileSync(path.join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0];
  const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
  t.after(() => browser.close());
  let popup;
  for (let attempt = 0; attempt < 50 && !popup; attempt++) {
    popup = browser.contexts().flatMap(c => c.pages()).find(p => p.url().endsWith('/popup.html'));
    if (!popup) await new Promise(resolve => setTimeout(resolve, 100));
  }
  assert.ok(popup, 'the toolbar popup opened');
  await popup.waitForLoadState();
  await popup.waitForFunction(() => document.getElementById('site').textContent.length > 0);
  assert.equal(await popup.locator('#site').textContent(), origin);
  await popup.locator('#fill').click();
  await page.waitForFunction(() => document.getElementById('pass').value.length > 0);

  assert.equal(await page.locator('#user').inputValue(), 'synthetic@example.com');
  assert.equal(await page.locator('#pass').inputValue(), 'Synthetic-only-946!');
  const requests = fs.readFileSync(log, 'utf8').trim().split('\n').map(line => JSON.parse(line));
  assert.deepEqual(requests, [{version: 1, action: 'fill', origin}]);
});
