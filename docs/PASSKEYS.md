# Passkeys (design)

Status: proposal, not built. This document is for review before any code is
written. It says how Local Password would create and use passkeys while staying
offline, how passkeys are stored in the vault, and what ships in which release.

## What stays the same

Local Password stays offline. A passkey is a private key kept in the encrypted
vault. When a website asks to create a passkey or to sign in with one, it sends
the browser a challenge; Local Password signs it on the device and hands the
answer back to the browser, which sends it to the website just as it sends a
typed password today.

- Local Password opens no network connection for passkeys: no server, no
  account, no copy of the passkeys anywhere but the user's own devices.
- The browser extension reaches the desktop app over native messaging, the
  same local channel browser fill uses. On Android, Credential Manager passes
  requests between apps on the phone.
- Data the checks need (the public suffix list, the list of browsers allowed
  to speak for a website on Android) ships inside the app and is updated with
  each release. Nothing is downloaded while the app runs.
- Passkeys move between the user's devices only inside the encrypted vault:
  the sync folder, Wi-Fi transfer, imports and backups. Moving them to another
  password manager on the phone is a separate, approved step
  ([CREDENTIAL_EXCHANGE.md](CREDENTIAL_EXCHANGE.md)).
- No attestation: Local Password answers with the `none` format, so no Apple,
  Google or vendor service is involved.
- A test fails if the passkey code imports networking modules (Python:
  `socket`, `ssl`, `http`, `urllib`; Kotlin: `java.net`, `javax.net`,
  `okhttp`), so this stays true.

## Phases

