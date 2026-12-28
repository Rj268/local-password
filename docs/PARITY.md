# Desktop, Android and iPhone: what each app does

All three apps read and write the same vault format ([VAULT_FORMAT.md](VAULT_FORMAT.md)) and share test vectors, so a vault moves between them unchanged. This page lists the features side by side. Where they differ, it says whether the difference is on purpose or still open.

Last checked for release 1.40.0.

## Same on all three

| Area | What every app does |
| --- | --- |
| Create | Characters or Words, length, character switches, **Also exclude**, strength meter in words |
| Vault | Search, favorites, categories, sort, archive, duplicate, password history, recovery words entries, passkeys (list and delete), one **Edit** dialog for every field |
| Website codes | **Vault → Codes** lists every two-factor code with the seconds left; **Add code** suggests the login; `otpauth://` set-up links open in the app; Google Authenticator's export comes in at once; a login may hold only a code ([WEBSITE_CODES.md](WEBSITE_CODES.md), shared `code_vectors.json`) |
| Password health | Weak, reused and older counts, worked out on the device, with review filters |
| Breach check | **Check breaches** (opt-in, after a confirmation): sends only 5-character SHA-1 prefixes to Have I Been Pwned, keeps results until the vault locks, adds a **breached** filter; same rules and test cases (`breach_check.py`, `BreachCheck.kt`, `AppModel.swift`) |
| Import and export | **Import vault** (Merge by default, or Replace), **Export vault**, **Import CSV** with a report, **Export CSV** (with a spreadsheet-safe option). The iPhone calls them **Add logins from a vault file** and **Open a different vault file**, **Export the vault file**, **Import a CSV file** and **Export as CSV** |
| Automatic backups | A daily copy the first time the vault changes each day, and one before each import, merge or CSV import; the last 10 of each; **Restore backup**; changing the passphrase deletes the backups the old one opens |
| Sync folder | The same folder format and merge rules; **Use the other device's passphrase**; **Join my other devices** on a device with no vault (`folder_sync.join_folder`, `FolderSync.join` in Kotlin and Swift) |
| Join over Wi-Fi | **Settings → Sync over Wi-Fi → Add a device** shows a code; **Join my other devices → Over Wi-Fi** on the new device takes only the code. The offer is Wi-Fi transfer's CPace exchange, announced by Bonjour as `_lpjoin._tcp` with nothing about the vault; the new device only browses. Both then turn on Sync over Wi-Fi (`wifi_join.py`, `WifiJoin.kt`, `WifiJoin.swift`) |
| Sync over Wi-Fi | **Settings → Sync over Wi-Fi**: devices with the same vault find each other by Bonjour (DNS-SD) on the local network, prove the vault with a Noise NNpsk0 handshake keyed from the vault key, and swap device copies with the sync-folder merge; local addresses only, one or the other with a sync folder (`wifi_sync.py`, `WifiSync.kt`, `WifiSync.swift`, shared `wifi_sync_vectors.json`) |
| Manage devices | **Settings → Sync folder → Manage devices** lists the other devices whose copies this one holds (kind and first four characters of the device ID) with **Remove**; removals travel in each copy's optional `forgotten` list, and a removed device's copy is merged once, then deleted (`folder_sync.py`, `FolderSync.kt`, `FolderSync.swift`, shared `sync_vectors.json`) |
| Send / Receive vault | Wi-Fi transfer with a pairing code, through a CPace key exchange; version 1 (for 1.32 and earlier) removed in 1.37.0 |
| Get set up and Security checkup | Same rules and the 30-day reminder for a copy off the device (`vault_checkup.py`, `Checkup.kt`, `CheckupView.swift`) |
| Clipboard | Clears after a chosen delay, and when the vault locks |
| Diagnostics | Opt-in crash diagnostics and activity log, with the same events and counts; **Export diagnostics** |
| Danger zone | **Delete vault** at the bottom of Settings: offers an export, needs DELETE typed, and erases the vault and its automatic backups from that device |
| About | Version line with **Copy**, **User guide**, **Report a problem**, **Tell a friend** (copies the website address in the app's language) |
| Languages | English and Spanish |

## Different on purpose

| Area | Desktop | Android | iPhone | Why |
| --- | --- | --- | --- | --- |
| Filling logins | Browser extension, through the app; **Settings → Browser fill** sets it up. On a Mac also an AutoFill extension for Safari and other apps | Android Autofill service; **Turn on Autofill** sets it up | AutoFill extension for Safari and other apps; **Settings → AutoFill** opens the iPhone's setting | Each platform's own fill mechanism |
| Passkeys | Created and used in Chrome, Edge, Brave and Firefox through the extension, which turns them on, and on a Mac in Safari and other apps through the AutoFill extension; with the app open | Created and used in the browser through Android's Credential Manager (Android 14 and later); **Settings → Passkeys** | Created and used in Safari and other apps through the AutoFill extension | Each platform's own passkey mechanism. Windows apps other than the browser are not supported yet |
| Get set up, third step | **Check for updates once a week**; on a Mac also **Fill passwords in Safari and other apps** | **Turn on Autofill** | **Turn on AutoFill** | Android updates come from the store; desktop has no store |
| Updates | **Check for updates** (opt-in, weekly) | None in the app | None in the app | Google Play, Zapstore or the APK page handle updates |
| Locking | Auto-lock after inactivity; **Ask to unlock when the app opens**; **Confirm before reveal** | Lock delay after leaving the app; **Lock the app** with biometric unlock | Lock delay after leaving the app; unlock with Face ID or Touch ID | Phones leave the app constantly; desktops stay open in the background |
| Recovery sheet | **Print recovery sheet** at setup | **Show key again** | **Show the recovery key again** | Printing from a phone is rare; writing the key down works on both |
| One window | One window per vault, **already open** message | Not needed | Not needed | Android runs one copy of an app |
| Third-party licenses | **Settings → About**, in the Windows and macOS builds that bundle a Python runtime and GTK; the Linux package uses the system's libraries | **Settings → About** | **Settings → About** (the word lists; no bundled libraries) | Only builds that bundle libraries have notices to show |
| Set-up links shared as text | — | **Share → Local Password** | — | Some Android cameras and QR scanners show some set-up links only as text; the iPhone's camera opens them as links |
| Reading a QR code | **Add a code**: a picture or a pasted screenshot | **Scan a QR code**: the camera or a picture | **Scan a QR code**: the camera or a picture | The site's QR code is usually on the computer's own screen, and many computers have no camera |
| Code after a filled password | Copied when the browser extension fills, while the app is open | Copied when Autofill fills | Offered above the keyboard by iOS | The browser helper stops as soon as it has answered, so without the app nothing could clear the copied code |
| Long lists | 100 entries at a time, with a button for more | Lazy list | Lazy list | GTK lists slow down with thousands of rows |
| Moving to and from other password managers | CSV import and export; on a Mac with macOS 26 also **Send to another app** and receiving from other apps, through Apple's credential transfer | Also **Import from another app**, and Local Password appears in other apps' import lists, through Android's credential transfer with Google Play services; moves passkeys too ([CREDENTIAL_EXCHANGE.md](CREDENTIAL_EXCHANGE.md)) | CSV import and export; with iOS 26 also **Send to another app** and receiving from other apps, passkeys included | Windows, Linux and older Macs have no such transfer; items moved on a phone or a newer Mac reach them through sync |
| Unlock without typing | Touch ID on a Mac, Windows Hello on Windows; on Linux the fingerprint reader, after the passphrase was typed once since the app started | Fingerprint or face | Face ID or Touch ID | Linux's fingerprint service only says match or no match and cannot guard a saved passphrase, so there it stays in the app's memory (`desktop_biometrics.py`) |
| Crash diagnostics | File, line and function of each step | File, line and method of each step | Position in the app's code of each step, from iOS's own description, recorded the next time the app opens | A Swift app cannot record its own crash; iOS hands over the description |

## Still open

| Area | Desktop | Android | iPhone | Next step |
| --- | --- | --- | --- | --- |
| Several passwords at once | **Number of passwords** in Create | One at a time | One at a time | Low demand on a phone; add if asked for. |

## Keeping this page true

When a change adds or changes a feature in one app, either make the same change in the other apps in the same pull request, or add a row here saying why not. The pull request template asks which platforms a change touches.
