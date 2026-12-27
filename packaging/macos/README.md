# Local Password for macOS

This Mac build uses the same desktop code and Create / Vault / Settings layout as Windows and Linux. Version **1.39.0** DMGs are available on [GitHub Releases](https://github.com/Rj268/local-password/releases/tag/v1.39.0).

## Install

The published `macos15` DMGs require macOS 15 or later. Choose `arm64` for Apple Silicon (M-series), or `x86_64` for Intel. A separate experimental `macos12-x86_64` build targets Intel Macs running macOS 12 Monterey or newer; it passed the binary minimum-version audit and still needs testing on an actual Monterey Mac. Open the DMG and drag **Local Password.app** to **Applications**, then eject the disk image and open the app from Applications.

From 1.37.0 the release DMGs, and the app inside each, are signed with the project's Apple Developer ID and notarized by Apple, so macOS opens them without a warning ([code signing policy](../../docs/CODE_SIGNING.md)). Releases up to 1.36.0 had only an ad-hoc integrity signature, and builds from pull requests still do. The 1.31.8 Apple Silicon build was manually exercised on an M1 Mac. Intel Monterey still needs testing on a real Monterey Mac; this does not validate every build or feature. The build does not remove quarantine attributes or disable macOS security settings.

## Vault and settings

New Mac installations store the encrypted vault in `~/Library/Application Support/local-password/saved.vault`. Existing source installations using `~/.local/share/local-password/saved.vault` keep that location. The `XDG_DATA_HOME` override is also respected.

Use Settings to import or export an encrypted vault. Windows and Android vault files use the same format. Keep a backup and your recovery key. Never include a personal vault in the application bundle.

## Build

Build each architecture on a Mac of that architecture. GitHub Actions uses separate macOS 15 Apple Silicon and Intel runners. No signing credentials or personal vault files are needed.

**Apple Silicon:** install Homebrew's `python@3.14`, `gtk+3`, `gobject-introspection`, `cairo`, `pkgconf`, `adwaita-icon-theme`, and `librsvg`. Create a Python 3.14 virtual environment, run `python -m pip install --require-hashes -r packaging/macos/build-requirements.txt`, and run `bash packaging/macos/build.sh` with that environment active. Every Python package in that file is pinned to an exact version and hash, so pip refuses anything else; Dependabot proposes updates weekly.

**Intel:** Homebrew no longer publishes Intel macOS packages, and building GTK from source fails on GitHub's Intel runners, so both Intel builds use conda-forge instead. Create the environment from `packaging/macos/intel-monterey.lock` (Python 3.12), which names every package file with its SHA-256, and install PyInstaller into it:

```bash
micromamba create -n local-password-monterey -f packaging/macos/intel-monterey.lock
micromamba activate local-password-monterey
python tools/lock_build_requirements.py macos --only PyInstaller altgraph macholib pyinstaller-hooks-contrib > build-tools.txt
python -m pip install --require-hashes --no-deps -r build-tools.txt
```

Then run `bash packaging/macos/build.sh` inside it. To change a package, edit `intel-monterey.yml` and run `python3 tools/lock_conda_packages.py`, which writes the lock again. The macOS 15 Intel DMG is the **intel** job of **Build macOS DMGs**; the Monterey DMG below uses the same environment with a macOS 12 target.

The workflow tests the shared desktop code, creates an `.app`, checks native-library architecture and portability, verifies bundle integrity, creates and mounts the DMG read-only, and runs a synthetic save/unlock and UI smoke test from the mounted application. It then records a signed GitHub attestation of where the DMG was built (see [Checking a download](../../SECURITY.md#checking-a-download)). Build artifacts include the DMG, checksum, and verification reports. It does not publish a GitHub release automatically.

### AutoFill extension (Safari passkeys)

`packaging/macos/autofill/build.sh` builds `LocalPasswordAutoFill.appex`, an
AutoFill credential provider for macOS 14 and later, into `Contents/PlugIns`.
It lets Safari and other Mac apps use the vault's passkeys and logins by asking
the running app over the app group socket; it never reads the vault
([PASSKEYS.md](../../docs/PASSKEYS.md#safari-and-other-mac-apps)). The build
compiles a small check program from the same Swift files, runs
`tools/check_autofill_bridge.py` against the real Python listener, and checks
the extension with `pluginkit`. Release signing needs two Developer ID
provisioning profiles, for `app.localpassword.desktop.autofill` and for the app
`app.localpassword.desktop`, because System Settings lists the extension only
when the app holding it carries the AutoFill entitlement too
([CODE_SIGNING.md](../../docs/CODE_SIGNING.md#7-the-autofill-provisioning-profiles));
without both the signed app leaves the extension out. The extension's own
minimum (14.0) is checked separately from the app's, so the Monterey build can
carry it.

### Moving logins between password managers (macOS 26)

`packaging/macos/transfer/build.sh` builds `LocalPasswordTransfer.bundle` into
`Contents/PlugIns`: the Swift part that uses Apple's credential exchange
([CREDENTIAL_EXCHANGE.md](../../docs/CREDENTIAL_EXCHANGE.md)). It needs Xcode 26 or
later installed in `/Applications`, and uses it for this part only when an older one
is selected. It is built for macOS 26 and checked against that minimum;
`app_transfer.py` loads it only there, so the app's own minimum does not change.
CI builds it on macOS 26 too and calls it with `tools/check_mac_transfer.py`.

### Intel Monterey candidate

The separate **Build Intel Mac Monterey DMG** workflow uses conda-forge's native
Quartz GTK runtime with Python 3.12. `tools/lock_conda_packages.py` chooses the
packages with `CONDA_OVERRIDE_OSX=12.0`, and the app sets
`MACOSX_DEPLOYMENT_TARGET=12.0`. This avoids using the macOS 15
Homebrew runtime for the older target. Merely changing Info.plist is insufficient.

`verify_bundle.py` reads each Intel Mach-O binary's load commands and rejects
deployment targets above the minimum declared by the application. It checks
the minimum OS, not the SDK version used to compile the file. The report records
both the declared minimum and the actual macOS version used for the smoke test.
GitHub's runner is macOS 15, so that runtime test does not certify macOS 12.
The Monterey build also carries the Safari extension. Safari on macOS 12 stops
at 17.6, which shows an extension from outside the Mac App Store only with the
developer setting **Allow unsigned extensions**; on an Intel Mac with macOS 13
or 14 and Safari 18.4 or later it works as in the macOS 15 builds.

Conda package versions/URLs are included in `conda-packages.txt` with the build
artifacts. The existing Apple Silicon release is unaffected. This workflow does
not publish or replace existing release assets.

The app bundles Python, GTK, PyGObject, cryptography, and supporting libraries. Source and license information is available from [Python](https://www.python.org/), [GTK](https://www.gtk.org/), [PyGObject](https://pygobject.gnome.org/), [cryptography](https://cryptography.io/), and the Homebrew formulae used for the build. The application and EFF wordlist licenses are included in the bundle.
