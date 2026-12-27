# Security notes for Local Password

Local Password encrypts saved passwords on this computer. It is not a guarantee of absolute security. Treat this document as an honest summary of what the app does and does not do.

## What is protected

- The vault file (`saved.vault`) uses authenticated encryption (AES-GCM).
- Passphrases and recovery keys are run through scrypt before they can unlock the vault.
- LPV2 vaults can open with either the passphrase or a one-time recovery key. Neither is stored in plaintext.
- Export vault writes the encrypted file. The passphrase is not inside that export.
- Import vault on the desktop verifies the chosen file opens with its passphrase or recovery key before it offers to replace the current vault, and it saves an encrypted backup of the current vault first.
- Desktop automatic backups (`backups/` beside the vault) are byte-for-byte copies of the encrypted vault, written atomically with owner-only permissions. They are never decrypted to make them. Changing the passphrase deletes the backups sealed with the current vault's key material, so the old passphrase and recovery key cannot open a lingering copy of this vault. The copies of other devices that Sync over Wi-Fi keeps are deleted for the same reason, on every app. Backups of a different vault, such as the one an import replaced, are kept and still open with that vault's own passphrase or recovery key.
- New vault passphrases must clear a pattern-aware strength estimate of about 50 bits in every app. The estimate counts common passwords, names, places, everyday words, EFF words, keyboard runs, sequences, years, and repeats at their real cost. Together with scrypt, this protects a stolen vault file against offline guessing.
- Send vault stops after three wrong pairing codes, so a guesser on the network has at most 3 chances in 1,000,000 per offer.
- On Windows, copied passwords are marked so they are left out of clipboard history and cloud clipboard sync.
- Copied passwords are cleared after the chosen delay (15 seconds, 30 by default, or 1 minute; or never) on desktop and Android, and at once when saved passwords lock or the desktop window closes. The clipboard is cleared only while it still holds the copied password, so text you copied since is left alone. On Android 10 and later, an app in the background cannot read the clipboard to check, so a timer that fires there clears it anyway. Android 13 and later also hide copied passwords from the clipboard preview.
- Exports are created with owner-only permissions (0600 on macOS and Linux) from the first byte, and a symbolic link at the chosen path is refused. CSV export can mark cells that start with `=`, `+`, `-` or `@` so a spreadsheet shows them as text instead of running them as formulas.
- Receive vault lists every device it hears offering a vault, by address, and connects only to the one you pick; the sending device shows its address to compare. The sending device listens only on its local network address, not on every network interface.
- Since 1.36.0 the pairing code never crosses the network. Both devices run CPace, a password-authenticated key exchange (X25519 and SHA-512, as in draft-irtf-cfrg-cpace), confirm they derived the same key, and only then is the vault sent, encrypted with AES-256-GCM under that key. A device that watches or intercepts the exchange learns nothing about the code, and each connection, from a receiver or a device pretending to send, allows one guess at it. The desktop and Android share test vectors for every step, and both check the CPace draft's own X25519 test vectors (draft 21, Appendix B.1), including its low-order points.
- On Android, saved passwords lock after the lock delay when you leave the app, even when app lock is off.
- The desktop app has no code path that writes saved passwords unencrypted. A plaintext file left by very early versions is only read, to move it into the encrypted vault.
- Only one desktop copy of the app opens a given vault at a time. Every save, passphrase change, recovery-key upgrade, and first-vault creation also checks that the vault file is still the one this window read, so a second copy, a sync tool, or a restored file is not silently overwritten. If the file now opens with a different passphrase, the window locks. Import vault and Restore backup replace the file on purpose, after you confirm and after a backup of the current file is saved.
- Android applies vault changes one at a time on top of the latest saved list, and a change that finishes after you lock does not unlock the vault again.
- Password health checks (weak, reused, stale) run only against entries already in the local vault. The weak check also applies the pattern-aware estimate and flags a saved password it puts under about 50 bits. Results are cached per entry in memory while the vault is open and hold no password text.
- Autofill on Android and the browser extension fill a login only when its saved site is the requested site, with `www.` and the bare domain treated as one site and a saved address without a scheme read as `https://`. The browser extension also requires the same port and an https saved address.
- Android Autofill believes the website a form reports only when the app showing it is a browser on Google's list of privileged browsers and its installed signing certificate matches the one on that list. The list is bundled with the app (`trusted_browsers.json`) and refreshed per release with `android/tools/update_trusted_browsers.py`. For any other app, Autofill offers the logins you have filled into that app before; the first time, it offers every login and warns that the app is not a browser, naming the site it claims. Filling a login into an app links that login to the app's package name and, from 1.40.0, to the certificates it is signed with. An app with the same name but another signer is not offered that login first, and the screen warns that it may be a copy. A link made by an older version has only the name until you next fill the login there.
- Android Autofill fills and saves only fields of one website: a field that a page takes from another website is left out.
- On Android, the screens that give a login to another app ignore taps while another app draws over them, and say so.
- Logins saved from Android's save prompt stay in the app's memory behind a one-time token until you unlock the vault and approve them, for at most 10 minutes. The password is never put in an Intent.
- The browser extension's native host asks the open desktop app over a local socket (a named pipe on Windows). Each side proves it holds a 32-byte random key that the app writes to the vault folder with owner-only permissions at start-up and deletes when it quits. Each connection gets 5 seconds to prove it, on its own thread, so one that never answers cannot hold up later fills. Requests and replies are length-limited JSON, a reply is accepted only for the site that was asked, and every fill still needs your approval in the app.
- A sync folder holds one file per device, sealed with the vault key like the vault itself (AES-GCM), so the service that shares the folder sees only file names (a random device ID), sizes, and times. The passphrase and recovery key are never written there. A file that does not open with this vault's key is never merged; it is listed as another passphrase until you enter that passphrase. After a passphrase change, the old passphrase still opens another device's file until that device uses the new one, and **Manage devices** can remove the file of a device you no longer have; the service that shares the folder may keep earlier versions of these files. A file that fails authentication is skipped and reported, and a device's own file is used as the merge base only when it is byte-for-byte the one it last wrote, so a replaced or damaged file cannot turn into deletions.
- The optional update check (desktop) asks GitHub's API for the newest release tag and uses only its version number. It builds the release-page link itself, never follows links from the reply, and never downloads or installs anything, so a forged reply can at worst show a wrong version number.
- Opt-in crash diagnostics record only the error type and the file, line, and function of each step in the code, never error messages or values, so a record cannot contain a password. They are kept on the device (at most 20) and deleted when the switch is turned off.
- Optional breach checks use Have I Been Pwned’s k-anonymity range API: only the first five characters of a SHA-1 password hash leave the computer or phone. The password, full hash, vault file, and passphrase are never sent. Results stay in the current unlocked session. An answer larger than 2 MiB is refused unread.
- The vault, sync-folder files and settings are written to a temporary file, flushed, renamed into place, and the folder is flushed too (except on Windows), so a crash, full disk or power cut leaves the old file or the new one, never part of one. The one exception is the file that Android writes to a sync folder, described below.

