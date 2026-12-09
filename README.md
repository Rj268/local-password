# Local Password

Generate passwords and passphrases, manage logins in an encrypted local vault, and fill logins using Android Autofill. Desktop apps share a Create, Vault, and Settings flow across Windows, macOS, and Linux.

Website: **https://localpassword.org/** (also [in Spanish](https://localpassword.org/es/)).

## Downloads

- **Desktop:** [Download v1.36.0](https://github.com/Rj268/local-password/releases/tag/v1.36.0). Choose your operating system and read that release's notes.
- **Android:** [Local Password on Zapstore](https://zapstore.dev/apps/app.localpassword).
- **Browser extension:** [Chrome Web Store](https://chromewebstore.google.com/detail/local-password/dmadlnapjlnlelfkemhlpomgnifffjkl) for Chrome, Brave and Edge, and [Firefox Add-ons](https://addons.mozilla.org/firefox/addon/local-password/) for Firefox. It needs the desktop app ([how it works](extensions/README.md)).

Published release: **1.36.0** (Android version code **13113**). GitHub downloads include Windows, macOS, Linux (Debian package and AppImage), and the Android APK, plus SHA-256 checksums. Android **1.31.10** is also available on Zapstore.

Google Play and the GitHub or Zapstore APK are signed with different keys, so one cannot update the other. To switch, use **Export vault** first, then import the vault into the new install ([details](SECURITY.md#checking-a-download)).

| Platform | Package and status |
| --- | --- |
| Windows | Extract the entire ZIP and run **Install Local Password**. Python and supporting libraries are bundled. |
| macOS | Separate macOS 15+ DMGs for Apple Silicon and Intel. Drag the app into Applications. Builds are not Developer ID signed or notarized. |
| Intel macOS 12+ | Experimental Monterey DMG; validation on a newer runner does not establish compatibility on a real Monterey Mac. |
| Linux | Debian package validated on Ubuntu 22.04 and 24.04. APT installs system dependencies. |
| Other Linux | From 1.36.0, an AppImage for any 64-bit distribution with glibc 2.35 or newer (Debian 12+, Fedora 36+, Arch, openSUSE Tumbleweed, Mint 21+). Nothing to install; Python and GTK are inside. |
| Android | Android 8.0+ (API 26), with biometric unlock, passphrase fallback, and Autofill. |

On Linux, run `sudo apt install ./local-password_VERSION_all.deb` from the download folder, replacing `VERSION` with the downloaded version. Launch **Local Password** from the application menu or run `local-password`.

On other distributions, make the AppImage executable and run it: `chmod +x LocalPassword-VERSION-x86_64.AppImage`, then `./LocalPassword-VERSION-x86_64.AppImage` ([details](packaging/appimage/README.md)).

## Features

- Character passwords and word passphrases with configurable length and exclusions.
- Search, categories, favorites, and archived logins.
- Passphrase or recovery-key unlock, encrypted backups, and vault transfers between devices.
- Local password-health estimates and optional breach checks.
- Light, dark, and system appearance, auto-lock, and clipboard-clearing preferences.

Version 1.36.0 adds Spanish throughout, browser fill set up from the app, a Wi-Fi transfer that keeps the pairing code off the network, Android breach checks, import merging and automatic backups, and a Linux AppImage for distributions beyond Ubuntu. [RELEASE_NOTES.md](RELEASE_NOTES.md) lists every change. Check your installed package's version before relying on these changes.

## Not supported yet

- **Passkeys (WebAuthn).** Local Password stores passwords and two-factor codes, not passkeys. Passkey support is on the roadmap but not scheduled.
- **iPhone and iPad.** There is no iOS app, and none is planned for now. Vault files and the sync folder work on Windows, macOS, Linux, and Android only.
- **Safari before 18.4.** From 1.37.0 the Mac app carries the browser extension for Safari 18.4 or later (macOS 13 Ventura or later). Older Safari versions accept extensions from outside the Mac App Store only with a developer setting that switches off each time Safari quits.
- **Very large vaults.** Every save rewrites the whole vault. About 10,000 logins is the practical ceiling; [Size limits](docs/VAULT_FORMAT.md#size-limits) gives the numbers.

## Browser integration

The [browser extension](extensions/README.md) fills a login you approve in the desktop app into the current HTTPS page, for Chrome, Chromium, Brave, Edge and Firefox. Every desktop build ships the helper the browser talks to; **Settings → Browser fill** sets it up. Chrome, Brave and Edge install it from the [Chrome Web Store](https://chromewebstore.google.com/detail/local-password/dmadlnapjlnlelfkemhlpomgnifffjkl). Firefox installs it from [Firefox Add-ons](https://addons.mozilla.org/firefox/addon/local-password/). From 1.37.0 the Mac app also carries the extension for Safari 18.4 or later; turn it on in **Safari → Settings → Extensions**.

## Planned for 1.37.0

- **Stronger key stretching** (done on the main branch). New vaults, and vaults whose passphrase is changed, use scrypt N = 2^17, and every save uses the versioned vault format. Every app since 1.36.0 already reads both ([vault format](docs/VAULT_FORMAT.md)); 1.35.0 and earlier cannot, so update every device that shares a vault first.
- **Wi-Fi transfer version 1 removed** (done on the main branch). 1.36.0 sends and receives with a key exchange that keeps the pairing code off the network, and still talks to 1.32 and earlier. 1.37.0 drops that fallback: an older device is refused with a message to update it.

## Privacy and recovery

Your logins stay in a local encrypted vault. Keep an encrypted backup and the recovery key shown during setup. Losing both the passphrase and recovery key prevents unlocking the vault. CSV exports contain plaintext passwords.

Optional breach checks contact Have I Been Pwned using a short hash prefix. Clipboard clearing is best-effort. The project has not published an independent security audit. Read the [privacy policy](PRIVACY.md) and [security notes](SECURITY.md). Privacy questions and private security reports can go to **rj268.dev@proton.me**.

## Documentation and development

- [User guide](USER_GUIDE.md)
- [Release notes](RELEASE_NOTES.md)
- [Build and test instructions](docs/BUILDING.md)
- [Command-line generator](docs/COMMAND_LINE.md)
- [Contributing](CONTRIBUTING.md)
- [Release checklist](docs/RELEASING.md)
- [macOS packaging](packaging/macos/README.md)

## Support the project

Local Password is free for everyone, with no ads, tracking, or paid features. Donations through [PayPal](https://paypal.me/rjsamuelii), Bitcoin or Lightning pay for code signing, store accounts, and an independent security review. Donors get the same app as everyone else. [Supporting Local Password](docs/SUSTAINABILITY.md) lists the costs and what has been paid so far.

## License and credits

Local Password uses the [MIT License](LICENSE). The unmodified EFF large wordlist was created by Joseph Bonneau and the Electronic Frontier Foundation and is used under [CC BY 3.0 US](eff_large_wordlist.LICENSE.txt). EFF does not endorse this project. Each download also lists the licences of the libraries it bundles: `THIRD_PARTY_NOTICES.txt` in the Windows folder and inside the Mac app, **Third-party notices.txt** on the Mac disk image, and **Settings → About Local Password → Third-party licenses** on Android.
