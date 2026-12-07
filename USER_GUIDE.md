# Local Password — quick guide

## First time

1. Open Local Password.
2. Skim or skip the short welcome.
3. Open **Create**, choose **Generate password**, then **Save to Vault** and give it a name.
4. Choose a passphrase. It must pass a strength check: common passwords, keyboard runs, and short patterns are refused. Four random words (the Words mode in **Create** makes them) pass; five or more are stronger. Write down the recovery key shown once.
5. Next, type the two words of the recovery key that the app asks for. This checks you wrote it down; **Back** (desktop) or **Show key again** (Android) shows the key again. On the desktop, **Print recovery sheet** prints it instead.

After the first save, **Get set up** (on the desktop Dashboard, and at the top of the Android Vault) lists three steps: the recovery key, a copy of the vault off this device (**Export vault** or a sync folder), and on Android **Autofill**, on the desktop **Check for updates once a week**. It goes away when they are done, or choose **Hide**. The desktop welcome also offers the weekly update check; it stays off unless you tick it.

**Security checkup**, below it, is worked out on the device with nothing sent: when the vault last left this device (by export or sync, flagged after 30 days or if never), whether a sync folder is on, and how many passwords are weak or reused.

**Language:** the apps are in English and Spanish and follow the system language. On Android 13 and later you can pick one for this app alone under **Settings → Apps → Local Password → Language**. On the desktop, change the system language, or start the app with `LANGUAGE=es` (Linux). The browser extension follows the browser's language.

Coming from another password manager? Choose **Import passwords** in the welcome dialog or on the empty Vault page. **How to export from another password manager** lists where to find the CSV export in Chrome or Edge, Firefox, Bitwarden, 1Password, LastPass, and KeePassXC. The export file is not encrypted: delete it after importing.

## Every day

- **Create** — Characters or Words. Use the length slider and switches to choose options. Use **Also exclude** when a site rejects certain symbols. Passwords stay masked until you choose **Show**. **Number of passwords** lets you generate a batch.
- **Vault** — Search and filter saved accounts. Choose **View details** to show account details and password actions. Use the star to mark a favorite. Choose **Edit** to change any field (name, username, website, password, two-factor key, category or notes) in one place. Extra actions such as archive, duplicate, and history are under **Manage**. Long lists show 100 entries at a time; choose **Show more** at the bottom for the next 100. Search updates when you pause typing.
- **Lock** — Hides the vault until you unlock with the passphrase or recovery key.
- **Settings → Ask to unlock when the app opens** — Optional. When on, the app asks for the passphrase as soon as it starts. Your vault is encrypted on disk whether this is on or off.
- **One window per vault** (desktop) — Opening Local Password again while it is open shows **Local Password is already open**; switch to the window you already have. If another app such as a sync tool replaces the vault file while it is open, your next change is not saved: the window shows the latest version so you can make the change again.
- **Two-factor codes** — Optional. When a site offers an authenticator app, paste its setup key or `otpauth://` link into **Edit → Two-factor key (TOTP)**. The entry's details then show the current six-digit code and **Copy code**. CSV imports from Bitwarden, 1Password, LastPass, and KeePassXC bring these keys along. Keeping the code in the same vault as the password is convenient but means one passphrase protects both; keep a separate authenticator for accounts where you want two independent factors.
- **Password health** — Weak means the password is short or follows a common pattern, such as a well-known password, a word with a year, a keyboard run, or a repeat. It is a local estimate, not a guarantee.
- **Autofill** (Android and the browser extension) — Offers logins whose saved website matches the site, counting `www.example.com` and `example.com` as the same. Other subdomains, such as `login.example.com`, need their own entry.
- **Android: which site** — In Chrome, Firefox, Edge and other well-known browsers, Autofill shows the site and offers its logins. In other apps it offers the logins you filled into that app before; the first time, it offers every login and says the app is not a browser, so check you are in the app you expect.
- **Android: save a new login** — After you sign up or sign in with a password Local Password does not have, Android offers to save it. Choose Save, then unlock to name it. If that site and username already have a different password, choose **Update password** or **Save as new login**.
- **Settings → Browser fill** (desktop) — Install the Local Password extension in Chrome, Edge, Brave or Firefox, then select **Set up browser fill**. The app registers the helper it ships with in every browser you have used on this computer; **Remove** undoes it. Run it again after moving the app or installing another browser. **Get the extension** opens the install steps. Safari needs no setup here: from 1.37.0 the Mac app carries the extension for Safari 18.4 or later. Open the app once, then turn on **Local Password** in **Safari → Settings → Extensions**; the app must be open when you fill.
- **Browser extension with the app open** — Unlock once in the app; for the next 10 minutes, or until the vault locks, each fill asks only which login to use. Nothing is filled or submitted without that choice.
- **Vault → Check breaches** (desktop and Android) — Optional. Asks a public leak list whether a password appeared in known breaches. Only a short hash prefix is sent — not the password or vault. The password-health summary above search is calculated locally.

