# Release notes

All notable changes are listed here, newest first. Headings follow [Keep a Changelog](https://keepachangelog.com/en/1.1.0/): `## [VERSION] - DATE`, with the date the release tag was created. Versions without a date predate the release tags.

## [Unreleased]

## [1.40.2] - 2027-01-01

A small release for computers. On Android it works the same as 1.40.1, and on the iPhone the same as 1.40.0.

### Highlights

- On computers, **Settings → Danger zone** now says that uninstalling Local Password keeps your encrypted vault and its automatic backups on the computer, and that **Delete vault** erases both. The guide and the privacy policy say the same.
- **Settings → Browser fill** says to choose **Remove** before you uninstall, because uninstalling leaves the browsers' entries behind. They hold no passwords and start nothing.
- From now on, every Windows version is tested by installing it, saving a vault, uninstalling it, installing it again and opening the same vault.

### For developers

- The Microsoft Store package is now tested the way people use it: the installed app saves a vault and sets up browser fill, Windows uninstalls it and installs it again, the same vault and its automatic backup open, a login is filled into a page in a real browser after it is approved, and Remove and Delete vault leave no browser entry, vault or backup.
- Every Windows build now has to save a vault and open it again, both installed from the ZIP and as the Microsoft Store package. Before, the installed app was only started. The same self-test on Mac and Linux also saves a change as the app does, and opens the vault with the recovery key.
- Windows: browser fill always registers its paths with backslashes. Started from an MSYS2 shell, the app wrote forward slashes, which Firefox refuses.

## [1.40.1] - 2026-12-30

Only the Android app changes. On computers and the iPhone, this version works the same as 1.40.0.

### Highlights

- Android: you can create a vault and open one again. From 1.36.0 to 1.40.0 the app closed at that moment, on every phone.
- A vault you made with an earlier version is still on the phone and opens again after the update. **Do not uninstall the app**, because that deletes the vault.
- From now on, an Android version is released only after the finished app has made, saved and opened a vault on an emulator.

### Fixes

- Android: the app no longer closes when it reads or writes a vault. Everything that needs an open vault works again with it: autofill, passkeys, website codes, sync, import and export.

### For developers

- The cause: the `vault` module packed its own copy of `org.json` into the app. Android has that class too and always uses its own. When R8 shrinks the app, as it has since 1.36.0, it changed the calls to fit the packed copy, and Android's class does not have those. The copy is now used only to compile and to test on a computer.
- `tools/check_android_app.py` stops a build that brings a class Android has too, or that uses something Android does not have.
- `tools/android_release_walk.py` uses the shrunk app as a new user would: on two emulators for every pull request, every night on eight Android versions, and with the signed file before a release is drafted.
- The device tests run on a shrunk app too ([docs/BUILDING.md](docs/BUILDING.md#device-tests)). Before, they used an unshrunk one, so no test had ever saved anything in the app that people get.

## [1.40.0] - 2026-12-29

Vaults and sync files keep their format until you save a login that has only a website code. From then on that vault opens only in 1.40.0 or later: 1.36.0 to 1.39.0 say **Update this app** and leave the file unchanged, so update your other devices first.

### Highlights

- Website codes like Authy and Google Authenticator: scan a site's QR code, and find every two-factor code under **Vault → Codes** with the seconds it has left. Everything stays offline.
- Local Password is listed where your phone or computer offers a code app, such as **Set Up Codes In** on iPhone and Mac.
- Bring in all your codes from Google Authenticator at once.

### New

- **Vault → Codes** on every app lists each login that has a code. Choose one to copy its code. On the computer the button is beside the search box.
- **Scan a QR code** on Android and iPhone (in **Codes** and under **More**) uses the camera, a picture, or the setup key you type. On the computer, **Add a code** reads a picture or a pasted screenshot, or takes the key.
- **Add code** shows the current code and suggests the login it belongs to; you can choose another login or a new one, and it says so when a login already has a code. **Save and copy code** saves it and copies the code the site asks for next.
- Websites' `otpauth://` set-up links open in Local Password on iPhone, Android, Mac, Windows and Linux. Nothing is saved until you unlock the vault and choose where it goes.
- Android: the phone's camera offers Local Password for a site's QR code. When a camera or QR scanner shows a code only as text, choose **Share → Local Password**.
- Google Authenticator: scan the QR codes from its **Transfer accounts → Export accounts**, look over the list, and add them together. A code you already saved is left alone, and none is replaced. Authy has no export, so set those up again site by site.
- After Android autofill or the browser extension fills a password, the login's code is copied for the next page and cleared like a copied password. In the browser this needs the desktop app open. The iPhone already offers codes above the keyboard.
- A login can hold only a website code, with no password.
- Linux: **Settings → Unlock with your fingerprint**, off until you turn it on, for computers with a fingerprint reader. Type the passphrase once after the app starts, and your fingerprint opens the vault whenever it locks. Linux cannot guard a saved passphrase with a fingerprint, so nothing is saved: it stays in the computer's memory until you quit.
- The iPhone app is in the App Store, for iOS 17 or later.

### Security

- The camera is asked for only when you scan, and is used only to look for a QR code. No picture is saved or sent. The Android app's list of permissions now has **Camera**.
- A QR code or link that is not for two-factor sign-in is refused and never opened.
- iPhone: the app switcher's picture now covers open sheets too, such as adding or editing a login, recovery words, a new recovery key or an export. Before, only the screen behind the sheet was covered.
- Changing the passphrase also deletes the copies of your other devices that **Sync over Wi-Fi** keeps on this one. The old passphrase still opened them. Copies that 1.39.0 left behind go the next time you unlock.
- **Manage devices** also lists files in the sync folder that only another passphrase opens, such as your old one, and can remove them.
- The strength check knows about 40,000 common passwords, names, places, and English and Spanish words. Before, a passphrase such as `Christopher1985` or `California2023` counted as **Strong**. If yours is a name, a place or a single word with a year, choose a new one with **Change passphrase**: a passphrase you already have is not checked again. **Needs attention** also marks saved passwords like these.
- A website can no longer find out that this vault has a passkey for it unless you agree: the computer app asks first. A website that lists the passkeys of another site learns nothing, on the phones too.
- Linux: the app goes on locking together with the screen. Before, one slow answer from the desktop (0.3 seconds) turned that off until the next start, and only the inactivity lock was left.
- Linux: a password copied at the very moment the app locks or quits no longer stays on the clipboard.
- **Settings → Browser fill** allows only the extension from the Chrome Web Store or Firefox Add-ons. Before, it also allowed the one developers build themselves. To drop that one on a computer already set up, choose **Set up browser fill** again.
- Android: autofill remembers who signed the app you filled a login into. An app with the same name that someone else signed is not offered that login first, and the screen warns you that it may be a copy. To check this, the app can now look up the apps on your phone that have an icon; it looks up only the one that asks.
- Android: autofill fills and saves only the fields of one website. Before, a username field that a page took from another website could be filled too.
- Android: the screens that give a login to another app ignore taps while another app, such as a screen filter, draws over them, and say so.
- International website addresses are compared as browsers do. A login saved for `straße.example` is offered there, and no longer on `strasse.example`, which is another site. The iPhone already did this.

### Fixes

- iPhone: changing the passphrase can no longer lose your logins when the app locks at that moment. With **Lock after leaving the app** set to **Immediately**, leaving the app within about a second of tapping **Change passphrase** replaced the vault with an empty one and deleted its backups. Now nothing changes, and the lock screen says so.
- Sync, over Wi-Fi and through a folder: a star, a note, a new name or a passkey sign-in on one device no longer brings back a password that another device had just replaced. Each part of a login now keeps its newest value. **Update every device**: 1.39.0 and earlier still keep the whole login that changed last, so an old version on one device can still do this.
- Sync: when two devices save different accounts under one name before they sync, both are kept, the second as "name (2)". Before, one of them was lost.
- Sync: **Undo** brings a removed login back for good, also when the removal had already reached your other devices.
- Sync: a login you removed on one device is kept when another device gave it a new password, passkey or website code that the first had not received yet. The sync status says so, and you can remove it again.
- After a passphrase change, **Receive vault** on a computer or Android phone offers to use the new passphrase, so that **Sync over Wi-Fi** goes on. Before, the passwords were merged but the old passphrase stayed, and the two devices no longer found each other. On the iPhone, **Use the other device's passphrase** now makes a backup first, as on the other apps.
- Sync: a login you removed just before a passphrase change no longer comes back.
- Desktop: a passkey that a website saves for a login while its **Edit**, **Replace password** or **Remove** window is open is no longer lost.
- Desktop: a passkey approved after the browser stopped waiting (two minutes, or the page was closed) is no longer saved, because the website never gets it. The approval window now closes by itself, and the app says that nothing was saved. **Cancel** in the Mac's own passkey window counts too.
- Desktop: a request from the browser right after a filled login is no longer refused because the app was still finishing the first one.
- **Edit** saves only what you changed. A password, note or passkey that a sync brings in while the window is open stays, on the phones too. On the computer, a two-factor key that cannot be read no longer stops you from saving other changes.
- Importing or merging keeps two accounts that share a name and a password but have different usernames: the second is added as "name (imported)". Before, it was dropped, and counted as already saved. Importing the same file again adds no more copies.
- Android opens vaults with long names or notes that contain emoji. It counted an emoji as two characters, so notes that fit on the computer or iPhone could keep the whole vault from opening. A field that is over a limit no longer keeps a vault closed on any device.
- Android: when the app locks just as a passphrase change begins, no login is lost. Before, the change went on with the list from when the current passphrase was typed, so a login that autofill or a sync had saved since then could be lost.
- An import, a merge or **Use the other device's passphrase** stops with a message when the vault cannot be copied to **Backups** first, for example on a full disk. So does **Restore** on the iPhone. Before, some of them went on without a copy and did not say so.
- iPhone: AutoFill shows the website each login is saved for, and a warning above the logins of other sites, as Android does.
- iPhone: two logins whose names differ only in how an accent is stored are both kept when the vault opens. A password that differs only in that way counts as a new password, as on the other apps.
- iPhone: the password-health line above the logins no longer loses part of a letter when it takes two lines.
- Desktop: when the disk is full, sync no longer replaces this computer's copy with a cut-off one and says that it worked. The last copy stays, and sync says that it failed.
- **Send vault** on the computer and Android stays open when a device drops off the network in the middle of an exchange. On the computer, **Sync over Wi-Fi** keeps running too: before, one dropped connection could stop it until the next start.
- iPhone: a device that drops its connection at the wrong moment no longer closes the app during **Send vault** or **Sync over Wi-Fi**.
- Desktop: a damaged settings file no longer stops the app from starting. Only the settings that cannot be read go back to their defaults.
- Windows: **Settings → Apps → Installed apps** shows the version you have. It said 1.32.0 for every version since.
- Linux: the app menu shows the app's current logo. It showed an older drawing.
- Importing a CSV file keeps each password exactly as the file has it. Before, spaces at its start or end were dropped, so the saved password did not work.
- A CSV file that is not UTF-8 text is refused with a message on every app. Before, Android and the computer could change letters such as `é` or `€` in it without saying so. On the computer, one very long cell no longer stops the whole import.

### For developers

- Sync files say when each field of a login changed (`docs/VAULT_FORMAT.md`). Older versions ignore the new fields. `sync_vectors.json` and `sync_random_vectors.json` have the cases that the desktop, Android and iPhone merges all pass.
- `common_words.txt` has the words for the strength check, the same in every app. `tools/make_common_words.py` makes it, and `common_words.LICENSE.txt` names its sources.
- The Windows, Intel Mac and Android builds use only downloaded files whose SHA-256 is listed in the repository, and a workflow offers the new list when one is out of date (`docs/RELEASING.md`, **Keeping dependencies current**). The Mac icon is made with macOS's own tools instead of Pillow.
- Jobs that GitHub had no free Mac for are started again by themselves.
- Updated build tools and libraries: Gradle 9.9.4, AndroidX Fragment 1.9.2, PyGObject 3.58.2 in the Mac app, PyInstaller hooks 2026.11 and Playwright 1.66.1.
- `ios/App/LocalPasswordTests` runs the iPhone app's own code in the Simulator, next to the walkthrough (`docs/IOS.md`).
- `docs/WEBSITE_CODES.md` has the rules, and `code_vectors.json` the shared cases for `website_codes.py`, `WebsiteCodes.kt` and `WebsiteCodes.swift`. Android and the desktop read QR codes with ZXing, the iPhone with Apple's frameworks.

## [1.39.0] - 2026-12-23

Available on GitHub Releases for Windows, macOS, Linux (Debian package and AppImage) and Android. Vaults and sync files keep the 1.38.0 format, so 1.38.0 still opens everything 1.39.0 saves, and devices on 1.38.0 keep syncing through a sync folder. Sync over Wi-Fi and Join over Wi-Fi need 1.39.0 on every device that uses them.

### Highlights

- Passkeys and logins in Safari and other Mac apps (macOS 14 and later): the app offers to turn it on, macOS asks you once, and Safari offers your passkeys and logins by name.
- Unlock with **Touch ID** on a Mac and **Windows Hello** on Windows, offered right after a new vault is made. Your passphrase still works, and nothing leaves the computer.
- **Sync over Wi-Fi** and **Join my other devices**: devices that share a vault keep it in step on your home Wi-Fi, with no sync folder, no other app and no internet, and a new computer or Android phone gets your vault from one of them with a 6-digit code, or from your sync folder, after you type the passphrase or recovery key.
- Move logins and passkeys straight from another password manager, with no file: on Android, for example from Google Password Manager, and on a Mac with macOS 26, for example from Apple Passwords.
- A new layout that opens on the Vault. Desktop: a green side strip with Vault, Create, Checkup and Settings, with your logins on the left and the chosen one's details on the right. Android and iPhone: your logins start right under the search box, with Vault, Create, Checkup and Settings along the bottom on the iPhone.

### New

- Safari and other Mac apps (macOS 14 and later): the Mac app carries an AutoFill extension. With the app open, Safari's passkey and password sheet offers your passkeys and logins, and macOS's own sheet is the approval: the unlock, or Touch ID when the vault is already open, confirms it without a second window. Without Touch ID, or with several passkeys to choose from, the app still asks. The extension never reads the vault.
- So that Safari can list them by name, the Mac app gives macOS each login's website and username and each passkey's website, account name and IDs, never a password, two-step key or private key. **Settings → Browser fill → List my logins in Safari and other apps** is on by default; turning it off empties the list.
- Touch ID on a Mac (**Settings → Security → Unlock with Touch ID**): the passphrase is kept in this Mac's keychain, never synced, and released only after a Touch ID match by a finger enrolled when it was saved. Every unlock window (the app, browser fill, passkeys and Safari) tries Touch ID first and falls back to the passphrase.
- Windows Hello on Windows (**Settings → Security → Unlock with Windows Hello**): face, fingerprint or PIN. Windows keeps a key for Local Password that only Windows Hello can use, and the passphrase is saved encrypted with it.
- Biometric unlock is offered right after a new vault is made, on the Mac, Windows and Android, and once more after five unlocks with the passphrase. Turning it off asks for Touch ID, Windows Hello, the fingerprint or face, or the passphrase, so someone at an unlocked device cannot switch it off quietly.
- **Sync over Wi-Fi** (**Settings → Sync over Wi-Fi**, off until you turn it on on each device): devices that share a vault find each other on the local network, prove to each other with the vault's own key that they hold the same vault, and swap their encrypted changes with the same merge as the sync folder. Nothing goes through the internet, the passphrase is never sent, and a device without the vault cannot take part. A device uses either Wi-Fi sync or a sync folder, not both.
- **Join over Wi-Fi**: on a device that has the vault, **Settings → Sync over Wi-Fi → Add a device** shows a 6-digit code. On the new device, **Join my other devices → Over Wi-Fi** and the code fetch the encrypted vault, which is saved only once your passphrase or recovery key opens it. Both devices then sync over Wi-Fi.
- **Join my other devices** on the desktop's first screen and on Android's welcome screen can also use a sync folder: pick it, type the passphrase or recovery key your other devices use, and the device gets their vault, passphrase and recovery key and keeps syncing with them. It is checked on the device against the encrypted files in the folder, and nothing is sent anywhere. An empty or missing folder is reported before you type anything.
- Desktop: **Lock when the computer sleeps or the screen locks**, on by default, on Mac, Windows and Linux.
- The Security checkup says how many passkeys are saved and on how many logins.
- **Manage devices** (**Settings → Sync folder**, on every app) lists the other devices this vault syncs with, such as "iPhone · 3f9a", with when each last sent a change. **Remove** drops a phone you reset or reinstalled; your other devices drop it on their next sync, and your passwords stay.
- Android: **Settings → Move vault → Import from another app** lets you pick another password manager on the phone and brings its logins, two-step keys, notes and passkeys over, saying what it could not keep, such as cards and addresses. A backup is made first. The other way, when another app imports, pick **Local Password** in Android's list: it says which app is asking and sends only after you unlock. Google Password Manager sends to Local Password, but in December 2026 its own import did not list other apps; for it, use **Export CSV**.
- Mac (macOS 26 and later): export from another password manager, such as Apple Passwords, and pick **Local Password** to bring its logins, two-step keys, notes and passkeys over once you unlock; a backup is made first. **Settings → Vault file → Send to another app** sends yours the other way, after a confirmation and Touch ID or the Mac's password. macOS passes them from app to app on the Mac; nothing goes online.
- Android: each passkey shows the day it was last used, as on the desktop.
- Send vault and Add a device offers end after two minutes without a transfer, on every app: the code stops working and the window says so. A new offer gets a new code.
- Desktop: every open, save and folder window is now the system's own (Windows, macOS, or the desktop portal on Linux). Auto-lock waits for such a window instead of locking under it.
- Import help: where to find the CSV export in each password manager and browser was checked against each maker's help and corrected (LastPass, Chrome and 1Password were out of date; Chrome and Edge are now separate), and each name links to that maker's help page, opened in your browser only when you click it.
- Desktop: **Settings → Updates** puts the weekly switch first and shows the answer next to **Check for updates**.
- Desktop: the app opens on the Vault. A green side strip holds Vault, Create, **Checkup** (the Get set up card and Security checkup, until now only on the first screen) and Settings, with the lock status and **Lock** at the bottom. Click a login in the list to see its details and buttons beside it; choosing another login hides a password you showed. **Add recovery words** and **Check breaches** moved under **More**.
- Android: the app opens on the Vault. The search box comes first, then **Filters** (favourites, needs attention, archived, sort and category) and **More** (Add recovery words, Check breaches) on one row, with **Clear filters** to turn every filter off at once, and your logins right under them, each with its first letter in a circle. Password health is one line; tap it for the details. The tabs run Vault, Create, Checkup, Settings with a key, wand, shield and gear, as on the iPhone.
- iPhone: Vault, Create, Checkup and Settings are tabs along the bottom instead of a menu. The Vault works as on Android: **Filters** (favourites, needs attention, archived, sort and category) with **Clear filters**, **More** (Add recovery words, Check breaches), a one-line password health summary, a letter badge and a ☆ on each login. **Create** can now **Save to Vault**: a name that's already saved is refused, and **Saved as …** with **View** confirms the save. Long Settings explanations fold under **Learn more**.
- **Danger zone**, at the very bottom of Settings on every app: **Delete vault** erases the vault and its automatic backups from that device so you can start again. It says what is lost, offers an export first, and works only after you type DELETE. Exported files, copies in a sync folder and your other devices are not touched.
- Mac: AutoFill for Safari and other apps turns on from the app. After you make a vault, and in **Checkup** and **Settings → Browser fill**, the app asks and macOS shows its own question (macOS 15 and later; macOS 14 opens the right page in System Settings). On iOS 18 and later, **Checkup** and **Settings → AutoFill** ask the same way.
- Desktop look, tidied after a design review: the Vault page is headed **Vault** with one line for the login count and password health. A login's details are one aligned list (Username, Website, Category, Password, and the dates written as "Nov 1, 2026"), with its buttons on one row; **Replace** joins them when the login needs a new password and otherwise sits under **Manage**. **Checkup** shows the password health with **Review in Vault**, and Get set up uses ✓ marks. Buttons and drop-down lists share one shape, Settings sections have plain headings instead of boxes inside a box, and **Create** shows a fresh password as soon as you open it. **Lock vault now** left Settings; **Lock** at the bottom of the side strip does the same.
- Android look, tidied the same way: a new **Checkup** tab holds password health (each finding opens the Vault filtered to those logins), Get set up with ✓ marks, and Security checkup, so the Vault tab is only your logins. Page titles are smaller, settings and logins are no longer boxes inside a box, and the theme is one row of Light, Dark and System. A login's details are a labelled list with readable dates, **Copy** beside the username, and the rarer actions under **Manage entry**. Messages such as "Copied" pop up briefly at the bottom instead of staying under every page, and the count reads "6 logins".
- iPhone look: **Sort: Name** (plain A to Z) is the new default. The login count and password health share one line above the list. A login's username, password, website, category and dates (written as "Nov 20, 2026") are one group. Switches and the strength bar use the app's green. An empty vault offers **Add a login**, **Import a CSV file** and **Sync with my other devices**.
- iPhone: **Last used** is now recorded when you copy from a login, fill it with AutoFill or sign in with its passkey, so **Sort: Recently used** works as on the other apps. Settings gains **Appearance** (Light, Dark or System), **How to export from another password manager**, **User guide**, **Copy support info**, **Third-party licenses** and the opt-in **Diagnostics** (crash records and an activity log, never sent, never vault contents). **Create** gains **Also exclude**.

### Fixes

- Mac: on macOS 12 and 13, a sync folder in iCloud Drive could miss another device's file that iCloud had not downloaded yet. The app now asks iCloud Drive to download it, says so, and reads it on the next sync.
- Mac: on macOS 15 the app now asks macOS for its shared folder with Safari's extensions, instead of building the path itself, which macOS refused. If Safari still cannot reach the app, **Settings → Browser fill** says why.
- Mac and Windows: turning on Touch ID or Windows Hello in Settings no longer asks for the passphrase to turn it on and then again to turn it off without ever turning it on, and a failure now says why. After a new vault, Touch ID is asked for straight away.
- Desktop: pop-up windows follow the dark theme.
- Windows: restarting browser fill right after stopping it waits for the old connection to close instead of failing.
- Android: after **Save to Vault**, the next generated password starts with an empty name instead of the last login's name. A name that's already saved is refused with a message, instead of offering to replace that login's password; **Replace** in Vault still does that. A **Saved as …** message with **View** now confirms the save, which before was only shown at the bottom of the page.
- Desktop: saving a generated password under a name that's already in the vault is refused with a message, as on Android, instead of asking to replace that login's password. **Replace** on the login still does that, after asking first.
- Android: the Edit and recovery words forms fill the screen, so the screen no longer jumps up and down while you type notes or a two-step key.
- Desktop: choosing **Words** on the Create page no longer widens the window, which could push it past the edge of a small screen.
- Desktop, Android and iPhone: **Sort: Name** is now plain A to Z. It used to put logins needing attention and favourites first; **Needs attention** under the filters still finds those.

### Security

- Biometric unlock stays on the device: the Mac keychain item never syncs, and Windows Hello is used without attestation, so no Apple or Microsoft service is asked. Biometric unlock is off until you turn it on.
- Tests now fail if new desktop or iPhone code opens a network connection, as on Android: only the opt-in breach check, the opt-in update check and Wi-Fi transfer on the local network may.
- Sync over Wi-Fi talks only to private local addresses (10/8, 172.16/12, 192.168/16, link-local and unique-local IPv6) and refuses others. Device copies travel already encrypted, inside an encrypted connection. Join over Wi-Fi's code is never sent over the network: both devices prove they know it, as Wi-Fi transfer does since 1.36.0.
- Moving logins between apps on Android goes through Google Play services on the phone (the `androidx.credentials.providerevents` library and its Play services part); nothing is sent off the phone and no Android permission is added. Local Password answers only a request carrying the id it registered, names the app that is asking, and asks you to unlock every time.
- Join reads only the files in the folder you pick, opens them with the passphrase or recovery key on the device, and adopts that vault's keys. It never replaces a vault that is already there.

### For developers

- Mac release signing needs the `MACOS_AUTOFILL_PROFILE` and `MACOS_APP_PROFILE` provisioning profiles: the app carries the AutoFill entitlement too, or System Settings does not list the extension. The extension code is in `packaging/macos/autofill/` ([docs/PASSKEYS.md](docs/PASSKEYS.md#safari-and-other-mac-apps)).
- Building the Mac app needs Xcode 26 or later installed (it need not be the selected one) for `packaging/macos/transfer/`, the Swift part behind **Send to another app**. `tools/check_mac_transfer.py` runs it on macOS 26 in CI.
- The Microsoft Store package now needs Windows 11 and keeps only Local Password's own two folders and its own key per browser outside the package's private storage ([docs/STORE_VIRTUALIZATION.md](docs/STORE_VIRTUALIZATION.md)). The ZIP still runs on Windows 10.
- `macos_objc.py` is a small ctypes bridge to Objective-C, used for the app group folder, the AutoFill list, Touch ID and iCloud downloads. Windows Hello is reached through WinRT with ctypes. No new library is bundled.
- The iPhone app (`ios/`), in TestFlight testing and not in the App Store yet ([docs/IOS.md](docs/IOS.md)): the vault format, sync folder, Wi-Fi transfer, two-step codes, passkeys and an AutoFill extension, checked against the same shared vectors as the other apps, with Spanish throughout, Face ID, Join, and the same Security checkup, backups, import and export.
- [docs/WIFI_SYNC.md](docs/WIFI_SYNC.md) describes Sync and Join over Wi-Fi: discovery with Bonjour/NSD, the exchange, and the local-address check. [docs/CREDENTIAL_EXCHANGE.md](docs/CREDENTIAL_EXCHANGE.md) describes moving between apps (FIDO Credential Exchange Format), with shared vectors checked by every app; on the iPhone it uses Apple's own transfer (iOS 26).

## [1.38.0] - 2026-12-13

Available on GitHub Releases for Windows, macOS, Linux (Debian package and AppImage) and Android. A vault that holds a login whose only sign-in is a passkey is saved as version 3, which opens in 1.38.0 and later only; 1.37.0 refuses it with "update this app" and leaves it unchanged. Other vaults open in 1.36.0 and later as before. Update every device that shares a vault first.

### Highlights

- Passkeys, fully offline: save passkeys and sign in with them on Android 14 and later, and in Chrome, Edge, Brave and Firefox on Windows, macOS and Linux through the browser extension and the desktop app. The private keys stay in your encrypted vault, and every sign-in waits for your approval.
- Both apps list the passkeys saved with each login and delete them.
- **Set up browser fill** now says which browsers it set up, and the approval windows open in front of the browser.

### New

- Passkeys on Android 14 and later ([docs/PASSKEYS.md](docs/PASSKEYS.md)): Local Password can save passkeys and sign in with them in the browser, after the vault is unlocked. **Settings → Passkeys** opens Android's passkey settings to turn it on. Only browsers on Google's published list of trusted browsers are offered passkeys; other apps are not. It uses `androidx.credentials` 1.6.0 (Apache 2.0, listed in the third-party notices) and needs no Google Play services.
- Passkeys in Chrome, Edge, Brave and Firefox on the computer, through the browser extension: turn on **Use Local Password for passkeys** in the extension's popup, which then asks for access to all websites (only while it is on). Requests go to the desktop app, which must be open: each one shows the site and the account and waits for approval, a new passkey is saved in the vault before the site gets it, and a site that requires it gets the passphrase asked again. If the app is closed, the user cancels or no passkey matches, the browser handles the request as before. Safari is not included yet.
- Both apps list the passkeys saved with a login in its details, with the account, site and dates, and delete one after asking. A deletion reaches the other devices through folder sync. Deleting the only passkey of a login with no password removes the login, with Undo.
- Passkeys travel with the vault: folder sync merges them and their deletions, and an import or Wi-Fi transfer that meets the same login with the same password keeps them. Logins with only a passkey are left out of browser fill, autofill, the breach check and the weak, reused and old checks.
- Desktop: **Settings → Browser fill → Set up browser fill** opens a window that lists each browser it set up, any it could not, and the next step (restart the browser, then use the extension's button). Before, the result was only a line of small text.

### Fixes

- Desktop: the passphrase and approval windows for a browser request stay in front of the browser instead of opening behind it, and flash in the taskbar or dock. On Windows the browser helper also lets the app take focus from the browser where Windows allows it.
- Android: when autofill finds only a passkey for the site, it says so and points to the site's passkey sign-in, instead of "No saved login matches".
- Logins with only a passkey no longer offer password actions or show a weak-password warning, **Duplicate** no longer copies passkeys, and sync no longer adds an empty previous password.

### Security

- Passkeys use ES256 keys, attestation "none", a zero signature counter and Local Password's own AAGUID, checked against shared test vectors and an independent WebAuthn server library. The app makes the client data itself from the origin the browser reports, never from the page.
- Before anything is asked, both apps check that a page may use a passkey for the site it names, as browsers do, so `accounts.example.co.uk` may use `example.co.uk` but never `co.uk`, and one GitHub Pages site never another's. The check uses the Public Suffix List, shipped with the apps under the Mozilla Public License 2.0 and listed in the third-party notices; the apps never download it.
- The extension's access to all websites is optional, off by default, and removed when **Use Local Password for passkeys** is turned off. Its page script runs only in the top frame, and the extension takes the page's origin from the browser, allows one request at a time, and drops an answer for a different origin.
- Nothing goes online: a test fails if the passkey code imports networking modules.

### For developers

- The vault format gains a `passkeys` array on each login and vault version 3 (sync file version 2) for vaults with a passkey-only login ([docs/VAULT_FORMAT.md](docs/VAULT_FORMAT.md), [docs/PASSKEYS.md](docs/PASSKEYS.md)). Native messaging gains version 2 with `passkey-create` and `passkey-get`, up to 64 KiB.
- Pull requests build an installable Android test copy, **Local Password (test)**, that installs next to the real app with its own empty vault.

## [1.37.0] - 2026-12-10

Available on GitHub Releases for Windows, macOS, Linux (Debian package and AppImage) and Android. Vaults saved by 1.37.0 open in 1.36.0 and later, not in 1.35.0 or earlier, so update every device that shares a vault first.

### Highlights

- The Mac apps are signed and notarized by Apple, and they carry the browser extension for Safari 18.4 or later.
- Recovery words: keep a wallet seed phrase or another app's recovery words in the vault, hidden until you choose **Show**, and never filled into a browser or sent anywhere.
- Stronger key stretching for new vaults and changed passphrases: each guess at a stolen vault file costs four times as much.
- Desktop: pages scroll again with a mouse wheel or trackpad, a wrong passphrase lets you try again, and the recovery key can be saved as a PDF.
- The browser extension is in the Chrome Web Store and on Firefox Add-ons.

### New

- Mac: the apps are signed with the project's Apple Developer ID and notarized by Apple, so macOS opens them without the "Apple could not verify" warning. This covers the macOS 15 builds for Apple silicon and Intel and the experimental macOS 12 build.
- Safari: the Mac app carries the browser extension for Safari. Turn it on in **Safari → Settings → Extensions**; it fills a login you approve in the open desktop app, as in the other browsers. It needs the signed Mac app and Safari 18.4 or later (macOS 13 Ventura or later). Older Safari versions, including Safari 17.6 on macOS 12, show it only with the developer setting **Allow unsigned extensions**, which Safari switches off each time it quits.
- The browser extension is in the [Chrome Web Store](https://chromewebstore.google.com/detail/local-password/dmadlnapjlnlelfkemhlpomgnifffjkl) for Chrome, Brave and Edge, and on [Firefox Add-ons](https://addons.mozilla.org/firefox/addon/local-password/) for Firefox; the website, README and guides link to both.
- Recovery words: **Add recovery words** (desktop Vault page and Android Vault) saves a wallet seed phrase or another app's recovery words as their own kind of entry. Paste them in any layout; numbering such as "1." and extra spaces are removed. They stay hidden until **Show**, then appear as a numbered list, and **Copy words** copies them in order. They are never offered for browser fill or Android autofill, never sent to the breach check, and never counted as weak, reused or old. Older versions show them as an ordinary entry and keep the marker when they save.
- Desktop: **Save as PDF** next to **Print recovery sheet**, so the recovery key can be kept as a file without a PDF printer. The file is readable only by your user account, and the window says where it went and to keep it out of synced or shared folders.
- Desktop: a wrong passphrase or recovery key no longer closes the unlock window, or the approval window a browser opens. It says what was wrong and lets you try again; **Cancel** still closes it.
- Browser extension: when it cannot reach the app, it now says to open **Settings → Browser fill** in the desktop app and select **Set up browser fill**. The website and the store descriptions list that step first.
- Vaults are saved in the versioned layout that 1.36.0 introduced for reading. 1.36.0 opens everything 1.37.0 saves; 1.35.0 and earlier do not, and report the vault as damaged without changing it. Update every device that shares a vault (sync folder, Wi-Fi transfer or **Export vault**) to 1.36.0 or later first.

### Security

- Stronger key stretching: new vaults, and any vault whose passphrase is changed, derive their keys with scrypt N = 2^17 (128 MiB of memory) instead of 2^15 (32 MiB), so each guess at a stolen vault file costs four times as much. An existing vault keeps its cost until its passphrase is changed, because the recovery key is never stored and both keys share the cost; **Change passphrase** moves it to the new cost. Unlocking takes a little longer. On Android, a phone that cannot spare the memory while creating a vault creates it at the earlier cost.
- Wi-Fi transfer speaks only the key exchange that keeps the pairing code off the network. The older exchange, kept in 1.36.0 for devices on 1.32 and earlier, sent the code unencrypted and is gone on the desktop and Android: such a device is refused, without counting as a wrong code, and **Receive vault** says to update it.

### Fixes

- Desktop: pages scroll again with a mouse wheel or trackpad. Since 1.32.0 they moved only by dragging the scroll bar, because the watcher that keeps auto-lock from locking while you scroll was also stopping the scroll.
- Firefox: when the extension could not reach Local Password's browser fill helper, for example because **Settings → Browser fill** was not turned on for Firefox, the popup said "Cancelled. Nothing was filled." It now says it could not connect and to check the browser fill setup, as Chrome, Brave and Edge already did.
- Android: a phone that ran out of memory while unlocking said the passphrase was wrong. It now says the phone does not have enough free memory. The app also asks Android for a larger memory allowance.

### For developers

- Windows: a Microsoft Store package (MSIX) is built alongside the ZIP, ready for a Store submission; the Store listing comes later. The Store copy gets its updates from the Store, registers browser fill through an app alias so it survives updates, and keeps the vault in the same folder as the ZIP, so uninstalling it does not delete your passwords.
- Mac: the Intel (x86_64) macOS 15 download is built from conda-forge, like the Monterey one. Homebrew stopped publishing Intel packages, and building them from source failed on most runs, which would have blocked the release. Apple Silicon is unchanged. The Intel app now bundles Python 3.12 instead of 3.14.

## [1.36.0] - 2026-12-06

Available on GitHub Releases for Windows, macOS, Linux (Debian package and, new, an AppImage) and Android. This release brings together the work planned as 1.33.0, 1.34.0 and 1.35.0, which were not released on their own. Vaults keep the same file format, and 1.32.0 still opens a vault saved by 1.36.0.

### Highlights

- Local Password speaks Spanish: the desktop app, the Android app, the browser extension and the command-line generator follow the system language.
- Browser fill is a real feature: every desktop build ships its helper, and **Settings → Browser fill** sets it up for Chrome, Chromium, Brave, Edge and Firefox in one step.
- Wi-Fi transfer keeps the pairing code off the network: **Receive vault** shows every device offering a vault, and both devices run a password-authenticated key exchange before the vault travels, encrypted with the key it gives.
- Android catches up with the desktop: breach checks you start yourself, **Import vault** that merges, and automatic encrypted backups.
- Linux beyond Ubuntu: one AppImage runs on Debian, Fedora, Arch, openSUSE and most other 64-bit distributions, with nothing to install.

### New

- Spanish: the desktop app, the command-line generator and the Android app are now in Spanish when the system language is Spanish. Windows and macOS read the system's language setting, so the app no longer needs a terminal setting to pick it. On Android 13 and later, **Settings → Apps → Local Password → Language** picks it for this app alone. The browser extension's popup is translated too.
- Android: **Vault → Check breaches** asks Have I Been Pwned whether your passwords appear in known leaks, after a confirmation that says what is sent. Only the first five characters of each password's SHA-1 hash are sent, with padded answers; results are kept until the vault locks, found passwords show a warning, and a **breached** filter lists them. The desktop and Android share the same test cases. The privacy policy and the in-app privacy information say so.
- Desktop: **Settings → Browser fill → Set up browser fill** registers the browser fill helper with Chrome, Chromium, Brave, Edge and Firefox for your user, and **Remove** undoes it. The helper ships with the Windows ZIP, the macOS app, the Linux package and the AppImage, so there is nothing to build by hand. Browser fill allows the development build of the extension and the Chrome Web Store version.
- The browser extension carries the app's version number, and its development build always has the same Chromium ID, so the app knows which extension to allow.
- Linux: an AppImage, `LocalPassword-1.36.0-x86_64.AppImage`, runs on any 64-bit distribution with glibc 2.35 or newer (Debian 12+, Fedora 36+, Arch, openSUSE Tumbleweed, Mint 21+), with nothing to install. Browser fill works from it too. The Debian package stays for Ubuntu and Debian.
- Android: **Import vault** offers **Merge** (the default, as on the desktop) or **Replace this vault**, and the vault is backed up first. Android now keeps automatic encrypted backups like the desktop: a daily copy and one before each import, merge or CSV import, the last 10 of each, with **Settings → Restore backup**.
- **Import passwords** (CSV) and **Import vault** show what happened: how many entries were added, how many were already saved with the same password, which were renamed to avoid a clash, and which CSV rows were skipped and why (no password, a line break in the password, or a field that is too long). Before, skipped rows were dropped without a word. The list closes when the vault locks.
- **Get set up** and **Security checkup** cards (desktop Dashboard, top of the Android Vault): the recovery key, a copy off this device, and Autofill (Android) or the weekly update check (desktop); then when the vault last left this device, whether sync is on, and weak or reused passwords. Worked out on the device; nothing is sent. The desktop welcome offers the weekly update check, off unless ticked.
- Support: **Settings → Diagnostics → Keep an activity log** (off by default, desktop and Android) notes when each sync, import and Wi-Fi transfer happened and how many logins it added, changed, removed, renamed or skipped, never names or passwords; **Export diagnostics** includes it. **Settings → About** shows a version line with **Copy**, and **User guide** and **Report a problem** buttons. The user guide has a Troubleshooting section.
- **Settings → About → Tell a friend** copies the address of the project website, in the app's language, on the desktop and Android. Nothing is sent and the link carries no tracking. The extension's homepage link points to the website too.
- Editing has one place: **Edit** changes any field. The separate Rename, Category, Username, URL and Notes actions are gone from **Manage** on desktop and from each entry on Android, and Edit's category buttons include the categories you made yourself.
- Wording: the app says **vault** for the encrypted store and **logins** for what is in it, instead of mixing in "saved passwords". Desktop's **Lock on open** is now **Ask to unlock when the app opens**, which is what it does: the vault is encrypted on disk either way.
- Licences of bundled libraries ship with every download: `THIRD_PARTY_NOTICES.txt` in the Windows, Mac and AppImage builds (written from the build environment, so it matches what is bundled), **Settings → About → Third-party licenses** in those builds and on Android, and the MIT License inside the browser extension packages.
- Desktop: the window fits a 1366×768 screen at 150% scaling. The Vault page scrolls as a whole like the other pages instead of forcing the window taller, and the minimum size is 640×480.
- Accessibility: the browser unlock dialog's fields are labelled and translated for screen readers, the strength meter says its level in words, and the browser extension popup has a main landmark and a labelled site line. The browser unlock dialog follows dark mode, and High Contrast themes (Windows or GTK) show unchanged instead of being painted over with the app's colours.
- Vaults that a later release may write now open: scrypt cost up to N = 2^18 (was 2^16) and a versioned entries list. This release still writes the same files as 1.32.0, and a vault that needs a newer app says so instead of calling itself damaged. See [docs/VAULT_FORMAT.md](docs/VAULT_FORMAT.md).
- Documentation: the privacy policy covers the Android app and names a contact email (rj268.dev@proton.me), the security notes give the Google Play signing certificate and explain that Play and GitHub or Zapstore installs cannot update each other, and the README lists what is not supported yet (passkeys, iPhone, Safari).

### Security

- Send vault / Receive vault use CPace (X25519, SHA-512), a password-authenticated key exchange, on the desktop and Android. The pairing code never crosses the network, each connection allows one guess at it, and the vault is sent encrypted with AES-256-GCM under the agreed key. A device on 1.32 or earlier still works, using the older exchange; 1.37.0 removes it.
- **Receive vault** lists every device offering a vault on the network, by address, and you pick the one the sending device shows. Before, the receiver connected to the first device that answered, so a device faking an offer could collect the code. **Send vault** shows its address for the comparison and listens only on the local network address. A typed address is still used directly.
- Copied passwords clear when the vault locks and when the desktop window closes, not only when the timer runs out. Android gains the same clipboard setting as desktop (**Settings → Clipboard**: 15 seconds, 30 seconds by default, 1 minute, or never), and its timer keeps running after you switch to another app to paste. Both apps leave the clipboard alone if you copied something else since. Desktop on Linux with xclip no longer wipes text copied after the password.
- Exports (encrypted vault and CSV) are private from the moment the file is created, instead of briefly following the system's default permissions, and a symbolic link at the chosen path is refused. CSV export on desktop and Android offers **Safe to open in a spreadsheet**, which puts an apostrophe before cells starting with `=`, `+`, `-` or `@`, so Excel or LibreOffice show them as text instead of running them as formulas. It is off by default because the apostrophe stays in the file when another password manager imports it.
- Vaults from before recovery keys (LPV1) are read only on both apps until a recovery key is added; the desktop offers one at unlock, and Android adds one when you change the passphrase. Before, the desktop kept saving in the old format when the recovery key was declined.
- Android: a lock that lands while Settings is checking your passphrase (to turn on app lock, or to change the passphrase) now wins. Before, finishing that check a moment after the app went to the background could reopen the vault it had just locked.
- Small hardening: breach checks refuse an answer larger than 2 MiB, the browser bridge gives each connection 5 seconds to prove its key on its own thread so a stuck client cannot block later fills, settings files are replaced in one step, and saves flush the folder so a power cut right after cannot bring back the old vault.

### Fixes

- Entry names are one name whatever their letter case, the same on desktop and Android: `Gmail` and `gmail` can no longer both exist. A vault that already holds names differing only in case keeps every entry; one of each pair is renamed `name (2)`, chosen the same way on every device so folder sync settles on one list.
- Folder sync: a device whose clock runs ahead can no longer win every later edit. Times more than 10 minutes in the future are treated as 10 minutes from now. The sync status says when an entry changed here was also changed or removed on another device (the replaced password stays under **Previous**), and when a device's clock looks wrong.
- Desktop folder sync reads, decrypts and merges the other devices' files on a background thread, so the window no longer pauses every 45 seconds with a large vault or a slow sync folder, and files that have not changed are not decrypted again. A change made while a sync runs is kept, and the sync runs again.
- Copying a saved password no longer rewrites the vault each time. The **Last used** time is saved with the next change, when the vault locks or the app closes (Android: goes to the background), or within five minutes, so copies no longer wake every synced device.
- Desktop breach checks ask about four hash ranges at a time, and a failed request no longer discards the rest: the results found are kept and the status says how many passwords could not be checked.
- Linux (.deb): browser fill works. The package left out a file the app needs to answer a browser, so every fill request failed.
- The browser unlock dialog uses the app's colours; its background and text had drifted slightly.

### For developers

- [docs/PARITY.md](docs/PARITY.md) lists what each app does and where they differ, and [docs/VAULT_FORMAT.md](docs/VAULT_FORMAT.md#size-limits) gives the practical vault size: about 460 bytes per typical entry, Send vault up to 16 MB, sync files up to 32 MiB, and about 10,000 entries as the practical ceiling.
- `android/vault/src/test/resources/transfer_vectors.json` holds the key-exchange test vectors both apps check: the CPace draft's own X25519 vectors (draft 21) and this protocol's, including Elligator2 and low-order points.
- `extensions/register_host.py` uses the same code as the app and finds the bundled helper by itself; the Windows and macOS builds check that the helper starts and answers. The old Windows browser preview kit (`register-windows.ps1` and its ZIP) is gone.
- A test fails when the Android app gains a permission or a network host that the privacy texts do not describe.
- Android release builds are shrunk with R8 (unused code and resources removed, names kept for crash diagnostics), and the Tests workflow builds that release on every pull request. A nightly workflow runs the Android device tests on an emulator and checks that the shrunk release build installs and starts. The Play app bundle is signed with a separate upload key, checked against the certificate Play has on record.
- The Tests workflow loads the built extension in a real Chromium with Playwright and fills a local HTTPS page through a stand-in native host.
- The **Build Linux AppImage** workflow builds the AppImage on Ubuntu 22.04 with hash-pinned Python packages and a hash-pinned AppImage runtime, signs an attestation, and starts it on Debian 12, Fedora, Arch and openSUSE Tumbleweed. **Draft release** waits for it and attaches the AppImage. `tools/lock_macos_requirements.py` is now `tools/lock_build_requirements.py macos|appimage`.
- The project website in `site/` (English and Spanish) has link-preview and search metadata, a sitemap, and one direct download button per system; `tests/test_site.py` checks that the download links, the JSON-LD version and the README agree.
- CI adds a macOS desktop test job, ruff, mypy and ktlint checks, desktop and Android coverage reports, Gradle wrapper validation, Windows builds from pinned MSYS2 packages (checked weekly for updates), and build attestations for the Android APK and app bundle. Android builds with AGP 9.5.3, Kotlin 2.4.21, Gradle 9.9.3, Compose BOM 2026.11.01 and BouncyCastle 1.87, compiling against API 37.1 (still targeting 36). Release builds without a signing key stop instead of producing an unsigned file. New issue forms, a pull request template, CODEOWNERS, a dev container and `requirements-dev.txt`.

## [1.32.0] - 2026-12-02

Available on [GitHub Releases](https://github.com/Rj268/local-password/releases/tag/v1.32.0) for Windows, macOS, Linux, and Android. Security, data-safety, performance, accessibility, sync, and release-readiness work. Vaults keep the same file format, and 1.31.10 still opens a vault saved by 1.32.0.

- Desktop **Import vault** now asks for the imported vault's passphrase or recovery key and shows how many entries it holds before anything changes. A wrong secret leaves the current vault untouched.
- Desktop **Import vault** merges into the current vault by default. **Replace this vault** is an explicit choice. **Restore backup** still replaces, after confirmation.
- Desktop **Receive vault** on a computer with no vault saves the received vault only after it unlocks, so another device on the network cannot plant one.
- Desktop keeps encrypted automatic backups in `backups/` next to the vault: one per day of changes (last 10), and one before every import, merge, or CSV import (a separate last 10). **Settings → Restore backup** opens that folder. Backups stay sealed with the passphrase in use when they were made. Changing the passphrase removes this vault's backups and keeps backups of a vault that an import replaced.
- Desktop auto-lock now counts typing and clicks in dialogs as activity. When it fires with a dialog open, it closes the dialog and locks instead of waiting. A save that races a lock now reports the vault is locked instead of crashing.
- Windows: clipboard calls declare their 64-bit signatures, and copied passwords are excluded from clipboard history (Win+V) and cloud clipboard sync.
- Send vault stops after three wrong pairing codes on desktop and Android, and tells the sender nothing was sent. Earlier versions accepted unlimited guesses during the two-minute offer.
- New vault passphrases must pass a pattern-aware strength estimate (about 50 bits) on desktop and Android. Common passwords, keyboard runs, years, repeats, and l33t spellings of words count for what they really are. Both platforms show a live estimate while you type. Unlocking an existing vault is unaffected.
- Generated passphrases no longer repeat a word, and from four to six words they always pass that vault passphrase check. Before, about 1 in 2,000 four-word suggestions (a repeated word or a run of common words) fell just under 50 bits and was refused as a new vault passphrase. Recovery keys are generated as before.
- The passphrase strength estimate now charges back-to-back repeats once at any length, on desktop and Android. Before, it only spotted repeats inside a 24-character window, so a word typed 20 times (`chariot chariot …`) scored about 91 bits and was accepted as a vault passphrase; it now scores about 25 and is refused. Password health uses the same estimate, so long saved passwords made of one repeated piece can now show as weak. Random-word passphrases are unaffected in practice: of 20,000 random four-word draws, the same 7 fall under 50 bits before and after.
- Android locks saved passwords after you leave the app even when app lock is off (default 5 minutes, adjustable under **Settings → Lock delay**). App lock keeps its immediate default, and a delay you already chose is kept.
- Desktop Vault list stays responsive with large vaults. Health checks group reused passwords once per refresh instead of once per entry, search waits for a short pause in typing, the list shows 100 entries at a time with **Show more**, and details are built when you open them. Measured under Xvfb with 2,000 synthetic entries, a keystroke in search went from about 11 seconds to about 52 ms.
- Desktop opens once per vault. A second launch says **Local Password is already open** and exits. Saves, passphrase changes, and recovery-key upgrades now check the vault file has not been replaced since it was read (by another copy, a sync tool, or a restore); if it has, the change is not saved and the window shows the latest version, or locks if the file now needs a different passphrase. Import vault and Restore backup still replace the file on purpose, after a confirmation and a backup.
- Android applies every vault change through one writer: changes run one at a time on the latest saved list and encrypt off the main thread. Quick successive changes are all kept, and a change finishing after **Lock now** no longer unlocks the vault.
- Removed the unused desktop plaintext writer and other dead code. Plaintext files from very early versions still migrate into the encrypted vault.
- Development: tests run on every pull request for Linux desktop, the browser extension, Android unit tests and lint, and Windows (tests plus the PyInstaller build). Entry records, health checks, and breach lookups moved out of `password_app.py` into `vault_model.py`, `vault_health.py`, and `breach_check.py`.
- Android build fixes: the entry date separator no longer shows garbled characters, and line endings in `gradlew.bat` and the release keystore script are normalized.
- After showing a new recovery key, desktop and Android hide it and ask for two of its words, so the key cannot be skipped by ticking a box. **Back** (desktop) or **Show key again** (Android) shows it again. Desktop also offers **Print recovery sheet**, which prints the numbered words through the system print dialog without saving a copy.
- **Import passwords** now appears in the welcome dialog, on the empty dashboard and on the empty Vault page, with export steps for Chrome or Edge, Firefox, Bitwarden, 1Password, LastPass, and KeePassXC. Android can import a CSV before anything is saved: it asks for a new passphrase and creates the vault with the imported entries. Desktop now reads the chosen file before asking to unlock or create the vault, so cancelling or choosing an unusable file no longer creates an empty vault.
- Password health now catches passwords built from common passwords, words, keyboard runs, years and repeats. `P@ssw0rd2024!` used to rate Strong (85 bits) and now rates Very weak (about 25 bits), with a note that it follows a common pattern. Random passwords the generator calls strong are unaffected. On desktop, the first refresh after unlocking a 1,000-entry vault takes about 0.4 s longer; later refreshes are unchanged.
- Android Autofill and the browser extension treat `www.example.com` and `example.com` as the same site, and a saved address typed without `https://` now matches. Other subdomains still need their own entry.
- Accessibility: light-theme hint text now meets WCAG AA contrast (4.5:1). Desktop controls have screen-reader names and labels (including per-entry buttons such as **Copy password for Mail**), keyboard focus shows a 2-pixel outline, and text follows the system text size. On Android, masked passwords read as "Password hidden" and the Autofill account list reads as one selectable choice per login.
- Desktop and Android text is ready for translation. Desktop on-screen text goes through gettext with a template in `po/local-password.pot`; Android text, including messages from the vault engine, lives in `strings.xml`. Counts use proper plural forms instead of "entr(y/ies)". Only English ships so far. For testers, `LOCAL_PASSWORD_PSEUDO_LOCALE=1` on desktop and the `en-XA` and `ar-XB` pseudo-locales in Android debug builds show untranslated text and right-to-left layout.
- Passphrases with accented letters now unlock however the keyboard encodes them. `café` typed as one character per letter or as `e` plus a combining accent opens the same vault on desktop and Android. New vaults store the composed (NFC) form; existing vaults keep working without changes.
- Send vault moves vaults up to 16 MB, up from 1 MB, and a vault over the limit now says it is too large and suggests **Export vault** instead of reporting the transfer as damaged. Receivers on 1.31.10 or earlier still stop at 1 MB.
- Android Autofill offers to save new logins, including on sign-up forms with only a new-password field. Accepting Android's save prompt opens Local Password to unlock and name the login; one that already exists for the site and username offers **Update password** or **Save as new login**.
- Android Autofill trusts a website reported by a form only from a known browser whose signing certificate matches Google's list of privileged browsers. Other apps are offered the logins filled into them before, or every login with a warning that names the site they claim. Earlier versions believed the website any app reported.
- The browser extension asks the open desktop app instead of opening its own window. One unlock covers fills for 10 minutes or until the vault locks; each fill still needs approval and is never submitted. Without the app open, the extension unlocks separately each time, as before.
- **Sync folder** on desktop and Android (**Settings → Sync folder**). Choose a folder that Syncthing, Dropbox, or a similar app shares, on each device. Every device writes its own encrypted file there (`local-password-<device>.lpsync`) and merges the others' on unlock, after each change, and every 45 seconds. Edits, archives, and deletions all reach the other devices. When two devices change the same entry, the newer change wins and the other password is kept in its history. A device that uses another passphrase is listed but not read until you choose **Use the other device's passphrase** on it, which merges both and keeps the other device's passphrase and recovery key (and, on Android, turns biometric unlock off until you enable it again). Desktop and Android read each other's files.
- Linux: the menu entry and package describe a password manager (**GenericName** Password Manager, category Security) and name a real maintainer and homepage.
- Store-ready browser extension packages (`dist/extensions/store/`) with all icon sizes and an English and Spanish store name and summary, plus Google Play and browser store listing texts in English and Spanish, store screenshots, and a Play feature graphic. The Firefox package now needs Firefox 140 or later. Not submitted to any store; see `docs/STORE_LISTINGS.md`.
- Linux: the Debian package has manual pages for `local-password` and `random-password-generator`, a Debian changelog and a machine-readable copyright file, and builds byte-for-byte the same from the same commit. `lintian --pedantic` reports nothing. A static project website in English and Spanish is in `site/`, not deployed.
- Saved entries can hold a two-factor (TOTP) setup key or `otpauth://` link. Details show the current code with **Copy code** on desktop and Android. CSV import reads the TOTP columns from Bitwarden, 1Password, LastPass and KeePassXC, and CSV export writes a `totp` column. A key that cannot be read is kept and flagged so it can be fixed in **Edit**.
- Desktop **Settings → About** has **Support the project**, which opens [Supporting Local Password](docs/SUSTAINABILITY.md) in your browser. The app sends nothing. The project takes donations through GitHub Sponsors; sponsors get the same app as everyone else, and the Android app has no donation link.
- Desktop **Settings → Updates** has **Check for updates**, which asks GitHub for the newest release only when pressed, and **Check weekly**, off unless you turn it on. When a newer release exists, the header shows **Update available** and Settings offers **Open release page**. Nothing is downloaded or installed. GitHub sees the computer's IP address; [PRIVACY.md](PRIVACY.md) has the details.
- **Settings → Diagnostics** on desktop and Android has **Record crash diagnostics**, off by default. When on, an unexpected error records only the error type and the file, line, and function of each step in the code, never the error text, passwords, or vault contents. At most 20 records stay on the device. **Export diagnostics** saves a readable copy to attach to a bug report, and turning the switch off deletes the records. Nothing is sent.
- Downloads can be checked: from this release on, the Windows ZIP, Linux `.deb`, and macOS DMGs are built by GitHub Actions from the release tag, each with a SHA-256 checksum and a signed GitHub attestation (`gh attestation verify`). The Android APK's signing certificate fingerprint is published. See [Checking a download](SECURITY.md#checking-a-download). The desktop builds are still not code-signed.
- The vault file format is written down in [docs/VAULT_FORMAT.md](docs/VAULT_FORMAT.md), with test vectors that the desktop and Android tests both check, so another implementation or a reviewer can test against them.
- Development: workflow actions are pinned to commits, the macOS build installs hash-locked Python packages, and Dependabot proposes grouped updates weekly. Tests open a vault, preferences, and theme written by 1.31.10, and before each release `tools/upgrade_check.py rollback` checks that 1.31.10 still opens what the new version saves. [docs/RELEASING.md](docs/RELEASING.md) is now a full release and rollback runbook.

## [1.31.10] - 2026-11-12

Available on [GitHub Releases](https://github.com/Rj268/local-password/releases/tag/v1.31.10) for Windows, macOS, Linux, and Android. Android is also available on [Zapstore](https://zapstore.dev/apps/app.localpassword). The Intel macOS 12 DMG is experimental and still needs testing on an actual Monterey Mac.

- Prevent accidental replacement when saving under an existing name, including case-only differences and archived entries.
- Require explicit confirmation to replace a password while preserving account details and password history.
- Improve desktop editing with a larger dialog, scrolling, and password visibility controls.
- Apply duplicate protection and explicit replacement to Android and the shared Windows, macOS, and Linux code.

## [1.31.8] - 2026-10-17 (Windows desktop)

- Android-style Create, Vault, and Settings flow adapted for desktop, with light and dark emerald themes.
- Generator length slider and character switches, masked results, and a Save to Vault naming prompt.
- Compact vault list with favorites, expandable details, and local password-health summary.
- Atomic vault replacement preserves the previous file if saving fails. Payload-verification errors are distinguished from an incorrect unlock secret.
- Desktop validation: 121 tests ran without failures; 3 platform-related skips.

## [1.31.7] (Android)

- Automatic biometric unlock on return to the app, including from recent apps, with passphrase fallback.
- Android Autofill service with destination details, biometric unlock, and a login-selection panel.
- Updated Create, Vault, entry details, and Settings screens, generator options, and local password-health checks.
- Updated dependencies and build tools; Android API 37 is required to compile. Target SDK remains 36; minimum SDK remains 26.
- Closed-testing bundle uses version code 13109. Release checks passed 47 unit tests with 0 lint errors; 16 lint warnings remain.

## [1.31.6] (Android)

- Official diagonal-key Premium Emerald launcher icon for Google Play

## [1.31.0] - 2026-10-02

- Public-release prep: `PRIVACY.md`, `LICENSE` (MIT), `PUBLIC_RELEASE.md` checklist
- About summarizes the privacy policy; Debian package includes `vault_sync.py` and docs
- Windows build bundles privacy/security docs and imports `vault_sync` explicitly

## [1.30.5]

- Generate declutter: shorter hints, recovery warning only at passphrase prompts, clear stale “locked” status after unlock

## [1.30.4]

- Dashboard locked state: one unlock path (header), hide empty stats and the extra Open vault / unlock hint

## [1.30.3]

- Settings declutter: drop the page lede and long section essays; one short line per block, About stays detailed

## [1.30.2]

- EFF wordlist credit lives only in Settings → About; removed the always-on window footer

## [1.30.1]

- Saved page declutter: short lede, one filter strip (Needs attention + All/Favorites/Archived + sort), row actions are Show / Copy / Replace / **More**
- Page Lock button hidden while unlocked (header Lock remains)

## [1.30.0]

- Saved: **Check breaches** / per-row **Check breach** — optional Have I Been Pwned k-anonymity check (only a short hash prefix leaves this computer; vault never uploaded)
- Breached passwords count toward Needs attention for the session until you lock or replace them

## [1.29.2]

- Settings: optional **Lock on open** — when on, ask for the passphrase as soon as the app starts (off by default)

## [1.29.1]

- Settings, Dashboard, and Generate controls scroll on short windows so About and other sections stay reachable

## [1.29.0]

- Generate: **Also exclude** — leave out specific characters a site rejects
- CLI: `--exclude`
- Windows share text covers vault location, uninstall, and SmartScreen
- Short `USER_GUIDE.md` for first-run and backup

## [1.28.0]

Polish release.

### Desktop

- Skippable first-run welcome
- Light / Dark / System theme
- About section with version and privacy note
- Add password manually from Dashboard or Saved
- Default category presets (Personal, Work, Banking, Social Media, Shopping, Entertainment, Other)
- Set URL and Notes on a Saved row without Edit
- Confirm before reveal preference
- Lock vault now in Settings
- Favorites count on the Dashboard
- Clear search when a Saved filter finds nothing
- Strength line on each batch-generated password
- `SECURITY.md` documents encryption limits before public release

### Android

- URL and Notes without Edit
- Category presets in the category dialog
- Same vault helpers as desktop

### Packaging

- Debian and Windows installer version strings set to **1.28.0**
