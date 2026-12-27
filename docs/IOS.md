# iPhone app

The iPhone app is a third app with the same vault: it opens the files the
computer and Android apps write, and writes files they open. Like them, it works
without an account or a server and sends nothing over the internet unless the
user turns on the optional breach check. It is written in Swift and uses only
Apple's own frameworks (CryptoKit, Security, Foundation, SwiftUI and
AuthenticationServices), so it adds no third-party packages.

Safari passkeys come with it: the AutoFill extension that gives passwords and
passkeys to iPhone apps and Safari is the same piece that can make Local
Password a passkey provider on the Mac (see [PASSKEYS.md](PASSKEYS.md)).

## Requirements

- iOS 17 or later, the first version that lets a password manager provide
  passkeys.
- To build and sign: Xcode 26 or later on GitHub's macOS 26 machines (App Store
  Connect refuses uploads built with an older SDK; from April 2027 it needs the
  iOS 27 SDK), and the maintainer's Apple Developer account, which already signs
  and notarizes the Mac app.
- To test: an iPhone on iOS 17 or later, with builds installed through
  TestFlight.

## Layout

| Path | What it holds |
| --- | --- |
| `ios/LocalPasswordKit` | Swift package with everything that is not screens: the vault format, entries and their edit rules, passkey records, the generator, the vault passphrase rule and the recovery-key check, sync, Wi-Fi transfer, two-step codes (TOTP) and the site match AutoFill uses, and passkey signing. Its tests read the same vectors as the desktop and Android tests, from `android/vault/src/test/resources`. It carries an unchanged copy of the EFF word list and its licence; `tests/test_ios.py` checks the copy matches. |
| `ios/App` | The SwiftUI app: `LocalPassword.xcodeproj` and the `LocalPassword` folder, which Xcode reads as a whole, so a new Swift file needs no project change. Bundle ID `app.localpassword`. |
| `ios/App/AutoFill` | The AutoFill credential provider extension (bundle ID `app.localpassword.autofill`): passwords, two-step codes and passkeys. |
| `ios/App/LocalPasswordTests` | Tests of the app's own code (`AppModel`) and of the AutoFill extension's steps and screens, run inside the app in a Simulator: `xcodebuild test -scheme LocalPasswordTests -configuration Release ENABLE_TESTABILITY=YES`. They delete the vault they make, so they refuse to run on a device or beside another vault. |
| `ios/App/LocalPasswordUITests` | The walkthrough, which taps through the screens and takes pictures of them, and the App Store screenshots. |
| `ios/App/Shared` | Code and texts both the app and the extension use: where the vault file lives, the Face ID key, the App Group, and the String Catalogs. |

The app and its extension share the vault through an App Group container
(`group.app.localpassword`), so the extension can fill without the app open; a
vault kept in the app's own folder before is moved there once. The Face ID key
is in the same group's keychain. The extension unlocks the vault itself, with
Face ID or the passphrase, and keeps nothing unlocked after it closes. It writes to the
vault only to save a new passkey and to note when a login or passkey was last used. While the vault is unlocked, the app gives iOS a list of each login's
domain and username and each passkey's account name and IDs
(`SystemLogins` in the kit, `SystemLoginStore` in the app), never a password or
key, so Safari offers them by name above the keyboard and in the passkey sheet.
Picking one opens the extension, which unlocks and fills that login. Settings →
AutoFill → **List my logins in Safari and other apps** (on by default) empties
the list. The person can also tap the key above the keyboard and choose Local
Password; logins for the site come first, and every login shows the website it is saved for. On iOS 18 it also fills two-step codes. A build without the App Group
entitlement (the unsigned Simulator build in CI) keeps the vault in the app's
own folder.

## How the app keeps the vault

- **One encrypted file** in the app's Application Support folder, written in one step with
  complete file protection (unreadable while the iPhone is locked). The copy before the last
  save is kept next to it.
- **Not in backups.** As on Android, the folder is left out of iCloud and computer backups.
  Settings → Export the vault file saves the encrypted file to Files or sends it by AirDrop.