## What is not guaranteed

- Clipboard clearing is best-effort. Other apps or the operating system may keep a copy after Local Password clears its own clipboard contents.
- From 1.37.0, Send vault / Receive vault speak only version 2. A device on 1.32 or earlier is refused, without counting as a wrong code, and has to be updated. Version 1 sent the pairing code unencrypted, and 1.36.0 still falls back to it with those devices: a device that can intercept traffic (for example by ARP spoofing) can force that fallback and see the code, though the vault stays encrypted with its passphrase either way. Update both devices to 1.37.0 to rule it out.
- A device on the network can hold a Send vault offer busy for a few seconds per connection without guessing codes, or end the offer with three wrong codes. This can delay a transfer but cannot reveal the vault.
- Sync over Wi-Fi does not hide that a device is there. On a computer or iPhone its announcement carries the device's network name, and someone who recorded an announcement can repeat it on another network to find out whether a device with the same vault is there ([docs/WIFI_SYNC.md](docs/WIFI_SYNC.md#2-finding-the-other-devices)).
- macOS and Linux do not yet mark copied passwords as concealed for clipboard managers.
- Auto-lock hides decrypted entries after idle time in this app session. It does not erase residual memory the operating system may still hold. On the desktop, an open dialog is closed when auto-lock fires, and unsaved edits in it are discarded.
- **Unlock with your fingerprint** (Linux, off by default) makes a locked vault a little less protected. Linux's fingerprint service only answers match or no match and cannot guard a secret, as a Mac's keychain or Windows Hello can. So the app keeps the passphrase in its memory until you quit. While the vault is locked, the app closes its memory to your other programs and to crash dumps, but an administrator, or a computer that writes memory to an unencrypted swap file or hibernates, can still expose it. Only the fingerprint service's own answer counts: a match sent by another program is ignored.
- The one-copy check uses operating-system file locks in the vault folder. On network or synced folders that cannot lock, a second copy can open; the check before each save still refuses to overwrite a changed file. The check covers copies under the same user account and data folder only.
- **Ask to unlock when the app opens** (desktop) is optional and off by default. When on, the app asks for the passphrase at startup if a vault already exists. The vault is encrypted on disk either way; this only decides whether the app asks straight away or when you first open the vault.
- The update check and the weekly check send a request to api.github.com, which sees this computer's IP address. The app has no automatic updater: installing a new version is up to you, and so is checking the download ([Checking a download](#checking-a-download)).
- Breach checks need a network request to api.pwnedpasswords.com when you choose Check breaches. Turning the device offline simply means that check cannot run; the vault still works.
- Generator strength labels estimate search-space size from length and alphabet (or word count), which is accurate for generated passwords. The vault passphrase check and the saved-password health check use a pattern-aware estimate instead. None is a proof that a password is safe against every attacker. The pattern estimate only knows about 40,000 common passwords, names, places, and English and Spanish words (`common_words.txt`), the EFF word list, keyboard rows, sequences, years, and repeats. It misses, for example, other languages, longer keyboard zig-zags, and what someone who knows you could guess.
- Android Autofill does not check Digital Asset Links, so a native app that has never been linked to a login is offered every login, and the screen asks you to check the app first. Check the app before you choose one. A browser missing from the bundled list is treated as an app until the list is refreshed.
- On Windows, the browser bridge's key file and named pipe rely on the per-user permissions of `%LOCALAPPDATA%` and Windows' default pipe access rules rather than permissions the app sets itself (it sets owner-only permissions on macOS and Linux). Another account on the same computer that can reach the pipe still has to prove it holds the key.
- After you unlock for the browser, fills ask only for approval for 10 minutes or until the vault locks. During that window, another program running as your user that can read the bridge key could ask for a fill; it would still need your approval in the app. Malware running as your user is outside what Local Password can protect against.
- Autofill site matching does not use the Public Suffix List, so it does not treat other subdomains (`login.example.com`) as the same site as `example.com`; save a separate entry for them.
- Sync conflicts are decided field by field, by the time each field was changed, so a device whose clock runs ahead wins (by at most 10 minutes over a device with the right time), and anyone who can write to the folder and knows the vault key can add or change entries. Versions before 1.40.0 keep the whole login that changed last, so while one of your devices still runs one of them, a small change there can bring an older password back; update every device. Deletions are remembered for 180 days; a device that has not synced for longer can bring deleted entries back. Android writes its file in place through the system file picker's provider, so a sync app can briefly see a partly written file; it fails authentication, is skipped, and is read again at the next sync.
- The printed recovery sheet is as sensitive as the key itself. The print dialog may offer printing to a file; a file written that way is not encrypted.
- Losing both the passphrase and the recovery key makes the vault unrecoverable by design. There is no backdoor.
- This project has not yet published an independent security audit. Treat that as an open item before relying on it for high-risk use.

