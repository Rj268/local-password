# Microsoft Store package: what it writes outside its private storage

Windows normally keeps the AppData files and HKCU registry keys of a Store app in a
private copy, hides them from other programs, and deletes them when the app is
uninstalled. Local Password is an offline password manager and asks for one exception,
the restricted capability `unvirtualizedResources`, for two folders and one registry key
of its own per browser.

The first part answers the six questions of the Store review of 31 December 2026, in
their order. The second part lists exactly what the exception covers.

## Answers to the review

### 1. The manifest of the 1.39.0 package

[`AppxManifest-1.39.0.xml`](store/AppxManifest-1.39.0.xml) is the manifest inside the
submitted `LocalPassword-1.39.0.msix`, unchanged. In it:

- **Windows 11 minimum:** `<TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.22000.0" .../>`,
  the only device family.
- **Two excluded directories:** `$(KnownFolder:LocalAppData)\local-password` and
  `$(KnownFolder:LocalAppData)\LocalPasswordBrowser`.
- **Five excluded registry keys:** `app.localpassword.browser` under the
  `NativeMessagingHosts` key of Chrome, Chromium, Brave, Edge and Firefox.
- **No global opt-out:** there is no `desktop6` namespace and no
  `desktop6:FileSystemWriteVirtualization` or `desktop6:RegistryWriteVirtualization`.

The package in the new submission declares the same Windows version, exclusions and
capabilities. Since 1.40.0 it also declares the `otpauth` link type, which websites use
to set up two-factor sign-in.

### 2. Why private storage with backups or exports is not enough

- **The vault and its backups would be deleted together.** The app makes encrypted
  backups on its own and keeps them beside the vault. In private storage, uninstalling
  the app deletes that storage, and the backups with it.
- **There is no other copy.** Local Password has no account and no server. If the vault
  is gone, nobody can give the passwords back.
- **An export depends on the user having made one, recently.** People uninstall to fix a
  problem or to free space, without expecting to lose every password they have. An
  export from last month lacks the passwords saved since then, and Windows gives the app
  no chance to ask for a new one before it is uninstalled.
- **Why the whole folder.** It is Local Password's own folder and holds nothing of any
  other program: the vault, the `backups` folder, the lock file that stops two copies
  overwriting each other, and the app's settings. The manifest excludes folders, not
  single files, and the app saves by writing a new file beside the vault and renaming
  it, so that a power cut cannot damage the vault. Both files have to be in that folder.

### 3. What stays for browsers after uninstalling, and its safeguards

If the user chose **Settings → Browser fill → Remove** first, no entry stays. Since the
version after 1.40.1, that page says to choose Remove before uninstalling. An MSIX app
gets no chance to run while it is uninstalled, so otherwise one manifest file and one
HKCU value per browser stay.

What can stay in every case is empty: Windows makes the excluded keys and folders itself
whenever a program of the package starts, also after Remove. Such a key has no value and
the folder has no file, so they name no program and browsers start nothing. The app
cannot prevent this. The rest of this answer is about entries that were not removed.

- **They hold no secrets:** only the helper's path and the ID of our extension.
- **They start nothing.** The path is the app execution alias
  `%LOCALAPPDATA%\Microsoft\WindowsApps\LocalPasswordBrowser.exe`. Windows removes the
  alias with the package, so the browser finds no program and reports that the helper is
  missing.
- **Reuse by another website or extension:** websites cannot start native messaging
  helpers at all, and the browser refuses every extension except the ID in the file.
- **Redirection by another program:** HKCU and AppData belong to the user, so any
  program the user runs can already register a browser helper of its own, with or without
  our entry. A leftover entry gives it nothing new. Such a program would also get nothing
  from the vault: the extension stores no passwords, and sends only the address of the
  page, or the page's passkey request.
- **While the app is installed,** Settings shows for which browsers fill is set up, and
  says so when an entry points to another program than this copy's helper.