## Backup

- **Settings → Export vault** copies the encrypted file. Keep it private.
- **Import vault** first asks for the passphrase or recovery key of the file you chose and tells you how many entries it holds. With a vault already on this computer, **Merge** is the default: it keeps every entry from both, and a name with a different password is kept beside the existing one. **Replace this vault** is a separate choice. Either way, an encrypted copy of the current vault is saved first.
- **Automatic backups** — An encrypted copy of the vault is kept once per day you make changes (the last 10 are kept), and before every import, merge, or CSV import (a separate last 10). On the desktop they are in the `backups` folder next to the vault; on Android they are inside the app, so uninstalling deletes them. **Settings → Restore backup** lists them; restoring works like Import vault with **Replace this vault**. Backups open with the passphrase that was in use when they were made, so changing the passphrase removes this vault's backups. Backups of a vault that an import replaced are kept. Export a fresh copy afterwards if you want one.
- **Sync folder** — Keeps your computers and phone in step. On each device, open **Settings → Sync folder**, choose **Choose sync folder**, and pick the same shared folder (one that Syncthing, Dropbox, or a similar app keeps in step; on Android, a folder the system file picker can open). Each device writes its own encrypted file there and merges the others' when you unlock, after each change, every 45 seconds, and when you choose **Sync now**. The status line says when it last synced and what changed.
  - If a device was set up with a different passphrase, the status says so and offers **Use the other device's passphrase**. Enter that passphrase or its recovery key: both vaults are merged, and afterwards this device opens with the other device's passphrase and recovery key, not its old ones. Android turns biometric unlock off; turn it on again in Settings.
  - When two devices change the same entry before syncing, the newer change wins and the other password stays in the entry's history. Keep device clocks set automatically, since a clock that runs ahead wins conflicts.
  - Deletions reach a device that syncs within 180 days. A device left unsynced for longer can bring deleted entries back; delete them again.
  - **Import vault** with **Replace this vault**, and **Restore backup**, do not delete anything on the other devices. At the next sync the replaced vault is merged with what the folder holds, so entries it no longer has come back on this device too. Remove unwanted entries afterwards, and they are removed everywhere.
  - **Turn off sync** stops syncing but leaves this device's file in the folder; delete it there if you no longer want it. Files of devices you no longer use also stay until you delete them.
- **Passphrases with accents** — A passphrase such as `café` unlocks whichever way the keyboard encodes the accent, so a vault made on one device opens on another.
- Send / Receive vault moves that encrypted file to another device on the same Wi-Fi. The passphrase is not sent. On a computer with no vault yet, a received vault is saved only after its passphrase or recovery key unlocks it. After three wrong pairing codes the offer stops and nothing is sent; start a new offer to try again. Vaults up to 16 MB can be sent; for larger ones, use Export vault and copy the file. Version 1.31.10 and earlier receive at most 1 MB, so update both devices before sending a larger vault. Since 1.36.0 the pairing code is never sent over the network: both devices prove they know it with a key exchange, and the vault travels encrypted with the resulting key. From 1.37.0, a device on 1.32 or earlier is refused with a message to update it. 1.36.0 still talks to those devices with the older exchange, which sends the code unencrypted, so update both devices.

## Android lock