## Checking a download

Every release lists the SHA-256 of each file in `SHA256SUMS.txt`. Check a download with `sha256sum -c --ignore-missing SHA256SUMS.txt` (Linux), `shasum -a 256 FILE` (macOS), or `Get-FileHash FILE` (Windows PowerShell). A matching checksum shows the file arrived intact; it does not show who made it, because the list sits beside the file.

From 1.32.0, the Windows ZIP, Linux `.deb`, and macOS DMGs are built by GitHub Actions from the tagged commit, and each carries a signed [GitHub artifact attestation](https://docs.github.com/actions/security-for-github-actions/using-artifact-attestations) (Sigstore). With the GitHub CLI, run:

```sh
gh attestation verify LocalPassword-windows.zip --repo Rj268/local-password --source-ref refs/tags/v1.32.0
```

Use the version you downloaded in `--source-ref`. The check succeeds only when the file is byte-for-byte what this repository's workflow built from that release tag. Without `--source-ref`, a file built for a pull request would also pass. Version 1.31.10 and earlier were built before this and have no attestation.

Android comes from two sources signed with different keys:

- **GitHub Releases and Zapstore.** The APK is signed with the project's release key. `apksigner verify --print-certs` must report the certificate SHA-256 digest `bb632177825face88f440d8acfa9a32b67f4d046be2e671f85edb28bde4e6ba7`.
- **Google Play.** Google signs the app it delivers with its Play app signing key, certificate SHA-256 `c6a65e2de46846dab76679377d6ad86a16401134e680b2378fee7a71f4e13b56`.

From release 1.36.0, the APK from GitHub also has an attestation from the Draft release workflow, which builds it from the tag:

```sh
gh attestation verify LocalPassword-1.36.0-android.apk --repo Rj268/local-password --signer-workflow Rj268/local-password/.github/workflows/draft-release.yml
```

Android refuses to update an installed copy with an APK signed by another key, so the Play version and the GitHub or Zapstore version cannot update each other. To switch, use **Export vault**, keep your passphrase or recovery key, uninstall, install from the other source, and import the vault. Uninstalling deletes the vault stored in the app.

None of this is code signing. From 1.37.0 the Mac apps are also signed with the project's Apple Developer ID and notarized by Apple, so Gatekeeper opens them without a warning. The Windows download has no Authenticode certificate yet, so SmartScreen still warns ([code signing policy](docs/CODE_SIGNING.md)).

## Public distribution status

See the [release checklist](docs/RELEASING.md).

1. Privacy policy: shipped as `PRIVACY.md` and summarized in Settings → About.
2. Independent security review: still needed before claiming an audit. The vault format is written down in [docs/VAULT_FORMAT.md](docs/VAULT_FORMAT.md), with test vectors a reviewer can check against both apps.
3. Code-sign Windows (and macOS when applicable) when certificates are available; see [docs/CODE_SIGNING.md](docs/CODE_SIGNING.md). Until then, downloads carry checksums and signed build attestations ([Checking a download](#checking-a-download)).
4. Recovery and import overwrite warnings remain visible in the UI.

## Reporting issues

Use **Report a vulnerability** on the repository [Security page](https://github.com/Rj268/local-password/security/advisories/new). If you cannot use GitHub, email **rj268.dev@proton.me** with "Security" in the subject; do not put exploit details in a public issue. Include the affected version, operating system, and reproduction steps using synthetic data. Never attach real vaults, passphrases, recovery keys, signing keys, or decrypted password lists.