- **Afterwards,** installing Local Password again and choosing **Remove** deletes the
  entries.

### 4. Only our extension, and only after approval

- **Extension.** The manifest files allow one extension each: the published one in the
  Chrome Web Store (`dmadlnapjlnlelfkemhlpomgnifffjkl`) for Chrome, Chromium, Brave and
  Edge, and `browser@localpassword.app` for Firefox. The browser enforces this.
- **Helper and app.** The helper passes a request to the app over a local named pipe.
  Both sides must prove they know a random key, which the app makes at every start and
  deletes when it closes. If the app is not open, the helper asks for the passphrase and
  the approval itself.
- **Approval of every login.** The user must unlock the vault with the passphrase or
  recovery key, or with Windows Hello if they turned it on. The app then names the
  website and the user chooses **Fill selected login** or **Cancel**. For 10 minutes
  after unlocking, or until the vault locks, the app does not ask for the passphrase
  again, but it asks for this approval every time. Only the approved login's username
  and password go to that page. If the login has a two-factor code, the current code is
  copied to the clipboard. The form is never submitted.
- **Passkeys** are also approved in the app each time, and the private key never leaves
  the vault.

### 5. What the user is told, and what Delete vault removes

From the version after 1.40.1, these say that uninstalling keeps the encrypted vault and
its automatic backups on the computer:

- **the app**, in **Settings → Danger zone**: "Uninstalling Local Password keeps your
  encrypted vault and its automatic backups on this computer. Delete vault erases both,
  so you can start again. This cannot be undone. Files you
  exported and copies in a sync folder stay.";
