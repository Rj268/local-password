# Privacy policy for Local Password

Local Password is a local password manager. This policy describes what the free core does with your data.

## Short version

- Your vault and passphrase stay on your device.
- There is no account, analytics, advertising, or crash telemetry in the free core.
- The only optional network use is a breach check you start yourself.

## What stays on this device

- Saved passwords live in an encrypted vault file on this computer (or phone).
- Preferences such as theme, clipboard clear, auto-lock, and lock-on-open stay on this device and hold no passwords.
- Export vault, Import vault, Send vault, and Receive vault move the encrypted vault file. The passphrase is not inside those transfers.

## What can leave this device

- **Nothing by default.** Opening, generating, saving, locking, and exporting do not contact a Local Password server. There is no Local Password cloud account.
- **Optional breach checks.** If you choose **Check breaches** (or **Check breach** on one row), the app contacts Have I Been Pwned’s Pwned Passwords service using k-anonymity: only the first five characters of a SHA-1 password hash are sent. The password, full hash, vault file, and passphrase are never sent. You can stay offline; the vault still works.
- **LAN transfer.** Send vault / Receive vault talk to another device you choose on the same Wi-Fi. That is peer-to-peer for the encrypted file, not an upload to Local Password.
- **Sync folder.** If you choose a sync folder, each device writes its encrypted vault there as a file named with a random device ID. The app or service that shares the folder (Syncthing, Dropbox, and so on) carries that file under its own privacy policy and can see its name, size, and change times, not its contents. The passphrase and recovery key are never written to the folder.
- **Browser extension.** The Chrome, Brave, and Firefox extension talks only to the desktop app on the same computer. It receives only the login you approve, writes it into the page you are on, and stores or sends nothing else.
- **Support the project.** On the desktop, **Support the project** in Settings opens a web page in your browser when you click it. The app sends nothing, and it never learns whether you sponsor.

## What we do not collect

The free core does not collect names, emails, vault contents, usage analytics, advertising identifiers, or crash reports.

## Third parties

- **Have I Been Pwned** — only if you run a breach check. See [haveibeenpwned.com](https://haveibeenpwned.com/).
- **GitHub Sponsors** — only if you choose to sponsor, on GitHub's website under GitHub's privacy statement.
- Your operating system and other apps may keep clipboard contents after a copy. Clipboard clear in Local Password is best-effort.

## Contact

For privacy or security concerns, use the private reporting form at https://github.com/Rj268/local-password/security. For other questions, open an issue at https://github.com/Rj268/local-password/issues. Do not include real vault passphrases, recovery keys, or decrypted password lists in reports.

## Changes

If this policy changes, the updated text ships with the app and in `PRIVACY.md` in the project.
