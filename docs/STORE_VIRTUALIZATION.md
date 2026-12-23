# Microsoft Store package: what it writes outside its private storage

Windows normally keeps the AppData files and HKCU registry keys of a Store app in a
private copy, hides them from other programs, and deletes them when the app is
uninstalled. Local Password is an offline password manager and asks for one exception,
the restricted capability `unvirtualizedResources`, for two folders and one registry key
of its own per browser. This page says exactly what the exception covers and why. It
answers the questions of the Store review of 22 December 2026 and applies to the Store
package from version **1.39.0**.

## Why it is needed

- **The vault.** There is no account and no server: the encrypted vault file on the
  computer can be the user's only copy of their passwords. In private storage,
  uninstalling or resetting the app would delete it for good.
- **Browser fill.** Chrome, Chromium, Brave, Edge and Firefox find a native messaging
  helper by reading `HKEY_CURRENT_USER\Software\...\NativeMessagingHosts` and the
  manifest file it names. They cannot see a key or a file in the app's private storage,
  so without the exception the browser extension cannot reach the app. Browsers offer no
  other way to register a helper on Windows.

## Exact paths and keys

| Location | What is there |
| --- | --- |
| `%LOCALAPPDATA%\local-password` | The encrypted vault, its encrypted automatic backups, and the app's settings |
| `%LOCALAPPDATA%\LocalPasswordBrowser` | One small JSON manifest per browser: the helper's path and which extension may start it. No secrets |
| `HKEY_CURRENT_USER\Software\Google\Chrome\NativeMessagingHosts\app.localpassword.browser` | Path of Chrome's manifest |
| `HKEY_CURRENT_USER\Software\Chromium\NativeMessagingHosts\app.localpassword.browser` | Path of Chromium's manifest |
| `HKEY_CURRENT_USER\Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\app.localpassword.browser` | Path of Brave's manifest |
| `HKEY_CURRENT_USER\Software\Microsoft\Edge\NativeMessagingHosts\app.localpassword.browser` | Path of Edge's manifest |
| `HKEY_CURRENT_USER\Software\Mozilla\NativeMessagingHosts\app.localpassword.browser` | Path of Firefox's manifest |

No other file or registry location needs unvirtualized access. Anything else the app or
its libraries write under AppData or HKCU stays in the package's private storage, and an
entry another program has under `NativeMessagingHosts` is out of reach.

## Manifest declarations

From [`AppxManifest.xml.in`](../packaging/windows/msix/AppxManifest.xml.in), in full:

```xml
<virtualization:FileSystemWriteVirtualization>
  <virtualization:ExcludedDirectories>
    <virtualization:ExcludedDirectory>$(KnownFolder:LocalAppData)\local-password</virtualization:ExcludedDirectory>
    <virtualization:ExcludedDirectory>$(KnownFolder:LocalAppData)\LocalPasswordBrowser</virtualization:ExcludedDirectory>
  </virtualization:ExcludedDirectories>
</virtualization:FileSystemWriteVirtualization>
<virtualization:RegistryWriteVirtualization>
  <virtualization:ExcludedKeys>
    <virtualization:ExcludedKey>HKEY_CURRENT_USER\Software\Google\Chrome\NativeMessagingHosts\app.localpassword.browser</virtualization:ExcludedKey>
    <virtualization:ExcludedKey>HKEY_CURRENT_USER\Software\Chromium\NativeMessagingHosts\app.localpassword.browser</virtualization:ExcludedKey>
    <virtualization:ExcludedKey>HKEY_CURRENT_USER\Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\app.localpassword.browser</virtualization:ExcludedKey>
    <virtualization:ExcludedKey>HKEY_CURRENT_USER\Software\Microsoft\Edge\NativeMessagingHosts\app.localpassword.browser</virtualization:ExcludedKey>
    <virtualization:ExcludedKey>HKEY_CURRENT_USER\Software\Mozilla\NativeMessagingHosts\app.localpassword.browser</virtualization:ExcludedKey>
  </virtualization:ExcludedKeys>
</virtualization:RegistryWriteVirtualization>
```

## Windows versions

The package supports **Windows 11 only** (`MinVersion="10.0.22000.0"`), on every version
of which Windows reads the lists above. Earlier packages also supported Windows 10, which
ignores the lists, so they declared `desktop6:FileSystemWriteVirtualization` and
`desktop6:RegistryWriteVirtualization` as `disabled`; that lifted virtualization for the
whole of AppData and HKCU. Both declarations are gone. People on Windows 10 can use the
[ZIP on GitHub](https://github.com/Rj268/local-password/releases).

## Uninstalling, and getting the data back

- Uninstalling the Store app leaves `%LOCALAPPDATA%\local-password` in place, with the
  vault and its backups, still encrypted.
- Installing Local Password again, from the Store or from GitHub, opens the same vault
  with the user's passphrase or recovery key. **Settings → Restore backup** opens an
  automatic backup. **Export vault** makes a copy anywhere the user chooses.
- To erase the data instead, the user chooses **Settings → Danger zone → Delete vault**
  before uninstalling, or deletes the folder.

## The browser helper

- **Consent.** Nothing is registered when the app is installed or started. The user
  chooses **Settings → Browser fill → Set up browser fill**. Only browsers the user has
  run get an entry. Every login the extension asks for must then be approved in the app.
- **What is registered.** For each browser, the manifest file and the HKCU value above.
  They name the helper's app execution alias, declared in the package manifest,
  `%LOCALAPPDATA%\Microsoft\WindowsApps\LocalPasswordBrowser.exe`.
- **Turning it off.** **Settings → Browser fill → Remove** deletes the manifest files and
  the registry entries.
- **Uninstalling.** Windows removes the helper and its alias with the package. An MSIX
  app gets no chance to run at uninstall, so if the user did not choose **Remove** first,
  the manifest files and HKCU values stay. They hold no secrets and name a program that
  is no longer there, so a browser starts nothing. Reinstalling and choosing **Remove**
  deletes them.

## What the app does not do

It does not write to HKEY_LOCAL_MACHINE, change system-wide settings, install a service
or a driver, ask for administrator rights, or change another application's data.

## How this is checked

[`test_msix.ps1`](../packaging/windows/msix/test_msix.ps1) runs on Windows for every
change. It installs the package under a test identity and, from a program inside it,
writes to both folders and all five keys, to another folder and key, and to another
program's name under Chrome's `NativeMessagingHosts`. It fails unless the first are real,
all the others stay private, and the vault folder is still there after uninstalling.
`tests/test_store_msix.py` compares the manifest with the paths the app's code uses.
