# Moving logins and passkeys between password managers

From 1.39.0 the phone apps, and the Mac app on macOS 26, can move logins, passwords,
two-step codes, notes and **passkeys** to and from other password managers on the same
device, without a CSV file. All of them use the FIDO Alliance's
[Credential Exchange Format](https://fidoalliance.org/specs/cx/cxf-v1.0-ps-20250814.html)
(CXF, version 1): one app hands the other a JSON description of its items.

| | Import into Local Password | Export from Local Password |
|---|---|---|
| Android | **Settings → Move vault → Import from another app**. Android lists the password managers that can export; the user picks one and approves there. | Another app starts its import and the user picks **Local Password** in Android's list. Local Password shows which app is asking and sends only after the user unlocks the vault. Tested December 2026: Bitwarden listed Local Password and imported from it; Google Password Manager's import listed no other app ("Install a password manager"), so moving into Google needs a CSV file for now. |
| iPhone (iOS 26 or later) | In the other app (for example Apple Passwords), export and pick **Local Password**. iOS opens Local Password, and the items are added once the vault is unlocked. With no vault yet, the app asks to create one and send again. | **Settings → Import and export → Send to another app**: a confirmation, then Face ID, Touch ID or the iPhone passcode, then the user picks the app in Apple's sheet. |
| Mac (macOS 26 or later) | In the other app (for example Apple Passwords), export and pick **Local Password**. macOS opens Local Password, and the items are added once the vault is unlocked, or created. | **Settings → Vault file → Send to another app**: a confirmation, then Touch ID or the Mac's password, then the user picks the app in Apple's list. |
| Windows, Linux, older Macs | Not offered: these systems have no such transfer. Moved items reach the computer through sync. | Not offered. |

## Offline and security

- Nothing moves unless the user starts it in one app and approves it in the other.
  An export always needs the vault unlocked (passphrase, recovery key or biometrics),
  and the screen first says which app is asking. Unlocking is the approval.
- The data goes from one app to the other **on the same device**: on Android through a
  temporary file in the importing app's private storage that the exporting app is
  allowed to write once; on iPhone and Mac through the system. Local Password sends
  nothing online.
- On Android, the transfer comes with **Google Play services**
  (`androidx.credentials.providerevents` and its `providerevents-play-services` part, which brings Google's
  `play-services-identity-credentials`). Play services shows the list of apps and
  passes the transfer file between them. These libraries add no Android permissions.
  They are not open source, so their code can't be read; this is the only closed-source
  code in the app, and it runs only during a transfer and when Local Password registers
  itself (below). Phones without Play services can't use the transfer, and the rest
  of the app works the same.
- After each unlock, the Android app tells Play services, on the phone, that it can
  appear in the export list, with its name, icon and a random identifier
  (`CredentialTransfer.exportId`, kept in the app's private settings). An export
  request that does not carry that identifier is refused without showing anything,
  so other apps can't open the export screen directly.
- The export screen uses `FLAG_SECURE` (no screenshots), and biometrics start only
  when the user taps for them, after reading who is asking.
- On iPhone, Apple's `ASCredentialImportManager` and `ASCredentialExportManager` carry
  the transfer; the AutoFill extension declares `SupportsCredentialExchange` so iOS lists
  Local Password as a destination. An import token that iOS hands over is used once,
  after unlock. Sending asks for a confirmation and the device owner (Face ID, Touch ID
  or passcode) even though the vault is already open. The Swift bridge
  (`AppleCredentialExchange`) turns Apple's types into the same CXF JSON the other
  platforms read, so the import and export rules stay in one place.
- On the Mac the same two Apple classes do the work. Apple offers them to Swift only, so
  the app carries a small library, `LocalPasswordTransfer.bundle`
  (`packaging/macos/transfer`), built for macOS 26 and loaded only there. It shares the
  iPhone's `AppleCredentialExchange` for Apple's types, and passes the CXF JSON to and
  from `app_transfer.py`; `credential_exchange.py` reads and writes it. The logins are
  handed to the library only after the user has confirmed, passed Touch ID or typed the
  Mac's password, and picked the app; if the vault locks before that, nothing is sent.
  Only the signed app with its AutoFill extension can take part, because macOS knows a
  password manager by that extension.
- macOS delivers another app's logins as a user activity, which AppKit takes only after
  `finishLaunching`. GTK's event loop never calls it, so the library does when the window opens.
  Quit in the Dock and logging out then end the process through AppKit, so the library first has
  the app do what closing its window does. `tools/check_mac_transfer.py` checks this on macOS 26.
- Before an import adds anything, the apps keep a backup copy of the vault
  (Android: `before-import`, iPhone and Mac: `before-app-import`).
- An exported passkey includes its private key: that is what moving a passkey means.
  The receiving app is responsible for it from then on.
- The optional activity log notes `import_app` and `export_app` with counts only.

## What is kept

Reading follows `credential_exchange.py`, with `CredentialExchange.kt` and
`CredentialExchange.swift` checked against the same cases in
`android/vault/src/test/resources/credential_exchange_vectors.json`
(written by `tools/make_credential_exchange_vectors.py`).

- Only major version 1 is read; another major version is refused with a message to
  update Local Password. Transfers over 32 MiB, nested deeper than 64 levels, or with
  more than 5,000 items are refused.
- Each item becomes at most one login:
  - **basic-auth**: the first one gives the username and password.
  - **totp**: the first one becomes the two-step code (plain base32 for SHA-1, 6 digits,
    30 seconds; an `otpauth://` link otherwise). An unusable one is counted, not kept.
  - **note**: all notes, joined with a blank line.
  - **passkey**: kept when it is a valid P-256 (ES256) key, at most 50 per login,
    one per credential ID. Others are counted.
  - The website is the first scope URL, else `https://` and the first passkey's site.
    The username falls back to the first passkey's account name.
  - The first tag becomes the category; `favorite: true` is kept; `creationAt` and
    `modifiedAt` become the dates unless missing, negative or more than a day ahead.
- An item with no password, no usable passkey and no usable two-step code is skipped
  (`no_password`, or `nothing_to_keep` when it had neither a login nor a passkey). Up to
  1.39.0 an item with only a two-step code was skipped too. A password with a line break is
  skipped (`multiline_password`). A field over the vault's limits skips the item
  (`invalid_field`).
- Every other credential type (cards, addresses, documents, SSH keys, Wi-Fi, extra
  logins in one item...) is counted by type and listed in the import report as not
  brought over.
- Names: the title, else the website, else "Imported 1", "Imported 2"... A name used
  twice in one transfer gets " (2)", " (3)"... Then the import merges into the vault
  like a CSV import, after a backup.

## What is sent

- Every entry, archived ones too, as one account with a random ID, in the order of the
  vault. Each item has a stable ID (the first 16 bytes of the SHA-256 of its name),
  its title, website, category as its tag, favourite, and creation and change times.
- Credentials: basic-auth (username, and password as a concealed field), the two-step
  code (secret in base32 with its settings), notes, and each passkey with its private
  key. Password history is not part of CXF and stays behind.
- On Android, only the credential types the importing app asks for are sent; an item
  left with none is not sent.
