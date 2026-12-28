# Local Password browser fill

The extension fills a login you approve in the Local Password desktop app into
the current HTTPS page. Chrome, Chromium, Brave and Edge use the Chromium
folder; Firefox and Safari have their own manifests. The extension is built with
the desktop app's version number.

`python extensions/build.py` writes development folders to `dist/extensions/`
and store-ready ZIPs to `dist/extensions/store/`;
[docs/STORE_LISTINGS.md](../docs/STORE_LISTINGS.md) holds the listing texts and
store answers.

## Install

- **Chrome, Brave and Edge:** install it from the
  [Chrome Web Store](https://chromewebstore.google.com/detail/local-password/dmadlnapjlnlelfkemhlpomgnifffjkl).
  Edge first asks you to allow extensions from other stores.
- **Firefox:** install it from
  [Firefox Add-ons](https://addons.mozilla.org/firefox/addon/local-password/).
- **Safari:** from 1.37.0 the Mac app carries it; see [Safari](#safari).

## Turn it on

1. Install the extension (see [Install](#install)).
2. In the desktop app, open **Settings → Browser fill** and select **Set up
   browser fill**. The app registers its bundled helper with every browser
   that has run on this computer for your user. **Remove** takes it away again.

The helper ships with every desktop build: next to `LocalPassword.exe` on
Windows, inside `Local Password.app/Contents/MacOS` on macOS, and at
`/usr/lib/local-password/local-password-browser-host` in the Linux package.
Run the setup again after moving the app, or after installing a browser.

Click the toolbar button, then **Choose saved login**. If the Local Password
desktop app is open, it asks for the vault passphrase or recovery key and lets
you approve one matching account. For the next 10 minutes, or until the vault
locks, later fills ask only for that approval. Entering the passphrase for the
browser also unlocks the app's window. If the app is not open, a separate Local
Password window asks for the passphrase every time. Only the approved account's
username and password reach the extension.

The vault stays on the computer. There is no cloud service, telemetry, browser
credential storage, local web server, automatic form submission, or background
page scanning. The native host reaches the open app through a local socket in
the vault folder (a named pipe on Windows), not the network. Both sides prove
they hold a random key that the app writes to the vault folder, readable only by
you, each time it starts and deletes when it quits. Browser fill never writes to
the vault.

If a request window is stuck or missing, reopen the popup and select **Cancel
pending request**. Native connections also expire after two minutes. Cancelling
disconnects the native port, clears the pending state, and prevents a late reply
from filling a page or interfering with a newer request. The app sees that the
browser no longer waits: it closes its approval window and saves no passkey.

Only exact HTTPS origins match, including nondefault ports. Subdomains are
separate sites. Save the full HTTPS website URL in each desktop entry. Archived
entries are excluded. The extension fills only the top-level page, requires one
visible password field, and refuses ambiguous username fields. Embedded login
frames, HTTP pages and multi-step sign-ins need manual copy/paste.
Websites can read values entered into their own forms, just as when you type.

## Passkeys

From 1.38.0 the extension can also create passkeys and sign in with them, using
the desktop app, in Chrome, Edge, Brave and Firefox. It is off until you turn it on:

1. Click the toolbar button and turn on **Use Local Password for passkeys**. The browser asks to let
   the extension read and change data on all websites. That access is only for
   passkeys: it lets a small script on each page notice when the site asks for
   a passkey. Turn **Use Local Password for passkeys** off to take the access away again.
2. Keep the Local Password desktop app open. When a site asks to create a
   passkey or sign in with one, the app shows the site and the account and
   waits for your approval. The private key stays in the vault; the site gets
   only the public results.

If the app is closed, you cancel, or no saved passkey matches, the request goes
to the browser as usual, so security keys and passkeys saved elsewhere keep
working. Embedded frames are left to the browser. Browser fill for passwords
works the same with or without this switch.

Safari has no such switch: its passkeys come from the Mac app's AutoFill
extension ([PASSKEYS.md](../docs/PASSKEYS.md#safari-and-other-mac-apps)).

## Development installation

1. Run `python extensions/build.py` to create the extension folders and ZIPs.
2. In Chrome, Chromium, Brave or Edge, turn on developer mode on the extensions
   page, choose **Load unpacked** and select `dist/extensions/chromium`. Its
   manifest carries a public key, so the ID is always
   `cnkniohdnbolmkjadoefbbbpdbbajdip`. Only an app that runs from source
   (`python password_app.py`) or `register_host.py` below allows it; an
   installed app allows only the store's extension. The store ZIPs leave the
   key out; each store assigns its own ID, which goes in `CHROMIUM_STORE_IDS`
   in `browser_setup.py`. The Chrome Web Store ID is
   `dmadlnapjlnlelfkemhlpomgnifffjkl`.
3. In Firefox, use `about:debugging`, **This Firefox**, **Load Temporary
   Add-on**, and select `dist/extensions/firefox/manifest.json`. Temporary
   loading ends on browser restart. The ID is `browser@localpassword.app`.
4. Set up browser fill from the Settings of the app you started from source, or
   from the command line:

```text
python extensions/register_host.py --browser chrome
python extensions/register_host.py --browser firefox --host ABSOLUTE_HOST_PATH
python extensions/register_host.py --browser brave --extension-id OTHER_ID
python extensions/register_host.py --browser chrome --remove
```

Without `--host`, the script uses the helper that ships with this copy of the
app, or one built from source with `python extensions/build_native_host.py`
(it lands in `dist/browser-host/LocalPasswordBrowser/`; keep that whole
folder). The desktop app's own executable is GUI-only and is not a helper.
Registration writes one per-user manifest per browser and, on Windows, the
browser's per-user registry entry. It never reads vault contents. Register as
your normal desktop user, not root. Snap and Flatpak browsers on Linux can need
extra native-messaging integration and are not tested.

Use synthetic test entries before real accounts. Test approval/cancellation,
wrong passphrase, wrong site/subdomain/port, archived entries, navigation during
unlock, and pages with multiple or embedded login forms.

A real fill has been run on Linux in Chrome 157 and Firefox 161 with the store
packages and the open desktop app: popup, unlock, choosing one of two matching
logins, fill without submit. Both runs used `browser_native.py` from source as
the host. In December 2026 a fill was also run in Firefox on Fedora with the
1.36.0 AppImage and the helper it ships, once **Settings → Browser fill** was
set up. Snap and Flatpak browsers are still untested.

The Tests workflow loads the extension in Chromium against a local
HTTPS page, and the Windows and macOS builds check that the bundled helper
starts and answers. No real fill with the bundled helper on Windows or macOS, or
in Brave or Edge, has been noted here yet.

## Safari

Safari loads extensions only from inside a Mac app, so the Safari extension
ships inside the Local Password Mac app as
`Contents/PlugIns/LocalPasswordSafari.appex`. It is the same extension
(`dist/extensions/safari`), with a small Swift handler in place of the helper
program the other browsers start:

- `background.js` sees it runs in Safari and sends each fill request with
  `browser.runtime.sendNativeMessage`. Safari hands it to
  `SafariWebExtensionHandler.swift`.
- Safari extensions are sandboxed, so the handler can reach only the app group
  folder it shares with the app, `~/Library/Group Containers/TEAMID.app.localpassword`.
  While the Mac app runs it listens there as well as in the vault folder, with
  its own key, and `BridgeClient.swift` speaks the same protocol as
  `browser_bridge.py`. The app still shows every request and asks you to
  approve one login.
- Safari needs the desktop app to be open. There is no separate unlock window
  as with the other browsers; the popup says to open the app.
- **Cancel pending request** stops waiting in Safari, and a late answer is
  dropped, but the app's approval window stays open until you close it.

The extension is built only once the Apple Team ID is in
`packaging/macos/apple-team-id.txt`. Safari runs it without a developer setting
only when the app is signed with Developer ID and notarized
([CODE_SIGNING.md](../docs/CODE_SIGNING.md#setting-up-mac-signing)), and only
in Safari 18.4 or later (macOS 13 Ventura or later). Earlier Safari versions
load extensions from outside the Mac App Store only with **Allow unsigned
extensions**: Safari 17.6 on macOS 12 lists the signed, notarized extension
only with that setting on. To turn it on: open the Local Password app once,
then in Safari choose **Safari → Settings → Extensions** and select **Local
Password**.

The Mac build checks the Swift client against the real Python bridge
(`tools/check_safari_bridge.py`) and checks that macOS registers the extension.
In Safari 17.6 on macOS 12, with **Allow unsigned extensions** on, a request
from the extension reached the open app and its approval window, and the
cancelled answer came back to Safari. A fill in Safari 18.4 or later, without
that setting, is still to be run by hand.

If Safari cannot start the extension's part inside the app, the popup says to
check that the app is in Applications and open, not to install a helper.

To try an unsigned build, choose **Safari → Settings → Advanced → Show
features for web developers**, then **Develop → Developer Settings → Allow
unsigned extensions**. Safari turns that setting off each time it quits.

## References

- https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging
- https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_messaging
- https://developer.apple.com/documentation/safariservices/messaging-between-the-app-and-javascript-in-a-safari-web-extension
