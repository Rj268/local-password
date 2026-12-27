# Building and testing

Run commands from the repository root unless stated otherwise.

## Continuous integration

`.github/workflows/tests.yml` runs on every pull request and on pushes to `main`:

- **desktop-linux** (Ubuntu 22.04 and 24.04): shell syntax checks, the desktop unit and GUI tests under Xvfb with an isolated data folder, and the browser extension tests (`node --test extensions/test-background.cjs extensions/test-passkeys.cjs`). On 24.04 it also loads the built extension in a real Chromium with Playwright (`extensions/e2e/fill.test.cjs` and `passkeys.test.cjs`, pinned by its `package-lock.json`): the toolbar popup fills a local HTTPS login page, and a page creates a passkey and signs in with it, through stand-in native hosts (the passkey one answers with `passkey_requests.py`), so no vault is involved. Run them yourself with `python3 extensions/build.py`, `npm ci --prefix extensions/e2e` and `node --test extensions/e2e/fill.test.cjs extensions/e2e/passkeys.test.cjs`. On 24.04 it also runs `ruff check` and `mypy` with the settings in `pyproject.toml`, runs the tests under `coverage`, fails below 70% line and branch coverage (72% when this was set), and keeps the HTML report as the `desktop-coverage` artifact.
- **android**: checks the Gradle wrapper JAR against Gradle's published checksums, then `./gradlew --continue :vault:test :app:testDebugUnitTest :app:lintDebug` with JDK 21 and Android API 37.1, then a Kover line coverage report for `vault` (which must stay at 90% or more; 92.7% when this was set) and the app's unit tests (reported only), kept as the `android-coverage` artifact, and `./gradlew ktlintCheck` for Kotlin style (Android Studio style, 140 columns, set in `.editorconfig`). When ktlint fails, the `ktlint-fixes` artifact has a patch with every fix ktlint can make. The wrapper also checks the Gradle download against `distributionSha256Sum`, and Gradle checks every plugin and library against `android/gradle/verification-metadata.xml` ([Android](#android)).
- **desktop-macos** (macOS 15, Apple Silicon): the desktop tests with Homebrew GTK and the hash-locked Python packages the Mac build uses.
- **desktop-windows** (MSYS2 UCRT64, with the packages pinned in `packaging/windows/msys2-packages.lock`): the same desktop tests against the Windows clipboard and file locks, then `packaging/windows/build.sh`, checking the zip exists and the desktop modules were bundled. The artifact includes `toolchain-versions.txt`, the MSYS2 packages that build bundled; the macOS DMG builds keep the same file for Homebrew and pip.

GitHub gives up on a job when no Mac is free for 15 minutes. `retry-waiting-jobs.yml` starts those jobs again for up to two hours, so a red run means that something failed, or that no Mac was free in all that time.

A ruleset on `main` requires a pull request and makes four checks required: both desktop-linux runs, android, and desktop-windows. Device tests (`connectedDebugAndroidTest`) run nightly on emulators with Android 8, 11 and 15 in `android-device.yml`, which also installs the R8-shrunk release APK and checks that it starts; the two tests that need a fingerprint confirmation are run by hand. See [Device tests](#device-tests).

### Lint, type check, and coverage on your computer

```bash
pip install -r requirements-dev.txt   # or use the dev container
ruff check .
mypy
coverage run -m unittest discover -s tests -t . && coverage report
```

`mypy` checks the desktop modules that have no GTK import, listed in `pyproject.toml`; add a new GTK-free module there. Raise `--fail-under` in `.github/workflows/tests.yml` when coverage has grown.

## Desktop code layout

- `password_app.py` — starts the app and holds the window's shared core: the unlocked key, locking, the clipboard, the passphrase and recovery-key dialogs, and browser fill. `PasswordWindow` is composed from one class per page:
  - `page_generator.py` (Generate), `page_dashboard.py` (Dashboard), `page_vault.py` (Vault: the list, row actions, editors, breach check), `page_settings.py` (Settings, backups, import and export), and `page_sync.py` (sync folder, Send vault / Receive vault).
  - The pages use the window's widgets through `self` and never import `password_app`; shared GTK helpers are in `ui_common.py`.
- `generation.py` — password generation options and results. No GTK.
- `vault_entries.py` — changes to saved entries (rename, favorite, archive, replace) and how the list is sorted and filtered. No I/O.
- `vault_model.py` — the saved entry records and the checks on each field. No I/O.
- `vault_store.py` — the vault file: format, keys, write lock, backups, merges, and CSV import and export. No GTK.
- `preferences.py` — this computer's settings (appearance, onboarding, Settings page choices). They hold no passwords.
- `vault_health.py` — weak, reused, stale, and breached checks. `HealthIndex` groups reused passwords once per list so checking every entry stays linear.
- `breach_check.py` — the Have I Been Pwned range client; the only desktop module that calls that service.
- `update_check.py` — the optional check for a newer release; the only desktop module that contacts GitHub. It never downloads anything.
- `crash_log.py` — opt-in local crash diagnostics: error class and code locations only, never sent.
- `activity_log.py` — opt-in local activity log: what each sync, import and transfer did, as counts and times only, never sent.
- `vault_checkup.py` — the dashboard's Get set up steps and Security checkup lines, worked out offline from the last copy date, sync and password health.
- `vault_sync.py` — Send vault / Receive vault.
- `folder_sync.py` — the sync folder: per-device files, the merge of each login's fields with deletion records, and settings. Android has the same in `FolderSync.kt` and `LoginMerge.kt` in the `vault` module, and the iPhone in `FolderSync.swift` and `LoginMerge.swift`; all are checked against the shared cases in `sync_vectors.json` and `sync_random_vectors.json` in `android/vault/src/test/resources` (regenerate with `python3 tools/make_sync_vectors.py`).
- `browser_native.py` and `browser_bridge.py` — browser fill: the helper a browser starts for the extension, and the local socket it uses to ask the open app.
- `browser_setup.py` — registers that helper with Chrome, Chromium, Brave, Edge and Firefox for this user (**Settings → Browser fill**, or `extensions/register_host.py`), and finds the helper bundled with each package.
- `i18n.py` — looks up translations of on-screen text; see [Translations](#translations).
- `theme.py` — the desktop colour palette and the stylesheets built from it. `tests/test_theme.py` checks the brand colours against Android, the browser extension and the website.
- `random_password_generator.py` — the generator and command line.

`password_app` re-exports the names that moved, so `password_app.SavedPassword` and similar still work. New files must be added to `packaging/build-deb.sh` and `packaging/linux/verify-package.py`, and to the hidden imports in `packaging/windows/build.sh`, `packaging/macos/LocalPassword.spec`, `packaging/appimage/LocalPassword.spec`, `extensions/build_native_host.py` and the Windows check in `.github/workflows/tests.yml`. `tests/test_desktop_modules.py` fails if any of those lists misses a module the app imports.

## Translations

On-screen text in the desktop modules goes through `_()` or, when it depends on a count, `ngettext()` from `i18n.py`. The English text is the message id. Pass whole sentences with named fields, such as `_("Saved {name}.").format(name=name)`, so translators can reorder them; do not build sentences by joining pieces.

- `python3 tools/extract_messages.py` rewrites `po/local-password.pot` from the source. The tests fail when the template is out of date, when a `.format()` call does not fill exactly the fields of its message, or when a literal reaches a label, button, title, placeholder, tooltip or accessible name without `_()`.
- `LOCAL_PASSWORD_PSEUDO_LOCALE=1 python3 password_app.py` shows every translated string accented, bracketed and about 30% longer, so untranslated text and clipped layouts stand out.
- Translations live in `po/<language>.po` (Spanish is `po/es.po`; its header lists the glossary). `python3 tools/compile_messages.py` turns each into `locale/<language>/LC_MESSAGES/local-password.mo` next to `i18n.py`, with no gettext tools needed; the `.mo` files are committed, and every package (Debian, Windows, macOS, browser host) copies the `locale` folder. `tests/test_spanish.py` fails when a message is untranslated or stale, a placeholder or markup tag differs, or a `.mo` file is out of date.
- The language comes from `LANGUAGE`, `LC_ALL`, `LC_MESSAGES` or `LANG`. Apps opened from the Windows Start menu or the macOS Finder usually have none of those, so `i18n.py` asks the system's own language setting. To try Spanish from a terminal: `LANGUAGE=es python3 password_app.py`. The command-line generator (`random_password_generator.py`) uses the same catalog.

On Android, on-screen text lives in `android/app/src/main/res/values/strings.xml` and is read with `stringResource()` in composables, `LocalResources.current.getString()` inside their callbacks, and `getString()` elsewhere; counts use `<plurals>`. The `vault` module has no Android resources, so its messages go through `VaultText.text()` with the English text as the id; `VaultStrings.kt` in the app maps each one to a `vault_*` resource. `StringResourcesTest` fails when app code shows a literal, when a vault message has no resource with the same English, or when a call passes the wrong number of format arguments. Spanish is `values-es/strings.xml`, and `StringResourcesTest` also fails when it misses a string or plural, or a placeholder differs (Spanish plurals have `one`, `many` and `other`). `generateLocaleConfig` lists the languages to Android 13 and later, so **Settings → Apps → Local Password → Language** can pick one. Debug builds enable the `en-XA` and `ar-XB` pseudo-locales: pick them under the app's language in Android Settings, or run `adb shell cmd locale set-app-locales <package> --locales en-XA`.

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

The window is ready to build on Windows. Saved passwords go in `%LOCALAPPDATA%\local-password\saved.vault`. Copy uses the Windows clipboard. Build on Windows using MSYS2 UCRT64. The packaged application bundles Python and GTK; users do not need to install Python separately.

On a Windows computer:

1. Install [MSYS2](https://www.msys2.org/) and open the **UCRT64** shell.
2. Install the libraries and the packager:

```bash
pacman -S --needed \
  mingw-w64-ucrt-x86_64-gtk3 \
  mingw-w64-ucrt-x86_64-python \
  mingw-w64-ucrt-x86_64-python-gobject \
  mingw-w64-ucrt-x86_64-python-cryptography \
  mingw-w64-ucrt-x86_64-python-pillow \
  mingw-w64-ucrt-x86_64-pyinstaller \
  mingw-w64-ucrt-x86_64-librsvg
```

To bundle exactly what the published ZIP bundles, run `bash packaging/windows/msys2-packages.sh install` instead: it installs the package files pinned in `packaging/windows/msys2-packages.lock`, checking each SHA-256. CI does this. The **MSYS2 package lock** workflow checks every Monday for newer packages and, when there are some, fails with the new lock as its `msys2-packages-lock` artifact; commit that file to update the Windows build.

Pillow is optional for a normal build when `packaging/windows/local-password.ico` is already in the repo. Install it only if you need to regenerate icons with `python packaging/windows/make_icon.py`.

3. From the project folder, run `bash packaging/windows/build.sh`. The script removes SVG theme icons and leaves a PNG fallback, so the window can open. It also stamps the green key onto `LocalPassword.exe` and writes `dist/windows/LocalPassword-windows.zip`.
4. Install it into the Start menu and onto the desktop:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File dist/windows/install.ps1 -Source dist/windows/LocalPassword
```

Open **Local Password** from the Start menu. Dark, on the Settings page, switches the colors and remembers that choice in `%LOCALAPPDATA%\local-password\appearance`. Clipboard clear and auto-lock preferences stay in `%LOCALAPPDATA%\local-password\preferences`. Change passphrase, Export vault, Import vault, Import CSV, Export CSV, Send vault, and Receive vault are on that page too. Those files hold no passwords. Remove the app from Settings, Apps.

The zip is what other people download. Send `dist/windows/LocalPassword-windows.zip`. They unzip it and double-click **Install Local Password**. The program then appears in the Start menu and on the desktop. The libraries stay in the installed folder.

Windows may warn that the program is unrecognized until it is signed with a code-signing certificate. Signing is a separate step after the exe runs. Recipients choose **More info**, then **Run anyway**.


## macOS

See the [Mac build guide](../packaging/macos/README.md).

## Android

Android version **1.40.0** uses version code **13117**, minimum SDK 26, compile SDK 37, and target SDK 36. Install the Android API 37 platform and use JDK 17 or newer compatible with the build tools.

Android includes biometric unlock with passphrase fallback and an Autofill service. Enable Local Password as the Autofill provider in Android settings, save an entry with the matching website URL, then focus a sign-in field. Check the destination shown before selecting a login. These features work with the local encrypted vault.

Build it from `android/` with the Android SDK installed:

```bash
cd android
export ANDROID_HOME=/path/to/android-sdk
./gradlew :vault:test :app:assembleDebug
```

Unit tests and lint, as CI runs them: `./gradlew --continue :vault:test :app:testDebugUnitTest :app:lintDebug ktlintCheck`; `./gradlew ktlintFormat` fixes most style findings.

Gradle refuses a plugin or library that differs from its SHA-256 in `android/gradle/verification-metadata.xml` ("Dependency verification failed"). After changing a version, run `python3 tools/lock_gradle_packages.py`, which writes that list again, and commit it with the change.

Every vault change in `PasswordModel` goes through `VaultWriter`, which applies changes one at a time to the latest list, encrypts off the main thread, and only publishes the result while the vault is still open.

For Google Play, create an upload keystore with `bash scripts/create-release-keystore.sh` in `android/` (keep `release.keystore` and `keystore.properties` offline — never commit them), then build the App Bundle with `./gradlew :app:bundleRelease`. Without `keystore.properties`, release builds stop instead of producing an unsigned file; add `-PallowUnsigned` to build one anyway for local inspection. Upload `app/build/outputs/bundle/release/app-release.aab` in Play Console. Privacy policy URL: this repo’s `PRIVACY.md`. The listing text and icon are in `android/fastlane/metadata/android/`; [STORE_LISTINGS.md](STORE_LISTINGS.md) has the data safety answers and what is still missing.

For sideloading a debug build during development:

```bash
cd android
./gradlew :app:assembleDebug
```

Copy the APK from `app/build/outputs/apk/debug/` to the phone and allow installation from that source. The vault on the phone stays in the app's private storage until you export it.

### Device tests

The instrumented tests in `app/src/androidTest` refuse to run unless the app is installed as `app.localpassword.reviewtest`, so they can never seed or read a real vault. Use an emulator or a spare device with a screen lock and one enrolled fingerprint, and pass the suffix through a throwaway Gradle init script:

```bash
cat > /tmp/reviewtest.init.gradle <<'EOF'
allprojects { p ->
    p.plugins.withId('com.android.application') {
        p.android.buildTypes.debug.applicationIdSuffix = '.reviewtest'
    }
}
EOF
./gradlew -I /tmp/reviewtest.init.gradle :app:connectedDebugAndroidTest
```

`.github/workflows/android-device.yml` runs these on emulators with Android 8, 11 and 15 (API 26, 30 and 35): every night, on demand, and on pull requests that change the device tests or `proguard-rules.pro`. It leaves out `BiometricDeviceTest` and `SecurityDeviceTest`'s biometric case. Run those two by hand before a release.

Release builds are shrunk by R8 (`isMinifyEnabled` and `isShrinkResources`) but not renamed, so crash diagnostics keep readable names; the rules are in `android/app/proguard-rules.pro`. The Tests workflow builds the shrunk release on every pull request.

`BiometricDeviceTest` waits for two fingerprint confirmations. On an emulator, send them with `adb emu finger touch 1` while the prompt is showing. The autofill tests (`SecurityDeviceTest`, `AutofillSaveDeviceTest`) temporarily switch the device's Autofill provider and restore it afterwards. `BrowserTrustDeviceTest` checks the installed Chrome against the bundled browser list, so run it on an image with Google Play.

Autofill trusts the website a form reports only from the browsers in `app/src/main/assets/trusted_browsers.json`, a copy of Google's privileged-browser list with release signing certificates only. Refresh it before a release and commit both files it changes:

```bash
python3 tools/update_trusted_browsers.py   # downloads the list; or pass a saved copy of apps.json
```

The script also rewrites the matching `<queries>` block in `AndroidManifest.xml`, which Android 11 and later need to see those browsers. `TrustedBrowsersTest` fails if the two disagree.

## Store packages and website

- `python3 extensions/build.py` writes the unpacked extension folders and development ZIPs to `dist/extensions/`, and store ZIPs to `dist/extensions/store/`. They are identical except that the development Chromium manifest carries a public key, which fixes its ID to the one that `password_app.py` and `extensions/register_host.py` allow when they run from source. An installed app allows only the store's extension. Pass `--output DIR` to build elsewhere. The version is the app's `APP_VERSION`, so each release bumps both.
- `site/` is the static project website (English and Spanish). Preview it with `python3 -m http.server 8000 --bind 127.0.0.1 --directory site`.
- `tests/test_store_packages.py` and `tests/test_site.py` run with the desktop tests and check package contents, store length limits, store image sizes, and that the site loads only its own files.
- Store screenshots and the Play feature graphic are committed; [STORE_LISTINGS.md](STORE_LISTINGS.md) says how they were made and how to redo them.
