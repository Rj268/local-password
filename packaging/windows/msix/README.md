# Microsoft Store package (MSIX)

The Windows app, packaged for the Microsoft Store. It is the same app as the
ZIP, built from the same `dist/windows/LocalPassword` folder. The Store signs
the copies it installs, so they open without a SmartScreen warning. The ZIP on
GitHub stays unsigned.

| File | What it is |
| --- | --- |
| `AppxManifest.xml.in` | The package manifest. `build_msix.ps1` fills in the identity and version. |
| `identity.json` | The Store identity from Partner Center, and the test identity CI uses. |
| `build_msix.ps1` | Builds `dist\windows\store\LocalPassword-VERSION.msix` with the Windows SDK's `makeappx.exe`. |
| `test_msix.ps1` | CI: signs a test copy with a throwaway certificate, installs it, checks it, uninstalls it. |
| `make_assets.py` | Writes the tile images in `Assets/` from `packaging/branding/app-icon.png`. |

## What differs from the ZIP

- **Windows 11 only.** Windows 10 cannot limit the exemptions below to the app's
  own folders and keys, and the Store refused the wider access
  ([STORE_VIRTUALIZATION.md](../../../docs/STORE_VIRTUALIZATION.md)). The ZIP
  still runs on Windows 10.
- **Updates** come from the Store. The Store copy hides **Check for updates**
  and the weekly check, and its **Get set up** card has no update step
  (`store_package.py`).
- **Browser fill** registers the helper by its app execution alias,
  `%LOCALAPPDATA%\Microsoft\WindowsApps\LocalPasswordBrowser.exe`. Windows
  installs the package in a folder whose name changes with every version; the
  alias keeps the same path, so browsers still find the helper after an update.
- **Where data lives** does not change. Windows normally keeps a packaged app's
  new AppData files and HKCU registry keys in a private copy and deletes them
  when the app is uninstalled. The manifest exempts the vault folder
  (`%LOCALAPPDATA%\local-password`), the browser fill manifests
  (`%LOCALAPPDATA%\LocalPasswordBrowser`) and Local Password's own entry under
  each browser's `NativeMessagingHosts` key, so uninstalling the Store copy keeps the vault,
  as uninstalling the ZIP does. Someone moving from the ZIP to the Store copy
  keeps the same vault. This needs the restricted capability
  `unvirtualizedResources`, which Partner Center asks you to justify (the text
  is in [STORE_LISTINGS.md](../../../docs/STORE_LISTINGS.md#microsoft-store)).

CI (the **Desktop tests and build (Windows)** job) runs `test_msix.ps1` on every
change: it writes from inside the installed package where the vault lives,
starts the browser fill helper through its alias, uninstalls the package, and
fails if the vault folder or the registry key went with it.

## Publishing, once

Done (December 2026):

- An individual developer account (free) at
  [storedeveloper.microsoft.com](https://storedeveloper.microsoft.com).
- The Store name **LocalPassword**, reserved on 10 December 2026. "Local
  Password" and "Local Password Manager" belong to other developers. A
  reservation lapses if nothing is submitted within three months, so the first
  submission is due by **10 March 2027**.
- Its public identity is in the `store` section of `identity.json` (Store ID
  `9PNZ4D9WFZRQ`, <https://apps.microsoft.com/detail/9PNZ4D9WFZRQ>). The test
  checks the publisher against the package family name Partner Center shows,
  so a mistyped publisher fails it. The package's display name is the reserved
  name; the Start menu entry still says "Local Password".

- Submission 1 (1.37.0) went to certification on 10 December 2026 with
  Private audience visibility, filled in from
  [STORE_LISTINGS.md](../../../docs/STORE_LISTINGS.md#microsoft-store). It was
  refused on 22 December 2026: the `unvirtualizedResources` request needed more
  detail. 1.39.0 narrows it and answers the questions.

Still to do: once it is approved, install it from the Store with the
maintainer's account, check the vault opens, browser fill works and
uninstalling keeps `%LOCALAPPDATA%\local-password`, then switch visibility to
Public in a new submission.

Each release after that: download the artifact from the tag's run and create a
new submission with it. The version comes from `APP_VERSION` in
`password_app.py`, with `.0` added, as the Store requires.

## Building it yourself

On Windows with the Windows SDK, after `packaging/windows/build.sh`:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\msix\build_msix.ps1 -Identity store
```

## Trying the Store package

The Store package is unsigned, so Windows only installs it from Partner
Center. To try it on a PC before submitting, use the test package: the same
app under the test identity, signed with a throwaway certificate the way
`test_msix.ps1` does it. Remove the test package before installing the Store
copy; the two can sit side by side, but would both register browser fill.