- **Face ID unlock** keeps the vault's data key in the Keychain, readable only after Face ID
  or Touch ID on this device and only while the iPhone has a passcode
  (`biometryCurrentSet`, `WhenPasscodeSetThisDeviceOnly`). Unlocking this way needs no
  scrypt run. A new face or finger removes the key, and so does a passphrase change; the app
  then asks for the passphrase and says why.
- **Auto-lock** after leaving the app: immediately, or after 1, 5 (default) or 15 minutes.
  The app switcher shows a cover instead of the logins, also over an open sheet
  (`coveredSheet` in `Views/PrivacyCover.swift`, used for every sheet).
- **Copies** stay on the iPhone (no Universal Clipboard) and expire after 30 seconds by
  default; locking clears a copy the app made.
- **Backups** (Settings → Backups), as on Android: a copy of the vault file before the first
  change each day, and one before opening another vault file, adding logins from one, a CSV
  import or a restore. Ten daily copies and ten others are kept, encrypted and left out of
  iCloud and computer backups. Restore backs up the current vault first. A copy made with
  another passphrase asks for that passphrase or its recovery key.
- **Change passphrase** (Settings) checks the current passphrase or recovery key, then seals
  the logins with a new passphrase, a new recovery key and a new data key, as on the other
  apps. The backups and Wi-Fi sync copies on this iPhone that the old passphrase opens are
  deleted, and Face ID unlock is turned off because it held the old data key. If the app locks
  while the keys are made, nothing changes and the lock screen says so.

- **Last used:** copying from a login, filling it with AutoFill or signing in with its passkey
  stamps the time (`LastUse.swift`), never the modified time. Copies are saved with the next
  change, when the app locks or is left, or within a minute; AutoFill saves at once.
- **Diagnostics** (Settings, off by default), with the same activity events and counts as the
  other apps (`Diagnostics.swift`). Crash records come from MetricKit, which describes a crash
  the next time the app opens; only the kind of crash, the versions and the positions in the
  code are kept, in the app's own folder, left out of backups.

## Getting a vault onto the iPhone

All of these stay offline:

- **A file:** AirDrop, a cable (Finder on a Mac, or iTunes or the Apple Devices
  app on Windows), or any folder the Files app can open. The app opens the
  `.vault` file with its passphrase or recovery key and keeps its own copy. It
  declares the `.vault` file type (`app.localpassword.vault`), so a file sent by
  AirDrop or opened from Files or Mail offers Local Password; the copy iOS puts in
  Documents/Inbox is deleted once the vault is opened or the sheet is closed.
- **Wi-Fi transfer:** the same pairing code exchange (CPace on X25519) as the
  other apps (`TransferPake.swift` and `VaultTransfer.swift`), checked against
  `transfer_vectors.json` and by a send and receive between two offers on the
  same Mac in the tests. iOS asks the user to allow local network access the
  first time. The other apps find a sender by a broadcast on the network; an
  iPhone app may only send or hear broadcasts with Apple's multicast
  entitlement, which Apple grants on request. Until it has that, the iPhone
  shows its address with the pairing code, and when receiving the person types
  the address the other device shows.
- **Sync folder:** a folder the user picks in the Files app, with the same
  `.lpsync` files and merge rules as the other apps (`FolderSync.swift` and
  `LoginMerge.swift`, ports of the Kotlin files), checked against `sync_vectors.json` and a sync file the
  computer wrote. Which app keeps that folder in step between devices is the
  user's choice, as on the computer: iCloud Drive, or another app that shares
  a folder in Files. The app keeps a bookmark to the folder, reads and
  writes through `NSFileCoordinator`, asks iCloud for files it has not
  downloaded yet, and syncs after an unlock, after each change and every 45
  seconds while unlocked, like Android. When another device uses a different
  passphrase, Settings offers to switch this iPhone to it, after a backup.

## Phases

