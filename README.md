# Local Password

Local Password is an offline password manager and password generator. Logins, passkeys and two-factor codes stay in an encrypted vault on your own devices, with no account and no server, and it fills them in your browser and in the apps on your phone. There are apps for Windows, macOS, Linux, Android and iPhone, all with the same Vault, Create, Checkup and Settings pages.

Website: **https://localpassword.org/** (also [in Spanish](https://localpassword.org/es/)).

## Downloads

- **Desktop:** [Download v1.39.0](https://github.com/Rj268/local-password/releases/tag/v1.39.0). Choose your operating system and read that release's notes.
- **Android:** [Local Password on Zapstore](https://zapstore.dev/apps/app.localpassword).
- **iPhone:** [Local Password: Offline Vault in the App Store](https://apps.apple.com/app/id6846853502), for iOS 17 or later. Not available in France.
- **Browser extension:** [Chrome Web Store](https://chromewebstore.google.com/detail/local-password/dmadlnapjlnlelfkemhlpomgnifffjkl) for Chrome, Brave and Edge, and [Firefox Add-ons](https://addons.mozilla.org/firefox/addon/local-password/) for Firefox. It needs the desktop app ([how it works](extensions/README.md)).

Published release: **1.39.0** (Android version code **13116**). GitHub downloads include Windows, macOS, Linux (Debian package and AppImage), and the Android APK, plus SHA-256 checksums. Android **1.39.0** is also on Zapstore, and iPhone **1.39.0** is in the App Store.

Google Play and the GitHub or Zapstore APK are signed with different keys, so one cannot update the other. To switch, use **Export vault** first, then import the vault into the new install ([details](SECURITY.md#checking-a-download)).

| Platform | Package and status |
| --- | --- |
| Windows | Extract the entire ZIP and run **Install Local Password**. Python and supporting libraries are bundled. |
| macOS | Separate macOS 15+ DMGs for Apple Silicon and Intel. Drag the app into Applications. From 1.37.0 they are signed with Developer ID and notarized by Apple. |
| Intel macOS 12+ | Experimental Monterey DMG, signed and notarized like the macOS 15 builds. Its automatic checks run on macOS 15; by hand it has been tried on one Mac with macOS 12. |
| Linux | Debian package validated on Ubuntu 22.04 and 24.04. APT installs system dependencies. |
| Other Linux | From 1.36.0, an AppImage for any 64-bit distribution with glibc 2.35 or newer (Debian 12+, Fedora 36+, Arch, openSUSE Tumbleweed, Mint 21+). Nothing to install; Python and GTK are inside. |
| Android | Android 8.0+ (API 26), with biometric unlock, passphrase fallback, and Autofill. |
| iPhone | iOS 17+, from the App Store, with Face ID or Touch ID, AutoFill for passwords, two-factor codes and passkeys. |

On Linux, run `sudo apt install ./local-password_VERSION_all.deb` from the download folder, replacing `VERSION` with the downloaded version. Launch **Local Password** from the application menu or run `local-password`.

On other distributions, make the AppImage executable and run it: `chmod +x LocalPassword-VERSION-x86_64.AppImage`, then `./LocalPassword-VERSION-x86_64.AppImage` ([details](packaging/appimage/README.md)).

## Features

- Character passwords and word passphrases with configurable length and exclusions.
- Search, categories, favorites, and archived logins.
- Two-factor codes, shown beside the login they belong to.
- Passphrase or recovery-key unlock, with optional Touch ID on a Mac, Windows Hello on Windows, fingerprint or face on Android, and Face ID or Touch ID on iPhone.
- Encrypted backups, sync over your home Wi-Fi or through a sync folder, joining a new device with a 6-digit code or your passphrase, and vault transfers between devices.
- Local password-health estimates and optional breach checks.
- Passkeys on Android 14 and later, on iPhone, in Chrome, Edge, Brave and Firefox with the desktop app, and in Safari and other Mac apps on macOS 14 and later. Every sign-in waits for your approval, and nothing goes online.
- Light, dark, and system appearance, auto-lock, and clipboard-clearing preferences.
- Measured with up to 10,000 logins, far more than most people keep: on the desktop such a vault saves in under a tenth of a second. [Size limits](docs/VAULT_FORMAT.md#size-limits) gives the measurements.

Version 1.39.0 adds **Sync over Wi-Fi**, which keeps your devices in step on your home network with no sync folder and no internet; **Join my other devices**, which gives a new device your vault with a 6-digit code over Wi-Fi or from your sync folder; **Manage devices**; moving logins and passkeys straight from another password manager on Android; passkeys and logins in Safari and other Mac apps; unlocking with Touch ID on a Mac and Windows Hello on Windows; and locking the vault when the computer sleeps or its screen locks. [RELEASE_NOTES.md](RELEASE_NOTES.md) lists every change. Check your installed package's version before relying on these changes.

## Not supported yet

- **Passkeys on Windows outside the browser, and on Android before 14.** Passkeys work on Android 14 and later, on iPhone, in Chrome, Edge, Brave and Firefox with the desktop app open, and from 1.39.0 in Safari and other apps on macOS 14 and later ([docs/PASSKEYS.md](docs/PASSKEYS.md)). Windows apps other than the browser, and Android before 14, are not supported yet.
- **Safari before 18.4.** The Mac app carries the browser extension for Safari 18.4 or later (macOS 13 Ventura or later). Older Safari versions accept extensions from outside the Mac App Store only with a developer setting that switches off each time Safari quits.

## Browser integration

The [browser extension](extensions/README.md) fills a login you approve in the desktop app into the current HTTPS page, for Chrome, Chromium, Brave, Edge and Firefox. Every desktop build ships the helper the browser talks to; **Settings → Browser fill** sets it up. Chrome, Brave and Edge install it from the [Chrome Web Store](https://chromewebstore.google.com/detail/local-password/dmadlnapjlnlelfkemhlpomgnifffjkl). Firefox installs it from [Firefox Add-ons](https://addons.mozilla.org/firefox/addon/local-password/). The Mac app also carries the extension for Safari 18.4 or later; turn it on in **Safari → Settings → Extensions**.

## Privacy and recovery

Your logins stay in a local encrypted vault. Keep an encrypted backup and the recovery key shown during setup. Losing both the passphrase and recovery key prevents unlocking the vault. CSV exports contain plaintext passwords.

Optional breach checks contact Have I Been Pwned using a short hash prefix. Clipboard clearing is best-effort. The project has not published an independent security audit. Read the [privacy policy](PRIVACY.md) and [security notes](SECURITY.md). Privacy questions and private security reports can go to **rj268.dev@proton.me**.

## Documentation and development

Using the apps:

- [User guide](USER_GUIDE.md) and [release notes](RELEASE_NOTES.md)
- [Browser extension](extensions/README.md)
- [Command-line generator](docs/COMMAND_LINE.md)

How they work:

- [What each app does](docs/PARITY.md)
- [Vault file format](docs/VAULT_FORMAT.md) and [Sync over Wi-Fi](docs/WIFI_SYNC.md)
- [Passkeys](docs/PASSKEYS.md), [website codes](docs/WEBSITE_CODES.md) and [moving logins between password managers](docs/CREDENTIAL_EXCHANGE.md)

Working on them:

- [Contributing](CONTRIBUTING.md) and [build and test instructions](docs/BUILDING.md)
- [The iPhone app](docs/IOS.md)
- Packages for [macOS](packaging/macos/README.md), [Linux as an AppImage](packaging/appimage/README.md) and [the Microsoft Store](packaging/windows/msix/README.md)
- [Release checklist](docs/RELEASING.md), [code signing policy](docs/CODE_SIGNING.md) and [store listings](docs/STORE_LISTINGS.md)
- [Website](site/README.md)

## Support the project

Local Password is free for everyone, with no ads, tracking, or paid features. Donations through [PayPal](https://paypal.me/rjsamuelii), Bitcoin or Lightning pay for code signing, store accounts, and an independent security review. Donors get the same app as everyone else. [Supporting Local Password](docs/SUSTAINABILITY.md) lists the costs and what has been paid so far.

## License and credits

Local Password uses the [MIT License](LICENSE). The unmodified EFF large wordlist was created by Joseph Bonneau and the Electronic Frontier Foundation and is used under [CC BY 3.0 US](eff_large_wordlist.LICENSE.txt). EFF does not endorse this project. The words that the strength check knows come from zxcvbn and zxcvbn-ts, under the MIT License and ODC-BY ([sources](common_words.LICENSE.txt)). Each download also lists the licences of the libraries it bundles: `THIRD_PARTY_NOTICES.txt` in the Windows folder and inside the Mac app, **Third-party notices.txt** on the Mac disk image, and **Third-party licenses** under **Settings → About** in the Windows, Mac, Android and iPhone apps.