- **the Store description**, in English and Spanish;
- **the [privacy policy](../PRIVACY.md)** and the **[user guide](../USER_GUIDE.md#uninstalling-on-a-computer)**.

**Delete vault removes all automatic backups**, together with the vault, unfinished
temporary files, the passphrase saved for Windows Hello, the sync settings and the
diagnostics and activity logs. It does not remove files the user exported to a place
they chose, or copies in a sync folder they chose; the text above says so. Choices such
as the theme stay, and hold no passwords.

### 6. Test results

[`test_msix.ps1`](../packaging/windows/msix/test_msix.ps1) runs on Windows Server 2025 in
GitHub Actions for every change and every release, in the job **Desktop tests and build
(Windows)** of the [Tests workflow](https://github.com/Rj268/local-password/actions/workflows/tests.yml).
It installs the package with the same files and declarations as the Store package, under
a test identity, because only the Store can sign the real one. The app itself does each
step, through its own window and buttons. The test fails unless all of this is true:

| Step | What is checked |
| --- | --- |
| Save | The app makes a vault with two logins and its automatic backup, both encrypted, in `%LOCALAPPDATA%\local-password` |
| **Set up browser fill** | Chrome, Chromium, Brave, Edge and Firefox each get one entry, which names the alias and allows only the published extension |
| Uninstall | The vault and the backup are still there, with the same SHA-256. The helper's alias is gone |
| Install again | The same vault opens with the passphrase and with the recovery key, with every login. The backup opens too |
| Browser fill | In a real Chromium with our extension: an extension that is not in the entry cannot start the helper; a request the user cancels in the app fills nothing; an approved request fills that login |
| **Remove** | None of the five registry keys, the manifest files or their folder is left. The next start of the app registers nothing |
| **Delete vault** | No vault and no backup is left |
| Uninstall | No vault, backup, manifest file, registry value or alias has come back. Only empty keys and folders may be there |

**Result of 31 December 2026:** passed, with version 1.40.1 and the changes for the next
version ([the run](https://github.com/Rj268/local-password/actions/runs/53026461481/job/164192175996)).
What the test printed, from the first save to the last uninstall:

```text
OK: saved 2 logins and 1 automatic backup, both encrypted.
OK: Set up browser fill registered: Google Chrome, Chromium, Brave, Microsoft Edge, Firefox.
OK: each of the five browsers got one entry, which names the helper's alias and allows only the published extension.
Uninstalled LocalPassword.Test_1.40.1.0_x64__zn6d001emw302
OK: the vault folder's file is still there after uninstalling.
OK: after uninstalling, the vault and its automatic backup are still there, unchanged.
OK: HKCU:\Software\Google\Chrome\NativeMessagingHosts\app.localpassword.browser is still there after uninstalling.
OK: HKCU:\Software\Chromium\NativeMessagingHosts\app.localpassword.browser is still there after uninstalling.
OK: HKCU:\Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\app.localpassword.browser is still there after uninstalling.
OK: HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\app.localpassword.browser is still there after uninstalling.
OK: HKCU:\Software\Mozilla\NativeMessagingHosts\app.localpassword.browser is still there after uninstalling.
OK: the browser fill helper's alias is gone after uninstalling.
Installed LocalPassword.Test_1.40.1.0_x64__zn6d001emw302 again
OK: the vault opened with the passphrase: every login is there.
OK: the vault opened with the recovery key: every login is there.
OK: the automatic backup opened too.
OK: an extension the app did not register cannot start the helper.
OK: a request refused in the app leaves the page empty, although the vault is unlocked.
OK: an approved request fills that login.
OK: the app asked for the passphrase, then for approval of each request: refused for https://localhost:8443, approved for https://localhost:8443.
OK: Remove took away: Google Chrome, Chromium, Brave, Microsoft Edge, Firefox.
OK: after Remove, the registry has no entry of ours for any of the five browsers, and their folder is gone.
OK: starting a program of the package that writes nothing made 6 of the 6 excluded browser places again, all empty.
OK: Delete vault erased the vault and its automatic backups. Left in the folder: .instance.lock, msix-probe.txt, preferences, saved.vault.lock, sync.json.
OK: the app started again after Remove and registered nothing.
OK: after Delete vault, there is no vault and no backup in C:\Users\runneradmin\AppData\Local\local-password.
Uninstalled LocalPassword.Test at 19:46:12 UTC
OK: Remove, Delete vault and then uninstalling leave no vault, backup, browser entry or helper. Empty keys and folders left: 6.
The Microsoft Store package keeps the vault through an uninstall, fills a login after approval, and removes every entry it registered.
```

`msix-probe.txt` is the test's own file. The other files left in the vault folder are lock
files and the app's settings, without any password.

For the fill, the test adds the ID of its own build of the extension to the entry, after
checking that the browser refuses it without that. The published extension is
built from the same source; the Web Store gives it the published ID.

## What the exception covers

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

Browsers find a native messaging helper by reading these registry keys and the manifest
file each one names. They cannot see a key or a file in the app's private storage, so
without the exception the browser extension cannot reach the app.

No browser helper is registered when the app is installed or started. The user chooses
**Settings → Browser fill → Set up browser fill**, and only browsers the user has run get
an entry.

### Manifest declarations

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

### Windows versions

The package supports **Windows 11 only** (`MinVersion="10.0.22000.0"`), on every version
of which Windows reads the lists above. Packages before 1.39.0 also supported Windows 10,
which ignores the lists, so they declared `desktop6:FileSystemWriteVirtualization` and
`desktop6:RegistryWriteVirtualization` as `disabled`; that lifted virtualization for the
whole of AppData and HKCU. Both declarations are gone. People on Windows 10 can use the
[ZIP on GitHub](https://github.com/Rj268/local-password/releases).

### What the app does not do

It does not write to HKEY_LOCAL_MACHINE, change system-wide settings, install a service
or a driver, ask for administrator rights, or change another application's data. The same
test writes from inside the package to another folder, another key, and another program's
name under Chrome's `NativeMessagingHosts`, and fails unless all of them stay private.
`tests/test_store_msix.py` compares the manifest with the paths the app's code uses.
