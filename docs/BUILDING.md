# Building and testing

Run commands from the repository root unless stated otherwise.

## Continuous integration

`.github/workflows/tests.yml` runs on every pull request and on pushes to `main`:

- **desktop-linux** (Ubuntu 22.04 and 24.04): shell syntax checks, the desktop unit and GUI tests under Xvfb with an isolated data folder, and the browser extension tests (`node --test extensions/test-background.cjs extensions/test-passkeys.cjs`). On 24.04 it also loads the built extension in a real Chromium with Playwright (`extensions/e2e/fill.test.cjs` and `passkeys.test.cjs`, pinned by its `package-lock.json`): the toolbar popup fills a local HTTPS login page, and a page creates a passkey and signs in with it, through stand-in native hosts (the passkey one answers with `passkey_requests.py`), so no vault is involved. Run them yourself with `python3 extensions/build.py`, `npm ci --prefix extensions/e2e` and `node --test extensions/e2e/fill.test.cjs extensions/e2e/passkeys.test.cjs`. On 24.04 it also runs `ruff check` and `mypy` with the settings in `pyproject.toml`, runs the tests under `coverage`, fails below 70% line and branch coverage (72% when this was set), and keeps the HTML report as the `desktop-coverage` artifact.
- **android**: checks the Gradle wrapper JAR against Gradle's published checksums, then `./gradlew --continue :vault:test :app:testDebugUnitTest :app:lintDebug` with JDK 21 and Android API 37.1, then a Kover line coverage report for `vault` (which must stay at 90% or more; 92.7% when this was set) and the app's unit tests (reported only), kept as the `android-coverage` artifact, and `./gradlew ktlintCheck` for Kotlin style (Android Studio style, 140 columns, set in `.editorconfig`). It also builds the release app, and `tools/check_android_app.py` checks that this app fits Android ([Release app](#release-app)). When ktlint fails, the `ktlint-fixes` artifact has a patch with every fix ktlint can make. The wrapper also checks the Gradle download against `distributionSha256Sum`, and Gradle checks every plugin and library against `android/gradle/verification-metadata.xml` ([Android](#android)).
- **android-walk** (emulators with Android 8 and 16): `tools/android_release_walk.py` uses that release app as a new user would.
- **desktop-macos** (macOS 15, Apple Silicon): the desktop tests with Homebrew GTK and the hash-locked Python packages the Mac build uses.
- **ios-vault** (macOS 26, the newest released Xcode): the tests of the Swift package `ios/LocalPasswordKit`, then the iPhone app with its AutoFill extension: its own tests and a walk through the screens in a Simulator ([IOS.md](IOS.md#how-it-is-tested)).
- **desktop-windows** (MSYS2 UCRT64, with the packages pinned in `packaging/windows/msys2-packages.lock`): the same desktop tests against the Windows clipboard and file locks, then `packaging/windows/build.sh`, checking the zip exists and the desktop modules were bundled. It then installs the ZIP and the Microsoft Store package, and in both the installed app runs its self-test (`packaging/windows/main.py`): it saves a vault in a temporary folder and opens it again, with the passphrase and with the recovery key. The Mac, AppImage and Debian builds run the same test (`packaging/macos/launcher.py`). The artifact includes `toolchain-versions.txt`, the MSYS2 packages that build bundled; the macOS DMG builds keep the same file for Homebrew and pip.

GitHub gives up on a job when no Mac is free for 15 minutes. `retry-waiting-jobs.yml` starts those jobs again for up to two hours, so a red run means that something failed, or that no Mac was free in all that time.

A ruleset on `main` requires a pull request and makes six checks required: both desktop-linux runs, android, desktop-macos, ios-vault, and desktop-windows. `android-device.yml` runs the [device tests](#device-tests) every night on emulators with Android 8, 11 and 15, and the walk on eight Android versions; the two tests that need a fingerprint confirmation are run by hand.

### Lint, type check, and coverage on your computer

```bash
pip install -r requirements-dev.txt   # or use the dev container
ruff check .
mypy
coverage run -m unittest discover -s tests -t . && coverage report
```

`mypy` checks the desktop modules that have no GTK import, listed in `pyproject.toml`; add a new GTK-free module there. Raise `--fail-under` in `.github/workflows/tests.yml` when coverage has grown.

## Desktop code layout

The window and its pages:

- `password_app.py` starts the app and holds the window's shared core: the unlocked key, locking, the clipboard, the passphrase and recovery-key dialogs, and browser fill. `PasswordWindow` is composed from one class per page:
  - `page_vault.py` (Vault: the list, row actions, editors, breach check), `page_codes.py` (Vault → Codes, and adding a code), `page_generator.py` (Create), `page_dashboard.py` (Checkup), `page_settings.py` (Settings, backups, import and export), and `page_sync.py` (sync folder, Sync and Join over Wi-Fi, Send vault / Receive vault).
  - The pages use the window's widgets through `self` and never import `password_app`; shared GTK helpers are in `ui_common.py`, and the colour palette and stylesheets in `theme.py`. `tests/test_theme.py` checks the brand colours against Android, the browser extension and the website.

The rest draws nothing and has no GTK import. Each file says at the top what it does.

- **Generator:** `random_password_generator.py` (the generator and the command line), `generation.py` (options and results for the window).
- **Vault:** `vault_store.py` (the file: format, keys, write lock, backups, merges, CSV import and export), `vault_model.py` (saved entries and the checks on each field), `vault_entries.py` (changes to entries, and how the list is sorted and filtered), `sign_in.py` (which logins may have no password), `recovery_words.py`.
- **Checks:** `vault_health.py` (weak, reused, stale and breached; `HealthIndex` groups reused passwords once per list so checking every entry stays linear), `vault_checkup.py` (the **Get set up** and **Security checkup** lines), `breach_check.py` (the only module that calls Have I Been Pwned).
- **Website codes** ([WEBSITE_CODES.md](WEBSITE_CODES.md)): `totp.py`, `website_codes.py`, `setup_links.py`, `qr_reader.py`.
- **Passkeys** ([PASSKEYS.md](PASSKEYS.md)): `passkeys.py`, `passkey_sites.py`, `passkey_signing.py`, `passkey_requests.py`.
- **Sync:** `folder_sync.py` (the sync folder: per-device files, the merge of each login's fields with deletion records, and settings), `vault_sync.py` (Send vault / Receive vault), and `wifi_sync.py`, `wifi_sync_protocol.py`, `wifi_discovery.py` and `wifi_join.py` ([WIFI_SYNC.md](WIFI_SYNC.md)). The merge is the same in `LoginMerge.kt` and `LoginMerge.swift`; all three are checked against `sync_vectors.json` and `sync_random_vectors.json` in `android/vault/src/test/resources` (regenerate with `python3 tools/make_sync_vectors.py`).
- **Browser fill:** `browser_native.py` and `browser_bridge.py` (the helper a browser starts for the extension, and the local socket it uses to ask the open app), `browser_setup.py` (registers that helper with each browser for this user, from **Settings → Browser fill** or `extensions/register_host.py`).
- **Moving logins between password managers** ([CREDENTIAL_EXCHANGE.md](CREDENTIAL_EXCHANGE.md)): `credential_exchange.py`, and `app_transfer.py` on a Mac.
- **The system:** `desktop_biometrics.py` (Touch ID, Windows Hello, fingerprint), `system_lock.py` (sleep and screen lock), `system_logins.py` and `macos_objc.py` (Mac only), `store_package.py` (the Microsoft Store copy).
- **The rest:** `preferences.py` (settings, never passwords), `update_check.py` (the only module that contacts GitHub; it never downloads anything), `crash_log.py` and `activity_log.py` (opt-in, never sent), `i18n.py` (see [Translations](#translations)).

`password_app` re-exports the names that moved, so `password_app.SavedPassword` and similar still work. New files must be added to `packaging/build-deb.sh` and `packaging/linux/verify-package.py`, and to the hidden imports in `packaging/windows/build.sh`, `packaging/macos/LocalPassword.spec`, `packaging/appimage/LocalPassword.spec`, `extensions/build_native_host.py` and the Windows check in `.github/workflows/tests.yml`. `tests/test_desktop_modules.py` fails if any of those lists misses a module the app imports.

## Translations

On-screen text in the desktop modules goes through `_()` or, when it depends on a count, `ngettext()` from `i18n.py`. The English text is the message id. Pass whole sentences with named fields, such as `_("Saved {name}.").format(name=name)`, so translators can reorder them; do not build sentences by joining pieces.

- `python3 tools/extract_messages.py` rewrites `po/local-password.pot` from the source. The tests fail when the template is out of date, when a `.format()` call does not fill exactly the fields of its message, or when a literal reaches a label, button, title, placeholder, tooltip or accessible name without `_()`.
- `LOCAL_PASSWORD_PSEUDO_LOCALE=1 python3 password_app.py` shows every translated string accented, bracketed and about 30% longer, so untranslated text and clipped layouts stand out.
- Translations live in `po/<language>.po` (Spanish is `po/es.po`; its header lists the glossary). `python3 tools/compile_messages.py` turns each into `locale/<language>/LC_MESSAGES/local-password.mo` next to `i18n.py`, with no gettext tools needed; the `.mo` files are committed, and every package (Debian, Windows, macOS, browser host) copies the `locale` folder. `tests/test_spanish.py` fails when a message is untranslated or stale, a placeholder or markup tag differs, or a `.mo` file is out of date.
- The language comes from `LANGUAGE`, `LC_ALL`, `LC_MESSAGES` or `LANG`. Apps opened from the Windows Start menu or the macOS Finder usually have none of those, so `i18n.py` asks the system's own language setting. To try Spanish from a terminal: `LANGUAGE=es python3 password_app.py`. The command-line generator (`random_password_generator.py`) uses the same catalog.

On Android, on-screen text lives in `android/app/src/main/res/values/strings.xml` and is read with `stringResource()` in composables, `LocalResources.current.getString()` inside their callbacks, and `getString()` elsewhere; counts use `<plurals>`. The `vault` module has no Android resources, so its messages go through `VaultText.text()` with the English text as the id; `VaultStrings.kt` in the app maps each one to a `vault_*` resource. `StringResourcesTest` fails when app code shows a literal, when a vault message has no resource with the same English, or when a call passes the wrong number of format arguments. Spanish is `values-es/strings.xml`, and `StringResourcesTest` also fails when it misses a string or plural, or a placeholder differs (Spanish plurals have `one`, `many` and `other`). `generateLocaleConfig` lists the languages to Android 13 and later, so Android's own **Settings → Apps → Local Password → Language** can pick one. Debug builds enable the `en-XA` and `ar-XB` pseudo-locales: pick them under the app's language in Android Settings, or run `adb shell cmd locale set-app-locales <package> --locales en-XA`.

On iPhone, on-screen text lives in String Catalogs: `ios/App/Shared/Localizable.xcstrings`, and `InfoPlist.xcstrings` for the texts iOS shows. [IOS.md](IOS.md#translations) says how they are checked.

## Linux

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-cryptography xclip
python3 password_app.py
python3 -m unittest discover -s tests -t .
sh packaging/build-deb.sh
```

GUI tests require a display or Xvfb. The package workflow validates Ubuntu 22.04 and 24.04. Native Wayland clipboard behavior needs separate testing.

The package uses the last commit's time for file dates (or `SOURCE_DATE_EPOCH` if set), so the same commit builds the same `.deb`. Before a release, `python3 packaging/linux/verify-package.py` checks its file list and `lintian -I --pedantic dist/local-password_VERSION_all.deb` should print nothing. The only override, in `usr/share/lintian/overrides/local-password`, covers the wordlist and its license, which the app reads at run time from `usr/share/local-password/`.

The AppImage for other distributions is built with `bash packaging/appimage/build.sh` on Ubuntu 22.04, in a virtual environment that uses the system's PyGObject; [packaging/appimage/README.md](../packaging/appimage/README.md) has the steps. It needs `squashfs-tools` and `xvfb`, and starts the finished AppImage to check it.

## Windows

Build on Windows with MSYS2 UCRT64. The packaged app bundles Python and GTK, so users do not need to install Python.

1. Install [MSYS2](https://www.msys2.org/) and open the **UCRT64** shell.
2. Install the libraries and the packager:

   ```bash
   pacman -S --needed \
     mingw-w64-ucrt-x86_64-gtk3 \
     mingw-w64-ucrt-x86_64-python \
     mingw-w64-ucrt-x86_64-python-gobject \
     mingw-w64-ucrt-x86_64-python-cryptography \
     mingw-w64-ucrt-x86_64-pyinstaller \
     mingw-w64-ucrt-x86_64-librsvg
   ```

   To bundle exactly what the published ZIP bundles, run `bash packaging/windows/msys2-packages.sh install` instead: it installs the package files pinned in `packaging/windows/msys2-packages.lock`, checking each SHA-256. CI does this. The **MSYS2 package lock** workflow checks every Monday for newer packages and, when there are some, fails with the new lock as its `msys2-packages-lock` artifact; commit that file to update the Windows build.

3. From the project folder, run `bash packaging/windows/build.sh`. It writes the app folder `dist/windows/LocalPassword` and the download, `dist/windows/LocalPassword-windows.zip`. The icon is already in the repository; `python packaging/windows/make_icon.py`, which needs Pillow, makes it again from the official artwork.
4. Install it into the Start menu and onto the desktop:

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File dist/windows/install.ps1 -Source dist/windows/LocalPassword
   ```

The ZIP is what other people download: they unzip it and double-click **Install Local Password**. Windows warns that the program is unrecognized until it is signed ([CODE_SIGNING.md](CODE_SIGNING.md)); **More info**, then **Run anyway**, opens it. Remove the app under Settings, Apps.

The vault is `%LOCALAPPDATA%\local-password\saved.vault`. The files `appearance` and `preferences` beside it hold settings, never passwords.

The Microsoft Store package is built from the same folder: [packaging/windows/msix/README.md](../packaging/windows/msix/README.md).

## macOS

See the [Mac build guide](../packaging/macos/README.md).

## iPhone

See [IOS.md](IOS.md). It needs a Mac with Xcode 26 or later. `swift test --package-path ios/LocalPasswordKit` runs the shared rules' tests, and `ios/App/LocalPassword.xcodeproj` opens the app.

## Android

Android version **1.40.2** uses version code **13119**, minimum SDK 26, compile SDK 37.1, and target SDK 36. Install the Android SDK platform 37.1 (`platforms;android-37.1`) and use JDK 17 or newer; CI uses JDK 21.

Build it from `android/` with the Android SDK installed:

```bash
cd android
export ANDROID_HOME=/path/to/android-sdk
./gradlew :vault:test :app:assembleDebug
```

Unit tests and lint, as CI runs them: `./gradlew --continue :vault:test :app:testDebugUnitTest :app:lintDebug ktlintCheck`; `./gradlew ktlintFormat` fixes most style findings.

Gradle refuses a plugin or library that differs from its SHA-256 in `android/gradle/verification-metadata.xml` ("Dependency verification failed"). After changing a version, run `python3 tools/lock_gradle_packages.py`, which writes that list again, and commit it with the change.

Every vault change in `PasswordModel` goes through `VaultWriter`, which applies changes one at a time to the latest list, encrypts off the main thread, and only publishes the result while the vault is still open.

The published APK and app bundle are built and signed by the **Draft release** workflow ([RELEASING.md](RELEASING.md#6-android)). To make a signed build yourself, create a keystore once with `bash scripts/create-release-keystore.sh` in `android/` (keep `release.keystore` and `keystore.properties` offline — never commit them), then run `./gradlew :app:assembleRelease :app:bundleRelease`. Without `keystore.properties`, release builds stop instead of producing an unsigned file; add `-PallowUnsigned` to build one anyway for local inspection. The Google Play texts and pictures are in `android/fastlane/metadata/android/`, and [STORE_LISTINGS.md](STORE_LISTINGS.md) has the data safety answers.

For sideloading a debug build during development:

```bash
cd android
./gradlew :app:assembleDebug
```

Copy the APK from `app/build/outputs/apk/debug/` to the phone and allow installation from that source. The vault on the phone stays in the app's private storage until you export it.

### Device tests

The instrumented tests in `app/src/androidTest` refuse to run unless the app is installed as `app.localpassword.reviewtest`, so they can never seed or read a real vault. Use an emulator or a spare device with a screen lock and one enrolled fingerprint. `device-tests.init.gradle` gives the app that name and shrinks it as a release is shrunk, except that R8 keeps what the tests call (`app/device-tests.pro`):

```bash
./gradlew -I device-tests.init.gradle -PallowUnsigned :app:connectedReleaseAndroidTest
```

`.github/workflows/android-device.yml` runs these on emulators with Android 8, 11 and 15 (API 26, 30 and 35): every night, on demand, and on pull requests that change the device tests or the way the app is built. It leaves out `BiometricDeviceTest` and `SecurityDeviceTest`'s biometric case. Run those two by hand before a release.

`BiometricDeviceTest` waits for two fingerprint confirmations. On an emulator, send them with `adb emu finger touch 1` while the prompt is showing. The autofill tests (`SecurityDeviceTest`, `AutofillSaveDeviceTest`) temporarily switch the device's Autofill provider and restore it afterwards. `BrowserTrustDeviceTest` checks the installed Chrome against the bundled browser list, and `PasskeyDeviceTest` makes a passkey and signs in with it in Chrome's name on Android 14 and later, so run them on an image with Google Play.

Autofill trusts the website a form reports only from the browsers in `app/src/main/assets/trusted_browsers.json`, a copy of Google's privileged-browser list with release signing certificates only. Refresh it before a release and commit both files it changes:

```bash
python3 tools/update_trusted_browsers.py   # downloads the list; or pass a saved copy of apps.json
```

The script also rewrites the matching `<queries>` block in `AndroidManifest.xml`, which Android 11 and later need to see those browsers. `TrustedBrowsersTest` fails if the two disagree.

### Release app

Release builds are shrunk by R8 (`isMinifyEnabled` and `isShrinkResources`) but not renamed, so crash diagnostics keep readable names; the rules are in `android/app/proguard-rules.pro`. R8 also rewrites the code, so an app that passes every other test can still fail once it is shrunk. From 1.36.0 to 1.40.0 it did: the app brought a copy of `org.json`, which Android has too, and closed at the first save. Two checks look for this:

- `tools/check_android_app.py` reads the finished APK. It fails when the app brings a class that Android has too, or uses something that Android does not have:

  ```bash
  python3 tools/check_android_app.py android/app/build/outputs/apk/release/app-release-unsigned.apk "$ANDROID_HOME/platforms/android-37.1/android.jar"
  ```

- `tools/android_release_walk.py` installs the APK on an emulator and does what a new user does: it makes a vault, saves, edits and removes logins, copies a website code, opens the camera, exports the vault and imports it again (not on Android 11, whose list of files ignores adb's taps), changes the passphrase, and opens the vault again. It deletes the app's vault first, so it refuses to run on a real phone. It needs a signed APK, and `android/scripts/sign-for-emulator.sh` signs one with a throwaway key:

  ```bash
  android/scripts/sign-for-emulator.sh /tmp/signed android/app/build/outputs/apk/release/app-release-unsigned.apk
  python3 tools/android_release_walk.py /tmp/signed/app-release-unsigned.apk
  ```

  With `--fingerprint` it also turns on unlocking with a fingerprint. With `--update-from OLDER.apk` it makes the vault in an older version first. With `--every-button` it then taps each button of the app once, except those that use the network or lock the app.

Both run on every pull request (`tests.yml`), every night on more Android versions (`android-device.yml`), and on the signed APK before a release is drafted (`draft-release.yml`).

## Store packages and website

- `python3 extensions/build.py` writes the unpacked extension folders and development ZIPs to `dist/extensions/`, and store ZIPs to `dist/extensions/store/`. They are identical except that the development Chromium manifest carries a public key, which fixes its ID to the one that `password_app.py` and `extensions/register_host.py` allow when they run from source. An installed app allows only the store's extension. Pass `--output DIR` to build elsewhere. The version is the app's `APP_VERSION`, so each release bumps both.
- `site/` is the static project website (English and Spanish). Preview it with `python3 -m http.server 8000 --bind 127.0.0.1 --directory site`.
- `tests/test_store_packages.py` and `tests/test_site.py` run with the desktop tests and check package contents, store length limits, store image sizes, and that the site loads only its own files.
- Store screenshots and the Play feature graphic are committed; [STORE_LISTINGS.md](STORE_LISTINGS.md) says how they were made and how to redo them.