| Phase | What ships | Tested by |
| --- | --- | --- |
| 1 | `LocalPasswordKit`: scrypt, LPV2 and LPV1, the entries and their rules, the name rule, passkey records (this pull request). | `swift test` on GitHub's macOS machines, against `format_vectors.json`, `name_vectors.json`, `passkey_format_vectors.json`, `computer.vault`, `android.vault` and `decomposed-passphrase.vault`. |
| 2 | The app: create a vault (passphrase and recovery key), unlock, Face ID, auto-lock, list, search, add, edit, delete, generator, copy with clipboard expiry, open a vault file (also from AirDrop, Files and Mail), export. English and Spanish. | `swift test` for the shared rules (generator, passphrase rule, edits) against the shared vectors; CI builds the app and walks through it in a Simulator (create a vault, add a login, lock, unlock) with screenshots, and fails if a text has no Spanish translation; then a TestFlight build on the maintainer's iPhone. |
| 3 | The sync folder and Wi-Fi transfer (both done). | Shared vectors, plus a sync and a transfer with the computer and Android apps. |
| 4 | Two-step codes in the app (done), and AutoFill for passwords and two-step codes in Safari and other apps (written; needs a signed build). | `swift test` against `totp_vectors.json` and the site-match cases; CI builds the app with the extension; then TestFlight. |
| 5 | Passkeys on iPhone: signing ported and checked against `passkey_signing_vectors.json`; the extension saves new passkeys and signs in with them. Then Safari on the Mac, through the same kind of extension in the Mac app ([PASSKEYS.md](PASSKEYS.md#safari-and-other-mac-apps)). | `swift test` against the shared signing vectors; CI builds the extension and checks it declares passkeys; then TestFlight, webauthn.io and demo.yubico.com, as for Android. |
| 6 | Parity with the other apps: change passphrase, backups and restore, adding logins from a vault file, CSV import and export, duplicate, password history with Use again, sort and category filter, deleting a passkey, recovery words entries, the opt-in breach check, Get set up and Security checkup, and Report a problem and Tell a friend (done). | `swift test` against `import_vectors.json`, `csv_export_vectors.json`, `recovery_words_vectors.json`, the strength corpus and the breach vectors; the walkthrough in the Simulator. |

The first App Store release comes after phase 5, so the iPhone app and Safari
passkeys ship together. TestFlight builds come earlier, for testing only.

## Passkeys on iPhone

The AutoFill extension also answers passkey requests (iOS 17 and later):

- **Saving a passkey:** when a website makes a passkey and Local Password is chosen, the
  extension unlocks, shows the website and account, and saves the passkey in the login for
  the same site and user name, or in a new login with only the passkey (the same rule as
  Android, `PasskeyLogins.withPasskey`). It reads the vault file again just before saving, and
  the app reads the file again when it comes back to the front, so neither overwrites the
  other. A website that already has a passkey from this vault is told so.
- **Signing in:** when Local Password is picked for a passkey request, the passkeys saved for
  that website are listed above the logins; choosing one signs the request in the extension.
- **Who checks the website:** iOS checks that the website may use the passkey's rp_id before
  it asks the extension, so the iPhone does not need the Public Suffix List the computer and
  Android use.
- **Listed by name:** the app keeps iOS's list (`ASCredentialIdentityStore`) in step with the
  vault: each passkey's relying-party ID, account name, credential ID and user handle, no
  private keys. iOS then offers the passkey by name in its own sheet; picking it lands in
  `prepareInterfaceToProvideCredential`, which unlocks and signs with that passkey only. A
  passkey saved by the extension joins the list before the extension closes. Turned off in
  Settings, the list is emptied and the person picks Local Password instead, as on Android.
- The private key never leaves the vault: signing uses CryptoKit on the iPhone, the signature
  counter stays 0, and backup eligible and backed up are set, as on the other devices.

## Translations

Every text is in `ios/App/Shared/Localizable.xcstrings` (a String Catalog) with
Spanish, worded as in the Android app. Messages from `LocalPasswordKit` are English in the
package and translated by the app (`KitText.translate`); `tests/test_ios.py` checks each one
has an entry. CI reads the texts Xcode found in the code (`tools/check_ios_strings.py`) and
fails if one has no Spanish translation.

## Rules the Swift code keeps

- Lengths count Unicode code points, as the computer does.
- Unknown entry keys (`totp`, `passkeys`, keys a later release adds) are kept
  and written back unchanged.
- A vault with a login that has only a passkey is written as plaintext
  version 3; otherwise version 2.
- The scrypt work area is cleared before it is freed.

## Open questions

- **Mac passkeys (decided):** the Mac AutoFill extension does not read the
  vault. It asks the running desktop app over the app group socket, and the app
  unlocks, asks for approval and signs ([PASSKEYS.md](PASSKEYS.md#safari-and-other-mac-apps)).
- **App Store listing:** the description, keywords and screenshots; the privacy answer is
  in "Privacy manifest" below.
- **AutoFill memory:** an AutoFill extension gets much less memory than the app, and
  scrypt at N = 2^17 needs 128 MiB. Unlocking with Face ID there uses the stored data key and
  no scrypt, and the extension tries Face ID first. Unlocking with the passphrase inside the
  extension runs scrypt; whether that fits is measured on a real iPhone with TestFlight.
- **Export compliance:** App Store Connect asks about encryption on every upload. The app uses
  Apple's CryptoKit (AES-GCM, HMAC, SHA-256, X25519, P-256) and its own scrypt and CPace built on
  them, to protect the user's own vault. For build 2 (1.38.0) the maintainer answered
  "Standard encryption algorithms instead of, or in addition to, the encryption in Apple's
  operating system" and "not available in France", so France stays out of the App Store
  countries until a French (ANSSI) declaration is filed. The same answers are given for each new
  build.
- **iOS 27 SDK:** from April 2027 App Store Connect accepts only apps built with the iOS 27 SDK
  (Xcode 27); build 2 got that warning (ITMS-90725). Both iPhone workflows pick the newest
  released Xcode on GitHub's macOS 26 machines, so they switch as soon as GitHub installs
  Xcode 27. If it is not there by March 2027, move `runs-on` to the image that has it.

## TestFlight

`.github/workflows/ios-testflight.yml` builds the app from `main`, signs it with Apple's
automatic signing and uploads it to App Store Connect. It runs only when started by hand
(**Actions → iPhone TestFlight → Run workflow**). The build number is the workflow's run
number, so each upload is higher than the last.

Set up once, by the maintainer:

1. **Identifiers** (developer.apple.com → Certificates, Identifiers & Profiles): the App Group
   `group.app.localpassword`; the app ID `app.localpassword` and the extension's app ID
   `app.localpassword.autofill`, each with **App Groups** (that group) and **AutoFill
   Credential Provider** turned on. Automatic signing can create these, but making them by
   hand avoids a failed first run.
2. **App Store Connect → Apps → +**: an iOS app named Local Password with the bundle ID
   `app.localpassword`.
3. **App Store Connect → Users and Access → Integrations → App Store Connect API**: a team key
   with the **Admin** role, so automatic signing can create the distribution certificate (App
   Manager cannot). Download the `.p8` file once; Apple does not offer it again. Use a separate
   key from the Mac notarization key, so each can be revoked on its own.
4. **GitHub → Settings → Environments → New environment** `ios-release`, limited to the `main`
   branch, with **Required reviewers** ticked and yourself added, so an upload waits for your
   approval before it can read the key. Add these secrets: `APPSTORE_KEY` (the whole text of the
   `.p8` file), `APPSTORE_KEY_ID`, `APPSTORE_ISSUER_ID` and `APPLE_TEAM_ID`. Enter them there
   yourself; never paste them into an issue, a chat or a commit.

The key is written to the runner's temporary folder for the upload and removed at the end.

The archive itself is signed ad hoc (`ios/App/archive.sh`), without the key or a certificate; only
the export signs it, with Apple's cloud-managed distribution certificate. Letting Xcode sign the
archive made a new **Apple Development** certificate, named **Created via API**, on every build
machine, until the account reached its limit and builds stopped with "Choose a certificate to
revoke". `tools/check_ios_signature.py` checks the AutoFill and App Group entitlements in the
archive, and again in the signed app before it is uploaded; every pull request makes the same archive.
If that message ever returns, revoke only the **Development** certificates named **Created via
API**, never a **Developer ID** or **Distribution** one.

## Privacy manifest

`ios/App/LocalPassword/PrivacyInfo.xcprivacy` and `ios/App/AutoFill/PrivacyInfo.xcprivacy`
declare no tracking and no collected data. The app reads `UserDefaults` only for its own
settings (reason `CA92.1`). The opt-in breach check sends a 5-character SHA-1 prefix that
Have I Been Pwned answers at once; nothing is kept for the developer, so the App Store privacy
answer is "Data Not Collected". If a network request is added, update both files and the
App Store answers.
