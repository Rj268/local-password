/* Browser fill with nothing replaced: the built extension in a real Chromium, the browser fill
 * helper as the browser finds it, and the installed app. packaging/windows/msix/test_msix.ps1 runs
 * it with the Microsoft Store package under its test identity, after the app's own Set up button.
 * The app's side (packaging/windows/store_check.py, "serve") types the passphrase, refuses the
 * first request and approves the second. The login is made up. The environment says where things are:
 *   STORE_APP       command that starts the app's side, as a JSON list
 *   STORE_READY     a file the app writes once it listens
 *   STORE_MANIFESTS the helper's manifests that this browser may read, as a JSON list
 *   STORE_PFX       certificate for https://localhost, with the password "test"
 *   STORE_PROFILE   optional folder for the browser's profile */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const https = require('node:https');
const {spawn} = require('node:child_process');
const {chromium} = require('playwright');

const EXTENSION = path.resolve(__dirname, '..', '..', 'dist', 'extensions', 'chromium');
const TEST_ID = 'cnkniohdnbolmkjadoefbbbpdbbajdip';
const PUBLISHED_ID = 'dmadlnapjlnlelfkemhlpomgnifffjkl';
const PORT = 8443;  // store_check.SITE
const LOGIN_PAGE = `<!doctype html><title>Sign in</title>
<form><input id="user" type="email" autocomplete="username">
<input id="pass" type="password" autocomplete="current-password"></form>`;

const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

async function until(what, check, seconds = 60) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await pause(200)) {
    const found = await check();
    if (found) return found;
  }
  throw new Error(`Timed out: ${what}`);
}

test('a login reaches the page only from the registered extension and only after approval', {timeout: 240000}, async t => {
  const {STORE_APP, STORE_READY, STORE_PFX, STORE_PROFILE} = process.env;
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'lp-store-'));
  // Last started, first closed: Windows does not delete the folder while the browser uses it, and
  // anything left open keeps this process from ending.
  const cleanup = [() => fs.rmSync(folder, {recursive: true, force: true, maxRetries: 10})];
  t.after(async () => {
    const failed = [];
    for (const step of cleanup.reverse()) try { await step(); } catch (error) { failed.push(error); }
    if (failed.length) throw new AggregateError(failed, `cleaning up: ${failed.map(String).join('; ')}`);
  });

  // What the app registered: this helper, and only the published extension may start it.
  const registered = JSON.parse(process.env.STORE_MANIFESTS)
    .map(file => ({file, data: JSON.parse(fs.readFileSync(file, 'utf8'))}));
  for (const {data} of registered) assert.deepEqual(data.allowed_origins, [`chrome-extension://${PUBLISHED_ID}/`]);

  // The toolbar click that grants activeTab cannot be automated, so this copy may also reach the test page.
  const extension = path.join(folder, 'extension');
  fs.cpSync(EXTENSION, extension, {recursive: true});
  const manifest = JSON.parse(fs.readFileSync(path.join(extension, 'manifest.json'), 'utf8'));
  manifest.host_permissions = ['https://localhost/*'];
  fs.writeFileSync(path.join(extension, 'manifest.json'), JSON.stringify(manifest));

  const server = https.createServer({pfx: fs.readFileSync(STORE_PFX), passphrase: 'test'}, (request, response) => {
    response.writeHead(200, {'content-type': 'text/html'});
    response.end(LOGIN_PAGE);
  });
  await new Promise(resolve => server.listen(PORT, '127.0.0.1', resolve));
  cleanup.push(() => { server.closeAllConnections(); server.close(); });

  const [command, ...rest] = JSON.parse(STORE_APP);
  const app = spawn(command, rest, {stdio: ['ignore', 'pipe', 'pipe']});
  let said = '';
  app.stdout.on('data', data => { said += data; });
  app.stderr.on('data', data => { said += data; });
  const ended = new Promise(resolve => app.on('close', resolve));
  cleanup.push(() => { app.kill(); });
  await until('the app listens for the helper', () => fs.existsSync(STORE_READY) || app.exitCode !== null);
  assert.equal(app.exitCode, null, said);

  const profile = STORE_PROFILE || path.join(folder, 'profile');
  const context = await chromium.launchPersistentContext(profile, {
    channel: 'chromium', headless: true, ignoreHTTPSErrors: true,
    args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`,
      '--host-resolver-rules=MAP localhost 127.0.0.1', '--remote-debugging-port=0'],
  });
  cleanup.push(() => context.close());
  const worker = context.serviceWorkers()[0] ?? await context.waitForEvent('serviceworker');
  assert.equal(new URL(worker.url()).host, TEST_ID);
  const page = await context.newPage();
  await page.goto(`https://localhost:${PORT}/login`);
  await page.bringToFront();
  const port = fs.readFileSync(path.join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0];

  // Presses the popup's button and gives back what the popup says at the end.
  async function ask() {
    await worker.evaluate(() => chrome.action.openPopup());
    // Playwright's own connection does not list action popups, so use a second one, made while it is open.
    const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
    const popup = await until('the popup opens', () =>
      browser.contexts().flatMap(c => c.pages()).find(p => p.url().endsWith('/popup.html')), 15);
    await popup.waitForFunction(() => !document.getElementById('fill').disabled);
    await popup.locator('#fill').click();
    const status = popup.locator('#status');
    const answer = await until('the popup gets an answer', async () => {
      const text = await status.textContent();
      return !text.startsWith('Continue in') && !text.startsWith('Unlock and choose') && text;
    });
    await popup.close();
    await browser.close();
    return answer;
  }
  const typed = async () => [await page.locator('#user').inputValue(), await page.locator('#pass').inputValue()];

  // 1. This build of the extension has another ID, so the browser does not start the helper for it.
  assert.match(await ask(), /^Could not reach the Local Password app/);
  assert.deepEqual(await typed(), ['', '']);
  console.log('OK: an extension the app did not register cannot start the helper.');

  // From here the test build stands in for the published one: its ID joins the list, nothing else changes.
  for (const {file, data} of registered) {
    data.allowed_origins.push(`chrome-extension://${TEST_ID}/`);
    fs.writeFileSync(file, JSON.stringify(data));
  }

  // 2. Refused in the app: nothing reaches the page.
  assert.equal(await ask(), 'Cancelled. Nothing was filled.');
  assert.deepEqual(await typed(), ['', '']);
  console.log('OK: a request refused in the app leaves the page empty, although the vault is unlocked.');

  // 3. Approved in the app: this login, and no other, is filled.
  assert.match(await ask(), /^Login filled/);
  assert.deepEqual(await typed(), ['synthetic@example.com', 'Synthetic-only-946!']);
  console.log('OK: an approved request fills that login.');

  assert.equal(await ended, 0, said);
  console.log(`OK: ${said.trim().split('\n').at(-1)}.`);
});
