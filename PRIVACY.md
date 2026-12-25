# Privacy policy for Local Password

Local Password is a local password manager for Windows, macOS, Linux, and Android, with a browser extension for the desktop. This policy describes what the free core does with your data on each of them.

Last updated: 24 December 2026.

## Short version

- Your vault and passphrase stay on your device.
- There is no account, analytics, advertising, or crash telemetry in the free core.
- The only optional network uses are a breach check you start yourself and, on the desktop, an update check you start yourself or turn on to run weekly.
- Crash diagnostics are off unless you turn them on, and they never leave the device unless you export and share them.

## What stays on this device

- Saved passwords live in an encrypted vault file on this computer (or phone), with everything else you save in the vault: usernames, websites, notes, two-factor secrets, recovery words such as a wallet seed phrase, and passkeys (from 1.38.0). A passkey's private key never leaves the vault; signing in with it happens on the device, and the website receives only the signed answer you approve.
- Preferences such as theme, clipboard clear, auto-lock, lock-on-open, the update and diagnostics switches, and the date of the last update check stay on this device and hold no passwords.
- **Crash diagnostics (off by default).** When you turn on **Record crash diagnostics** in Settings, an unexpected error adds a record on the device (on the desktop, `diagnostics.jsonl` beside the vault; on Android and the iPhone, the app's private storage): the time, app version, operating system family and version (and, on the desktop, the Python version), the error's type, and the file name, line number, and function name of each step in the app's code that led to it. On the iPhone, iOS describes the crash to the app the next time it opens, and the app keeps only the time, the app and iOS versions, the kind of crash, and each step's module and position in the code. It never records the error message, values the code was handling, folder paths, passwords, or vault contents. At most 20 records are kept. **Export diagnostics** saves a readable copy where you choose, so you can read it before attaching it to a bug report. Turning the switch off deletes the records.
- **Touch ID (Mac app, off until you turn it on).** If you turn on **Unlock with Touch ID**, the Mac keeps your vault passphrase in its keychain, on this Mac only, and releases it to Local Password only after a Touch ID match. macOS recognizes your fingerprint; Local Password never receives it. Adding a new fingerprint, turning the switch off, or a passphrase change made elsewhere removes the stored passphrase.
- **Windows Hello (Windows app, off until you turn it on).** If you turn on **Unlock with Windows Hello**, Windows makes a key for Local Password that only Windows Hello can use, usually kept in the computer's security chip (TPM). The app saves your vault passphrase in your user folder (`windows-hello.json` in Local AppData), encrypted with a key that only that Windows Hello key can recreate, after your face, fingerprint or Windows Hello PIN. Windows checks you; Local Password never receives your face, fingerprint or PIN. Resetting Windows Hello, turning the switch off, or a passphrase change made elsewhere makes the saved copy unusable or removes it.
- **Safari and other apps (Mac and iPhone apps, on by default).** So that AutoFill can offer your logins by name, the Mac app gives macOS, and the iPhone app gives iOS, a list of each login's website and username, and each passkey's website, account name and ID. The system keeps that list on the device. Passwords and passkey private keys are never in it, and picking a login still needs you to approve or unlock in Local Password. Turning off **List my logins in Safari and other apps** (on the Mac, Settings → Browser fill; on the iPhone, Settings → AutoFill) empties the list.
- **Website codes and QR codes (from 1.40.0).** On Android and the iPhone, the camera is used only while **Scan a QR code** is open, and only after you allow it. The app looks for a QR code in the camera's picture on the device; it keeps no picture and sends nothing. You can open a saved picture or type the setup key instead, and on the desktop you choose a picture or paste one. Pictures are read once, on the device, and not kept. Opening a website's set-up link with Local Password hands that link to the app on the same device, nowhere else.
- Export vault, Import vault, Send vault, and Receive vault move the encrypted vault file. The passphrase is not inside those transfers.

## Android app

- **Biometric unlock.** If you turn it on, an encrypted secret that unlocks the vault is stored in the app's private storage, protected by an Android Keystore key that needs strong biometric authentication. Android recognizes your fingerprint or face; Local Password never receives biometric data. Turning biometric unlock off removes the stored secret.
- **Autofill.** When you choose Local Password to fill a form, Android gives the app details of that form, such as the app or website asking and which fields it has. After you unlock and pick a login, only that login is sent to that form. Local Password remembers which app you filled a login into (its package name) so it can offer that login there again. No form details leave the phone.
- **Moving logins to and from other password managers (from 1.39.0).** On Android this uses Android's credential transfer, which comes with Google Play services; on the iPhone, and on a Mac with macOS 26, Apple's own credential transfer. Nothing moves until you choose **Import from another app** or **Send to another app**, or pick Local Password in another app's list and then unlock and approve. The logins, passwords, passkeys (with their private keys), two-step codes and notes go from one app to the other on the device; Local Password sends nothing online. On Android, after each unlock Local Password tells Play services, on the phone, that it can appear in that list, with only its name, icon and a random identifier. The app that receives your logins keeps them under its own privacy policy.
- **Clipboard.** Copy puts data on Android's clipboard. From 1.40.0, filling a login that has a website code also copies its current code, ready to paste. Other apps and the system may keep it; clearing it is best-effort.
- **Backups and transfers.** Android backup is turned off for the app's private data. Encrypted backups, Export vault, Wi-Fi transfer, CSV export, and the sync folder go only where you choose, through Android's file picker. A document provider you choose may store files in its cloud.
- **Network use.** Wi-Fi transfer to a device you choose, and a breach check when you tap **Check breaches** on the Vault screen (described below). There is no update check; app stores handle updates.
- **Uninstalling** removes the vault stored in the app. Keep an encrypted backup and your recovery key.

The app shows this information under **Settings → About Local Password → Privacy information**.

## What can leave this device

- **Nothing by default.** Opening, generating, saving, locking, and exporting do not contact a Local Password server. There is no Local Password cloud account.
- **Optional breach checks (desktop and Android).** If you choose **Check breaches** (on the desktop also **Check breach** on one row), the app contacts Have I Been Pwned’s Pwned Passwords service using k-anonymity: only the first five characters of a SHA-1 password hash are sent. The password, full hash, vault file, and passphrase are never sent. Recovery words entries are never checked, so nothing about them is sent. Have I Been Pwned sees the request's IP address, like any web request, and the header `User-Agent: LocalPassword`. Results are kept only until the vault locks. You can stay offline; the vault still works.
- **LAN transfer.** Send vault / Receive vault talk to another device you choose on the same Wi-Fi. That is peer-to-peer for the encrypted file, not an upload to Local Password.
- **Sync over Wi-Fi (from 1.39.0, off until you turn it on).** If you turn on **Sync over Wi-Fi** on a device, it announces itself on the local network through the system's own Bonjour service, with a random name and a random value that only devices holding your vault can recognize, and swaps encrypted device copies (the same files the sync folder uses) with your other devices that hold the same vault. Before anything is swapped, both devices prove they hold the vault, over a connection encrypted with fresh keys. Connections go only to and from addresses on the local network; nothing goes to the internet or to a Local Password server, and the passphrase, recovery key and vault key are never sent. Copies received from your other devices are kept, still encrypted, in a private folder in the app's data. It runs only while the app is open and the vault unlocked.
- **Join over Wi-Fi (from 1.39.0).** While **Add a device** is open, the device announces on the local network that a device is waiting to be added, with a random name, a port and a random value, nothing about you or your vault. The new device only listens for that announcement; it announces nothing. The vault then moves with the same code-checked, encrypted exchange as Wi-Fi transfer, and only on the local network.
- **Sync folder.** If you choose a sync folder, each device writes its encrypted vault there as a file named with a random device ID. The app or service that shares the folder (Syncthing, Dropbox, and so on) carries that file under its own privacy policy and can see its name, size, and change times, not its contents. The passphrase and recovery key are never written to the folder.
- **Browser extension.** The Chrome, Brave, and Firefox extension talks only to the desktop app on the same computer. It receives only the login you approve, writes it into the page you are on, and stores or sends nothing else. If you turn on **Use Local Password for passkeys** in the extension, it asks the browser for access to all websites so it can notice when a page asks for a passkey; it passes that request and the page's address to the desktop app, and gives the page only the answer you approve. The passkey's private key never leaves the app. Nothing is stored by the extension or sent anywhere else, and turning it off removes the access.
- **Update check (desktop).** **Check for updates** in Settings asks GitHub's public API (`api.github.com`) for the newest release of Local Password, only when you press it. If you turn on **Check for updates once a week** (off by default), the app also asks when it starts and a week has passed since the last check. The request carries no account, cookie, app version, or vault data; like any web request, GitHub sees this computer's IP address and the request's `User-Agent: LocalPassword` header. The app reads only the release number from the reply. It never downloads or installs anything; **Open release page** opens the release in your browser when you click it.
- **Support the project.** On the desktop, **Support the project** in Settings opens a web page in your browser when you click it. The app sends nothing, and it never learns whether you donate.
- **Export help links.** Under **How to export from another password manager**, each password manager's name links to that maker's own export help. It opens in your browser only when you click or tap it; the app itself sends nothing.

## What we do not collect

The free core does not collect names, emails, vault contents, usage analytics, advertising identifiers, or crash reports. Crash diagnostics, if you turn them on, stay on your device; nobody receives them unless you send an exported file yourself.

## Third parties

- **Have I Been Pwned** — only if you run a breach check. See [haveibeenpwned.com](https://haveibeenpwned.com/).
- **GitHub** — only if you check for updates, or turn on the weekly check, under the [GitHub General Privacy Statement](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement).
- **PayPal** — only if you choose to donate, on PayPal's website under PayPal's privacy statement.
- **Bitcoin** — only if you choose to donate. Bitcoin payments are recorded on a public blockchain that anyone can read.
- Your operating system and other apps may keep clipboard contents after a copy. Clipboard clear in Local Password is best-effort.

## Contact

Email **rj268.dev@proton.me** with any privacy question or request. You do not need a GitHub account. To report a security problem privately, use the form at https://github.com/Rj268/local-password/security/advisories/new or email the same address with "Security" in the subject. For other questions, you can also open an issue at https://github.com/Rj268/local-password/issues. Do not include real vault passphrases, recovery keys, or decrypted password lists in reports.

## Changes

If this policy changes, the updated text ships with the app and in `PRIVACY.md` in the project, with a new "Last updated" date. Releases that add a permission or a network request update this policy and the store data safety answers first.