| Release | What ships | Platforms |
| --- | --- | --- |
| 1.38.0 | This vault format in both apps, with merge and the shared vectors. Android creates and uses passkeys through Credential Manager. Both apps list passkeys on their logins and can delete them. The browser extension creates and uses passkeys through the desktop app, after the user turns passkeys on and grants the extension access to all websites. | Android 14 and later; Chrome, Edge, Brave and Firefox on Windows, macOS and Linux |
| With the iPhone app | Passkeys on iPhone (see [IOS.md](IOS.md#passkeys-on-iphone)) and in Safari and other Mac apps, through AutoFill credential provider extensions written in Swift (iOS 17 and macOS 14 and later; see [Safari and other Mac apps](#safari-and-other-mac-apps)). Released together with the first iPhone release. | iPhone; Safari and other apps on macOS 14 and later |
| 1.39.0 | Moving passkeys, with logins, two-step codes and notes, to and from other password managers on the same device with the FIDO Credential Exchange Format ([CREDENTIAL_EXCHANGE.md](CREDENTIAL_EXCHANGE.md)). | Android with Google Play services; iPhone (iOS 26); Mac (macOS 26) |
| Later | System-wide passkeys on Windows 11 through its plugin passkey manager API (needs the Microsoft Store package). | |

## In the vault

A passkey belongs to a login entry, in a new `passkeys` array. Older versions
keep keys they do not know and write them back unchanged (see
[Entries](VAULT_FORMAT.md#entries)), so a login that has both a password and a
passkey still opens, syncs and saves in 1.37.0 without losing the passkey.

```json
{
  "name": "GitHub",
  "password": "…",
  "username": "octocat",
  "url": "https://github.com",
  "passkeys": [
    {
      "credential_id": "base64url, 16 random bytes",
      "rp_id": "github.com",
      "rp_name": "GitHub",
      "user_handle": "base64url, as the site sent it",
      "user_name": "octocat",
      "user_display_name": "The Octocat",
      "algorithm": -7,
      "private_key": "base64url, PKCS#8 DER of a P-256 key",
      "created": "2026-12-11T09:30:00Z",
      "last_used": ""
    }
  ]
}
```

- `algorithm` is the COSE number. The first version creates only ES256 (`-7`,
  ECDSA on P-256 with SHA-256), which every passkey site accepts; readers keep
  a passkey with another number and leave it out of sign-in until they support
  it.
- `credential_id` is unique within the vault. `rp_id` is a host name in
  lower case, without a port.
- Text limits follow the entry's: `rp_name`, `user_name` and
  `user_display_name` are one line and at most 200 characters.
- The private key is never shown, copied, put in a CSV export, or sent to the
  extension. Encrypted exports and backups hold the whole vault, passkeys
  included.

### Logins with only a passkey

Today an entry must have a password; an entry with an empty one makes the
vault read as damaged in 1.37.0. A site can be set up with a passkey and no
password, so from 1.38.0:

- An entry may have an empty `password` when it has at least one passkey.
- A vault that holds such an entry is written with `"version": 3`, and a sync
  file with such an entry with `"version": 2`. Vaults and sync files without
  one keep the current versions, so they still open in 1.37.0.
- 1.37.0 already refuses a higher version with "This vault was saved by a newer
  version of Local Password. Update this app to open it." (and the sync
  equivalent) and leaves the file unchanged, instead of calling it damaged.
  So the first passkey-only login asks the user's other devices to update;
  nothing is lost.
- `tools/upgrade_check.py rollback` keeps checking that the previous release
  opens what this one saves for vaults without passkey-only logins. Run
  against 1.37.0's own code, a version 3 vault and a version 2 sync file give
  the "update" messages above, and a version 2 vault with a passkey beside a
  password opens and is written back with the passkey kept.

### Sync and merge

Folder sync takes each field of a login from the device that changed it last.
Taking the whole list of passkeys that way would lose one when two devices each
create a passkey for the login, so passkeys merge one by one (`passkeys.py`,
`Passkeys.kt`, `Passkeys.swift`):

- The passkeys of a login are the union, by `credential_id`, of every
  version's passkeys, each taken from the best version that has it, with the
  latest `last_used`, ordered by `created` and then `credential_id`.
- Deleting a passkey adds `{"credential_id": …, "deleted_at": …}` to the
  login's `passkeys_deleted` list, which merges the same way (the latest time
  per `credential_id`, at most 100 records). A passkey with a record is left
  out wherever it comes from, so a deletion cannot be undone by a device that
  still has the passkey. Credential IDs are random, so a record never blocks a
  new passkey. Keeping the records on the login means the sync file's layout
  does not change, and 1.37.0 carries them along as unknown fields.
- A deleted login still removes all its passkeys. From 1.40.0 the login is kept
  when it got a new passkey, password or website code on another device that the
  deleting device had not seen yet. If a login with no password loses its last
  passkeys to deletions made on different devices, every device drops the login.
- If two devices create a passkey for the same site and user at the same time,
  both are kept; the site accepts only the one it registered, and the user can
  delete the other.
- When an import or a Wi-Fi transfer meets the same login with the same
  password, the two copies' passkeys merge the same way.

The other parts of the entry merge as
[VAULT_FORMAT.md](VAULT_FORMAT.md#sync-folder-files) says. Shared cases are in
`passkey_format_vectors.json` and `sync_vectors.json`.

### Health checks and browser fill

A passkey-only login is left out of browser fill, Android autofill, the breach
check and the weak, reused and old checks, which are about passwords. The
dashboard counts passkeys. A login with both keeps its password checks.

### Viewing and deleting passkeys

- A login's **View details** lists each passkey as "Passkey: *account* on
  *site*", with the day it was created and last used, and a **Delete passkey**
  button. Only the account name, site and dates are shown; the private key
  never is.
- **Delete passkey** asks first, then removes the passkey and records the
  deletion in `passkeys_deleted`, so folder sync deletes it on the other
  devices too. The website still has the public half: the dialog says to
  remove the passkey in the site's account settings as well.
- Deleting the only passkey of a login with no password would leave it empty,
  so that removes the whole login instead, with **Undo** as for **Remove**.
- A login with only a passkey shows "No password. This login signs in with a
  passkey." and has no **Show**, **Copy password**, **Replace**, **Copy
  login**, **Check breach** or **Duplicate**, and no weak, reused or old
  warning. **Edit** can give it a password, which is not added to
  **Previous**; a login with a passkey can also have its password cleared.
- **Duplicate** never copies passkeys: a passkey belongs to one account.
- Sync never adds an empty password to **Previous** when one device has the
  login with only a passkey and another has given it a password.
- Android does the same in a login's details (`LocalPasswordApp.kt`,
  `confirmDeletePasskey` in `PasswordModelEntries.kt`), with the same rules in
  `Vault.kt` and `FolderSync.kt`. `PasskeyDeleteDeviceTest` checks deleting on
  the emulator.

## Signing

The same on both apps, with shared test vectors:

- **Registration:** a new P-256 key from the system's secure random source,
  16 random bytes of credential ID, and an attestation object with format
  `none`, authenticator data, and the public key as a COSE key. The AAGUID is
  one fixed random value for Local Password, so a site can show which manager
  holds the passkey; later it can be added to the public list sites use for
  names and icons.
- **Sign-in:** authenticator data and an ECDSA signature over it and the hash
  of the client data.
- **Flags:** user present always; user verified only when the user unlocked
  with the passphrase, the recovery key or biometrics for this request;
  backup eligible and backed up both set, because passkeys sync between the
  user's devices.
- **Counter:** always 0, as Apple's and Google's synced passkeys do, so a
  passkey used on two devices never looks cloned to the site.
- **CBOR:** a small encoder for the few types needed, written in both apps and
  checked against the vectors. No CBOR library is added.
- **User approval:** every create and every sign-in shows the site and the
  account, and waits for the user, like browser fill. Nothing is signed in the
  background.

Built in `passkey_signing.py` (desktop) and `PasskeySigning.kt` (Android, in
the vault module, using Java's EC keys and BouncyCastle's P-256 curve only to
work out a public key from a stored private key). The AAGUID is
`b2dda68e-9b51-4776-9a74-31a91301b716`. Client data is written in WebAuthn's
field order (`type`, `challenge`, `origin`, `crossOrigin`) with its string
escaping, and the registration and sign-in answers are the `PublicKeyCredential`
JSON that browsers and Android's Credential Manager pass to websites, with
transport `internal` and `credProps.rk` true. Answers from both apps were also
checked with an independent WebAuthn server library (py_webauthn 2.7.0, not a
project dependency): registration, sign-in with and without user verification,
the AAGUID, "multi-device, backed up", a zero counter, and refusal for another
`rp_id`.

## Android (1.38.0)

- Local Password becomes a passkey provider for Android's Credential Manager,
  on Android 14 and later. On older versions nothing changes. The user turns it
  on in the system settings (Passwords, passkeys and accounts); the app's
  Settings has a Passkeys card that opens that screen.
- It uses `androidx.credentials`, Google's open-source Jetpack library for
  Credential Manager. It does not need Google Play services, and the app keeps
  working without them. (Lint suggests Google's Play services add-on, which is
  only for apps that ask other providers for credentials; `app/lint.xml` turns
  that suggestion off.)
- **Browsers only.** A browser sends the website's origin. The app accepts it
  only from browsers on Google's published list of privileged browsers, shipped
  inside the app (`trusted_browsers.json`, passed to Credential Manager's
  `CallingAppInfo.getOrigin`), and checks the passkey's `rp_id` against that
  origin as below. Other apps get no offer: telling which websites an app may
  speak for needs the site's Digital Asset Links file, which would mean going
  online.
- **Saving a passkey:** Android lists Local Password as a place to save it. The
  user unlocks the vault (passphrase, recovery key or biometrics); the passkey
  is saved in the login for the same site and user name, or in a new login with
  only the passkey, and the website gets the public key. A website that lists a
  passkey the vault already has for it gets "already registered"
  (InvalidStateError), after that unlock.
- **Signing in:** the vault is locked when Android asks, so Local Password
  offers "Unlock Local Password". After the unlock, the matching passkeys appear
  in Android's list. They stay unlocked in the app's memory for one minute and
  one pick (only a random token travels through Android); after that, picking
  one asks for the unlock again. The browser sends the hash of its own client
  data, which the passkey signs.
- For a trusted browser, Local Password is always listed, even when the device
  has no vault yet or the request cannot be used; choosing it then says why
  (for example "Open Local Password and create a vault first") instead of Local
  Password missing from the list with no explanation.
- **Not yet: sign-in suggestions (form autofill).** Some sites ask for a passkey only
  from the username box's suggestions ("conditional" sign-in, such as Google's demo at
  identity.chrome.dev). In a phone test on Android 17 with Chrome set to use another
  service, no third-party passkey appeared there, even with Local Password offering an
  action Android documents for that row, so the action was not kept. Those sites still
  work with a saved password; a site with a passkey button, or Android's passkey sheet,
  works with Local Password's passkeys. To retry when Chrome or Android change.
- When a site's login has a passkey but no password, password autofill says so instead
  of "No saved login matches".
- Every answer carries "user verified", because every one follows an unlock.
- When a passkey signs in, Android keeps a note of when (only its credential ID and the time,
  encrypted with an Android Keystore key, in the app's files left out of backups), because the
  vault is usually locked again by then. The next unlock in the app saves it as the passkey's
  last use, as the computer does, and deletes the note (`PasskeyUseNotes.kt`).
- Code: `PasskeyRequests.kt` (reading the requests and saving, tested in the
  vault module), `PasskeyProviderService.kt`, `PasskeyActivity.kt`,
  `PasskeySessions.kt` and `PasskeyProvider.kt` in the app.

## Browser extension and desktop (1.38.0)

- **Access:** the extension installs with today's permissions. Passkeys are
  off until the user turns them on in the extension, which then asks the browser
  for access to all websites (an optional permission). Turning them off removes
  that access.
- **Catching requests:** with access granted, a small script runs in each page
  and wraps `navigator.credentials.create` and `navigator.credentials.get` for
  public-key requests. Everything else, and every request the user sends
  elsewhere ("Use another device or security key"), goes to the browser's own
  WebAuthn as before.
- **Origin:** the extension's background takes the page's origin from the
  browser (the sender of the message), never from the page. The desktop app
  makes the client data itself from that origin and the challenge.
- **Native messaging:** two new actions next to `fill`, `passkey-create` and
  `passkey-get`, in version 2 of the message format. The desktop shows the same
  kind of approval window as browser fill, with the site, the account and,
  for sign-in, a choice when there are several passkeys.
- **Private keys never leave the desktop app.** The extension gets only the
  public results: credential ID, client data, authenticator data, signature
  or attestation object.

The desktop side is built in `passkey_requests.py` (the same request rules as
Android's `PasskeyRequests.kt`), `browser_bridge.py` and `browser_native.py`:

- Messages are `{"version": 2, "action": "passkey-create" | "passkey-get",
  "origin", "options"}`, where `options` is the page's WebAuthn options as JSON.
  Fill stays version 1. The origin must be canonical and secure (`https`, or
  `http` on `localhost`); requests are up to 64 KiB.
- Passkeys need the running desktop app: it holds the one copy of the vault that
  is written to. With no app listening, the helper answers `app_not_running`
  instead of opening its own unlock window.
- The app checks the site before asking anything (`passkey_refused`), then
  unlocks with the same ten-minute browser session as fill. A site that asks for
  `userVerification: "required"` gets the passphrase asked again for that
  request; only a request where the passphrase was entered sets the "user
  verified" flag.
- Creating shows the site, the account and where the passkey is saved (the
  login for the same site and user name, or a new passkey-only login), and
  saves the vault before the answer goes back. When the vault already has a
  passkey for this site that the site lists in `excludeCredentials`, the user is
  asked whether to tell the site: yes gives `passkey_exists`, no gives
  `cancelled`, as for any other request.
- Signing in lists the site's passkeys (only those in `allowCredentials` when it
  names some), signs with the one chosen and records its last use. No match gives
  `no_matching_passkey`.
- The client data is made by the app from the browser-reported origin and the
  challenge; the page never supplies it.

The extension side is in `extensions/shared/`:

- `popup.html` and `popup.js` hold the **Use Local Password for passkeys** switch. Turning it on asks
  the browser for `optional_host_permissions` (`https://*/*` and
  `http://localhost/*`); turning it off removes them. Safari does not show the
  switch; in Safari, passkeys come from the Mac AutoFill extension (see
  [Safari and other Mac apps](#safari-and-other-mac-apps)).
- `background.js` registers two content scripts only while that access is
  granted, and unregisters them when it is taken away: `passkeys-page.js` in the
  page's own JavaScript world, which wraps `navigator.credentials.create` and
  `get`, and `passkeys-relay.js` in the extension's isolated world, which passes
  requests on. Both run in the top frame only, at `document_start`.
- The page script hands public-key requests to Local Password and leaves the
  rest to the browser: password and federated requests, conditional
  (`mediation: "conditional"`) requests, and creation that asks for a
  `cross-platform` authenticator. If Local Password does not answer (the app is
  closed, the user cancels, there is no matching passkey), the request goes on
  to the browser's own WebAuthn, so security keys and the browser's own passkeys
  keep working. Only `passkey_exists` is returned to the page, as the
  `InvalidStateError` the WebAuthn standard asks for.
- The background takes the origin from the message's sender (the tab), accepts
  only the top frame and secure origins, allows one request at a time, and drops
  an answer whose origin differs from the request's.
- `extensions/test-passkeys.cjs` tests these pieces in Node, and
  `extensions/e2e/passkeys.test.cjs` loads the extension in real Chromium,
  creates a passkey on a test page, signs in and checks the signature.

## Safari and other Mac apps

The Mac app carries a second extension, `LocalPasswordAutoFill.appex`
(`app.localpassword.desktop.autofill`, macOS 14 and later), in
`Contents/PlugIns`. It is an AutoFill credential provider: once the user turns
on **Local Password** in **System Settings → General → AutoFill & Passwords**,
macOS offers it in Safari's passkey and password sheet, in Chrome on the Mac,
and in other apps' sign-in forms. Its code is in `packaging/macos/autofill/`.

- **It never reads the vault.** The extension is sandboxed and the vault stays
  in the app's own folder. It sends each request to the running desktop app
  over the same local socket as the Safari web extension, in the app group
  folder `<Team ID>.app.localpassword`. The app shows the site and account,
  asks for the passphrase or recovery key when locked, and waits for approval,
  exactly as for the browser extension. If the app is not open, the extension
  says so and the request goes back to macOS.
- **Only that socket accepts these requests.** They are protocol version 3:
  `system-passkey-get` and `system-passkey-create`. The listener for the
  browser helper refuses them.
- **macOS makes the client data.** It passes the SHA-256 of the client data,
  and the app signs that hash with the site's relying-party ID. The app never
  builds client data from an extension message. The relying-party ID must be a
  lowercase host that is not a public suffix.
- **Replies are checked on both sides.** The app answers with the credential
  ID, user handle, authenticator data and signature (or the attestation object
  for a new passkey), all base64url; the extension drops any reply for another
  site or with missing or extra fields.
- **Passwords too.** For a password fill, the extension asks with the
  browser-fill message (`fill`) and the site's `https` origin. Plain `http`
  pages get nothing.
- **Listed by name.** While the vault is unlocked, the app keeps macOS's
  list of its logins (`ASCredentialIdentityStore`) in step with the vault
  (`system_logins.py`): each login's domain and username, and each passkey's
  relying-party ID, account name, credential ID and user handle. No passwords
  or private keys. Safari then shows "mactest" under Local Password straight
  away; picking it lands in `prepareInterfaceToProvideCredential`, which sends
  the usual request (a `system-passkey-get` allowing only that credential, or a
  `fill`). The list stays while the vault is locked, so the app asks for the
  passphrase then. Settings → Browser fill → **List my logins in Safari and
  other apps** (on by default) empties it when turned off. The app calls macOS
  through `ctypes` (`macos_objc.py`); the replace call takes no completion
  handler, so no Objective-C block is needed.
- **Turning it on.** Only the person can. The app asks macOS to show its question
  (`ASSettingsHelper.requestToTurnOnCredentialProviderExtension`, macOS 15 and later) after
  a new vault, from Get set up and from **Settings → Browser fill**; on macOS 14 it opens
  the page in System Settings.
- **Signing.** The AutoFill entitlement is restricted: release builds embed a
  Developer ID provisioning profile in the extension
  (`app.localpassword.desktop.autofill`, secret `MACOS_AUTOFILL_PROFILE`) and
  another in the app (`app.localpassword.desktop`, secret `MACOS_APP_PROFILE`),
  and both carry the entitlement: System Settings lists the extension only when
  its app has it too (see
  [CODE_SIGNING.md](CODE_SIGNING.md#7-the-autofill-provisioning-profiles)).
  The browser helper is signed without it. Without both profiles, `sign.sh`
  leaves the extension out, and tag builds fail instead.
- **Tests.** `tests/test_macos_autofill.py` checks the message keys, texts,
  plist and signing wiring; the macOS workflows compile the extension, check it
  with `pluginkit`, and run `tools/check_autofill_bridge.py`, which sends real
  requests from the Swift code to the Python listener.

## Checking the site

Because the extension answers instead of the browser, it must make the
browser's own check:

- The origin must be `https`, or `http://localhost` for testing.
- `rp_id` must be the origin's host, or a parent domain of it that is not a
  public suffix (so `accounts.example.co.uk` may use `example.co.uk`, but never
  `co.uk`).
- The public suffix list comes from publicsuffix.org (Mozilla Public License
  2.0), is shipped as a data file and listed in the third-party notices.
- Sign-in offers only passkeys whose `rp_id` passes for the page's origin.

Built in `passkey_sites.py` (desktop) and `PasskeySites.kt` (Android, vault
module), following the HTML standard's "is a registrable domain suffix of or is
equal to". The list is `public_suffixes.txt` at the repository root, with the
same file in the Android assets and its licence in `public_suffixes.LICENSE.txt`.
`tools/update_public_suffixes.py` refreshes it before a release: it keeps every
rule (the ICANN and the private part, as browsers do), drops comments and
writes internationalised names as `xn--` labels, so both apps compare plain
ASCII, the form browsers report hosts in. The apps never download the list.
Hosts must be lower case; IP addresses, a trailing dot, paths, user names and
any scheme other than `https` (or `http` on `localhost`) are refused. When a
site names no `rp_id`, it gets its own host.

## Tests

- Shared vectors (`passkey_signing_vectors.json` beside the format vectors,
  made by `tools/make_passkey_signing_vectors.py`): CBOR, fixed test keys,
  challenges and origins with the expected authenticator data, client data,
  COSE keys, attestation object and JSON answers. Both apps produce
  byte-identical results and verify a signature made by Python and one made by
  Java (ECDSA signatures differ each time, so they are verified, not compared).
- Vault: round trips, unknown algorithms kept, passkey-only entries, version 3
  only when needed, the merge rules above, and 1.37.0's refusal message.
- Site checks (`passkey_site_vectors.json`, made by
  `tools/make_passkey_site_vectors.py` with every answer written by hand): the
  public suffix cases above, wildcard and exception rules, ports, IP addresses,
  `localhost`, upper-case hosts and internationalised names, checked by both
  apps against the real list.
- Offline: the import check described at the top.
- Each pull request's Android check saves a test copy, `LocalPassword-android-test`
  ("Local Password (test)", app ID `app.localpassword.preview`). It installs
  next to the real app with its own empty vault, so it can be tried on a phone
  without touching real logins. It is signed with a throwaway key, so uninstall
  the old test copy before installing a newer one.
- By hand on real devices before each release: Android 14 or later with Chrome
  and with a native app, and desktop Chrome and Firefox, on webauthn.io and on
  real sites such as GitHub and Google.

## Decisions

All three were agreed on 11 December 2026:

1. Add `androidx.credentials` to the Android app (1.38.0).
2. Passkey-only logins write vault version 3, so other devices must be on
   1.38.0 or later once one exists.
3. The extension's access to all websites is optional and only for passkeys.
