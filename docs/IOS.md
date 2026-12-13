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
- To build and sign: Xcode on GitHub's macOS machines, and the maintainer's
  Apple Developer account, which already signs and notarizes the Mac app.
- To test: an iPhone on iOS 17 or later, with builds installed through
  TestFlight.

## Layout

| Path | What it holds |
| --- | --- |
| `ios/LocalPasswordKit` | Swift package with everything that is not screens: the vault format, entries, passkey records, and later sync, Wi-Fi transfer, the generator and passkey signing. Its tests read the same vectors as the desktop and Android tests, from `android/vault/src/test/resources`. |
| `ios/App` (phase 2) | The SwiftUI app. |
| `ios/AutoFill` (phase 4) | The AutoFill credential provider extension: passwords, then passkeys. |

The app and its extension share the vault through an App Group container, so
the extension can fill without the app open. The extension unlocks the vault
itself, with the passphrase or Face ID, and keeps nothing unlocked after it
closes.

## Getting a vault onto the iPhone

All of these stay offline:

- **A file:** AirDrop, a cable (Finder on a Mac, or iTunes or the Apple Devices
  app on Windows), or any folder the Files app can open. The app opens the
  `.vault` file with its passphrase or recovery key and keeps its own copy.
- **Wi-Fi transfer:** the same pairing code exchange (CPace on X25519) as the
  other apps, checked against `transfer_vectors.json`. iOS asks the user to
  allow local network access the first time.
- **Sync folder:** a folder the user picks in the Files app, with the same
  `.lpsync` files and merge rules as the other apps, checked against
  `sync_vectors.json`. Which app keeps that folder in step between devices is
  the user's choice, as on the computer.

## Phases

| Phase | What ships | Tested by |
| --- | --- | --- |
| 1 | `LocalPasswordKit`: scrypt, LPV2 and LPV1, the entries and their rules, the name rule, passkey records (this pull request). | `swift test` on GitHub's macOS machines, against `format_vectors.json`, `name_vectors.json`, `passkey_format_vectors.json`, `computer.vault`, `android.vault` and `decomposed-passphrase.vault`. |
| 2 | The app: create a vault (passphrase and recovery key), unlock, Face ID, auto-lock, list, search, add, edit, delete, generator, copy with clipboard expiry, open a vault file, export. | Unit tests, plus a TestFlight build on the maintainer's iPhone. |
| 3 | Wi-Fi transfer and the sync folder. | Shared vectors, plus a transfer with the computer and Android apps. |
| 4 | AutoFill for passwords and two-step codes in Safari and other apps. | TestFlight. |
| 5 | Passkeys on iPhone and in Safari on the Mac, through the same extension: signing and the site check ported and checked against `passkey_signing_vectors.json` and `passkey_site_vectors.json`. | TestFlight, then webauthn.io and demo.yubico.com, as for Android. |

The first App Store release comes after phase 5, so the iPhone app and Safari
passkeys ship together. TestFlight builds come earlier, for testing only.

## Rules the Swift code keeps

- Lengths count Unicode code points, as the computer does.
- Unknown entry keys (`totp`, `passkeys`, keys a later release adds) are kept
  and written back unchanged.
- A vault with a login that has only a passkey is written as plaintext
  version 3; otherwise version 2.
- The scrypt work area is cleared before it is freed.

## Open questions

- **Mac passkeys:** the Mac app is not sandboxed and keeps its vault in its own
  folder. An AutoFill extension is sandboxed, so it needs the vault in a place
  both can reach. This is decided in phase 5, after the iPhone extension works.
- **App Store listing:** the name, the privacy details ("Data Not Collected")
  and screenshots, written when phase 2 has screens to show.