- The vault locks after you leave the app, 5 minutes by default. Choose Immediately, 1, 5, or 15 minutes under **Settings → Lock delay**; **Lock now** locks right away. The generator stays usable.
- **Lock the app** (optional) hides the whole app, including the generator, and enables biometric unlock. With it on, the lock delay starts at Immediately unless you chose another.

## Privacy

Nothing is uploaded for analytics or advertising. Passwords stay on your devices; a sync folder only ever holds encrypted files. See `PRIVACY.md` and `SECURITY.md`.

## Updates and diagnostics

- **Settings → Updates → Check for updates** (desktop) asks GitHub whether a newer release exists. Turn on **Check weekly** to have the app ask when it starts, at most once a week. When there is one, **Open release page** opens it in your browser; download and install it yourself, and check the file as [SECURITY.md](SECURITY.md#checking-a-download) describes.
- **Settings → Diagnostics → Record crash diagnostics** (desktop and Android) is off until you turn it on. It keeps a note of where in the code an unexpected error happened, with no passwords or error text. To report a bug, choose **Export diagnostics**, read the file, and attach it if you are happy to. Turning the switch off deletes the notes.
- **Settings → Diagnostics → Keep an activity log** (desktop and Android) is also off until you turn it on. It notes when each sync, import and Wi-Fi transfer happened and how many logins it added, changed, removed, renamed or skipped: counts only, never names, usernames, addresses or passwords. It keeps the last 200 events. **Export diagnostics** includes it, and turning the switch off deletes it. Turn it on if logins appear or disappear unexpectedly, so the next report shows what happened.
- **Settings → About** shows the version line (app version, system and toolkit) with **Copy**, and **User guide** and **Report a problem**, which open these pages in your browser. Paste the version line into a report. **Tell a friend** copies the address of the Local Password website so you can share it; nothing is sent.

## Troubleshooting

- **Windows says "Windows protected your PC".** The desktop builds are not code-signed yet, so SmartScreen warns about any new download. Check the file first ([Checking a download](SECURITY.md#checking-a-download)), then choose **More info**, then **Run anyway**.
- **macOS says Apple could not verify Local Password.** The Mac builds are not notarized yet. Check the file first, then open **System Settings → Privacy & Security**, scroll to **Security**, and choose **Open Anyway** next to Local Password. macOS asks once more; after that it opens normally.
- **"Local Password is already open"** (desktop). Only one window per vault can run, so two copies cannot overwrite each other. Switch to the open window; if you cannot find it, check the taskbar or Dock, or sign out and back in.
- **"The vault was changed by another Local Password window or another app".** Something replaced the vault file while it was open, usually a sync or backup app copying the file itself, or a second copy of the app. Your last change was not saved; the latest version is shown, so make the change again. Point sync apps at the **Sync folder**, not at the vault file.
- **Autofill does not offer a login.** The saved website must match the site: `www.example.com` and `example.com` count as the same, but `login.example.com` needs its own entry. Check the login's **Website** in **Edit**. On Android, also check Local Password is chosen under the system's Autofill service setting. The browser extension fills only `https://` pages.
- **Sync says a device uses another passphrase.** That device's vault was set up with a different passphrase. Choose **Use the other device's passphrase** and enter that passphrase or its recovery key; both vaults are merged, and this device then opens with the other device's passphrase.
- **A login appears twice, with "(other device)" or "(imported)" after the name.** Two devices, or an import, had the same name with different passwords, so both were kept. Open both, keep the one you want, and delete the other.
- **A deleted login came back.** A device that had not synced for more than 180 days still had it, or a vault was replaced or restored from a backup that had it. Delete it again; the deletion reaches every device that syncs. Turning on the activity log shows which sync or import brought it back.
- **Android: uninstalling deletes the vault.** The vault lives inside the app. Before you uninstall, or switch between the Google Play and GitHub or Zapstore versions, use **Settings → Export vault** and keep your passphrase or recovery key.
- **Something else.** Choose **Settings → About → Report a problem**. Include the version line, and if you turned them on, the exported diagnostics after reading the file. Never attach a real vault, passphrase or recovery key.
