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
| `test_msix.ps1` | CI: signs a test copy with a throwaway certificate, installs it, checks it, uninstalls it, installs it again. |
| `../store_check.py` | The steps the installed app runs in that test. It refuses outside the test package. |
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
change. The installed app saves a vault and sets up browser fill, the package is
uninstalled and installed again, the same vault opens, a real browser fills a login after
approval, and Remove and Delete vault leave no browser entry, vault or backup. The table in
[STORE_VIRTUALIZATION.md](../../../docs/STORE_VIRTUALIZATION.md#6-test-results) lists
every check.

## Publishing

Set up in December 2026:

- An individual developer account (free) at
  [storedeveloper.microsoft.com](https://storedeveloper.microsoft.com).
- The Store name **LocalPassword**. "Local Password" and "Local Password
  Manager" belong to other developers.
- Its public identity, in the `store` section of `identity.json` (Store ID
  `9PNZ4D9WFZRQ`, <https://apps.microsoft.com/detail/9PNZ4D9WFZRQ>). The test
  checks the publisher against the package family name Partner Center shows,
  so a mistyped publisher fails it. The package's display name is the reserved
  name; the Start menu entry still says "Local Password".

[STORE_LISTINGS.md](../../../docs/STORE_LISTINGS.md#microsoft-store) says where
each submission stands and holds the texts and answers for Partner Center.

For each release, download the `LocalPassword-microsoft-store` artifact from the
tag's **Tests** run and create a new submission with it. The version comes from
`APP_VERSION` in `password_app.py`, with `.0` added, as the Store requires. When
the Store has published it, install it from there and check that the vault opens,
that browser fill works, and that uninstalling keeps
`%LOCALAPPDATA%\local-password`.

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
