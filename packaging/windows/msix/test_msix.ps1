# CI check of the Microsoft Store package. Run as an administrator (the GitHub
# Windows runners are), after build.sh. It:
#   1. builds the package under the test identity and signs it with a throwaway
#      certificate, then installs it;
#   2. runs a small probe program from inside the package, through its own alias,
#      which writes files and registry keys where the vault and the browser fill
#      registration live, and elsewhere, another program's browser entry included;
#      checks the first are real and all the others stay private to the package;
#   3. has the probe remove one browser's entry, as Settings > Browser fill >
#      Remove does, and checks it is gone from the real registry;
#   4. has the probe start the app's self-test, which saves a vault and opens it again;
#   5. starts the browser fill helper through its app execution alias;
#   6. has the app itself (../store_check.py) save a vault where people's vaults
#      are, and set up browser fill with its own button;
#   7. uninstalls the package: the vault, its automatic backup and the entries
#      are still there, unchanged, and the helper the entries name is not;
#   8. installs it again: the same vault opens with the passphrase and with the
#      recovery key, and so does the backup;
#   9. fills a login from the app into a page in a real Chromium, through the
#      extension and the registered helper (extensions/e2e/store.test.cjs):
#      refused for an extension that is not registered, refused in the app, approved;
#  10. presses Remove under Browser fill and Delete vault in the app, and checks
#      nothing of either is left, before and after the last uninstall.
# It makes and deletes a vault in the real place, so it stops if one is there.
param(
    [string]$Source = "dist\windows\LocalPassword",
    [string]$Out = "dist\windows\store",
    [string]$Python = "python"
)
# Before the first run: python extensions/build.py, npm ci --prefix extensions/e2e --ignore-scripts,
# and npx --prefix extensions/e2e playwright install chromium.

$ErrorActionPreference = "Stop"
# Set by the MSYS2 step in CI; the app's Python writes paths differently with it, and people do not have it.
$env:MSYSTEM = $null
$here = $PSScriptRoot
$root = (Resolve-Path (Join-Path $here "..\..\..")).Path
$ids = (Get-Content -Raw -LiteralPath (Join-Path $here "identity.json") | ConvertFrom-Json).test

$vaultFolder = Join-Path $env:LOCALAPPDATA "local-password"
$vault = Join-Path $vaultFolder "saved.vault"
if (Test-Path -LiteralPath $vault) {
    throw "There is a vault at $vault. This test makes and deletes one there, so it does not run."
}

# The probe runs as a real process of the package, with its virtualization rules.
# (Invoke-CommandInDesktopPackage only approximates that, so it is not used.)
$probeDir = Join-Path ([System.IO.Path]::GetTempPath()) "local-password-msix-probe"
New-Item -ItemType Directory -Force -Path $probeDir | Out-Null
$probeSource = Join-Path $probeDir "probe.cs"
$probeExe = Join-Path $probeDir "msix-probe.exe"
@'
using System;
using System.Diagnostics;
using System.IO;
using Microsoft.Win32;

static class Probe {
    static readonly string[] Browsers = {
        @"Google\Chrome", "Chromium", @"BraveSoftware\Brave-Browser", @"Microsoft\Edge", "Mozilla"
    };

    static int Main(string[] args) {
        if (args.Length == 1 && args[0] == "remove") {
            Registry.CurrentUser.DeleteSubKey(@"Software\Microsoft\Edge\NativeMessagingHosts\app.localpassword.browser");
            Console.WriteLine("probe removed Edge's entry");
            return 0;
        }
        if (args.Length == 1 && args[0] == "nothing") {
            return 0;
        }
        if (args.Length == 1 && args[0] == "self-test") {
            return SelfTest();
        }
        if (args.Length == 2 && args[0] == "check") {
            return Check(args[1]);
        }
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        Directory.CreateDirectory(Path.Combine(local, "local-password"));
        File.WriteAllText(Path.Combine(local, "local-password", "msix-probe.txt"), "kept");
        Directory.CreateDirectory(Path.Combine(local, "LocalPasswordBrowser", "msix-probe"));
        File.WriteAllText(Path.Combine(local, "LocalPasswordBrowser", "msix-probe", "msix-probe.txt"), "kept");
        File.WriteAllText(Path.Combine(local, "local-password-msix-probe-private.txt"), "private");
        foreach (string browser in Browsers) {
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\" + browser + @"\NativeMessagingHosts\app.localpassword.browser")) {
                key.SetValue("", "kept");
            }
        }
        // Another program's entry beside ours: the package must not be able to touch the real one.
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\Google\Chrome\NativeMessagingHosts\msix.probe.other")) {
            key.SetValue("", "private");
        }
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\LocalPasswordMsixProbe")) {
            key.SetValue("", "private");
        }
        Console.WriteLine("probe wrote its files and keys");
        return 0;
    }

    // The app beside this program (packaging/windows/main.py). It inherits the package's rules, and
    // only a process of the package sees the report if Windows keeps the temporary folder private.
    static int SelfTest() {
        string report = Path.Combine(Path.GetTempPath(), "local-password-msix-self-test.json");
        File.Delete(report);
        ProcessStartInfo start = new ProcessStartInfo(
            Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "LocalPassword.exe"), "--self-test \"" + report + "\"");
        start.UseShellExecute = false;
        using (Process app = Process.Start(start)) {
            bool ended = app.WaitForExit(120000);
            if (!ended) {
                app.Kill();
                app.WaitForExit();
            }
            string said = File.Exists(report) ? File.ReadAllText(report) : "no report";
            if (ended && app.ExitCode == 0 && said.Contains("\"result\": \"passed\"")) {
                Console.WriteLine("the app saved a vault and opened it again");
                return 0;
            }
            Console.WriteLine((ended ? "exit code " + app.ExitCode : "not finished after two minutes") + ": " + said);
            if (File.Exists(report + ".log")) {
                Console.WriteLine(File.ReadAllText(report + ".log"));
            }
            return 1;
        }
    }

    // One step of packaging/windows/store_check.py, run by the app with its own window and buttons.
    static int Check(string step) {
        string report = Path.Combine(Path.GetTempPath(), "local-password-msix-check-" + step + ".txt");
        File.Delete(report);
        ProcessStartInfo start = new ProcessStartInfo(
            Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "LocalPassword.exe"),
            "--package-check " + step + " \"" + report + "\"");
        start.UseShellExecute = false;
        using (Process app = Process.Start(start)) {
            bool ended = app.WaitForExit(260000);
            if (!ended) {
                app.Kill();
                app.WaitForExit();
            }
            if (File.Exists(report + ".log")) {
                Console.WriteLine(File.ReadAllText(report + ".log").Trim());
            }
            if (ended && app.ExitCode == 0) {
                return 0;
            }
            Console.WriteLine(ended ? "exit code " + app.ExitCode : "not finished in time");
            if (File.Exists(report)) {
                Console.WriteLine(File.ReadAllText(report));
            }
            return 1;
        }
    }
}
'@ | Set-Content -LiteralPath $probeSource -Encoding UTF8
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $csc /nologo /target:exe "/out:$probeExe" $probeSource
if ($LASTEXITCODE -ne 0) { throw "Compiling the probe failed with exit code $LASTEXITCODE" }

$built = & (Join-Path $here "build_msix.ps1") -Identity test -Source $Source -Out $Out -Probe $probeExe
Write-Output $built
$package = Get-ChildItem -LiteralPath $Out -Filter "*-test.msix" | Select-Object -First 1
if (-not $package) { throw "No test package was built." }

# A throwaway certificate whose subject is the test publisher.
$cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $ids.publisher `
    -CertStoreLocation Cert:\CurrentUser\My -NotAfter (Get-Date).AddDays(1) `
    -TextExtension @("2.5.29.19={text}")
$kits = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
$signtool = Get-ChildItem -LiteralPath $kits -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -like "*\x64\*" } | Sort-Object FullName -Descending | Select-Object -First 1
& $signtool.FullName sign /fd SHA256 /sha1 $cert.Thumbprint /s My $package.FullName
if ($LASTEXITCODE -ne 0) { throw "signtool failed with exit code $LASTEXITCODE" }
$cer = Join-Path ([System.IO.Path]::GetTempPath()) "local-password-test.cer"
Export-Certificate -Cert $cert -FilePath $cer | Out-Null
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null

Add-AppxPackage -Path $package.FullName
$installed = Get-AppxPackage -Name $ids.name
if (-not $installed) { throw "The package did not install." }
Write-Output "Installed $($installed.PackageFullName)"

$kept = Join-Path $env:LOCALAPPDATA "local-password\msix-probe.txt"
$private = Join-Path $env:LOCALAPPDATA "local-password-msix-probe-private.txt"
$keptManifest = Join-Path $env:LOCALAPPDATA "LocalPasswordBrowser\msix-probe\msix-probe.txt"
$browsers = "Google\Chrome", "Chromium", "BraveSoftware\Brave-Browser", "Microsoft\Edge", "Mozilla"
$keptKeys = $browsers | ForEach-Object { "HKCU:\Software\$_\NativeMessagingHosts\app.localpassword.browser" }
$removedKey = "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\app.localpassword.browser"
$privateKeys = "HKCU:\Software\LocalPasswordMsixProbe", "HKCU:\Software\Google\Chrome\NativeMessagingHosts\msix.probe.other"
# Leftovers from an earlier run would make the checks pass without the probe.
Remove-Item -LiteralPath $kept, $keptManifest, $private -ErrorAction SilentlyContinue
Remove-Item -Path ($keptKeys + $privateKeys) -Recurse -ErrorAction SilentlyContinue
# A new user has no NativeMessagingHosts key at all for most browsers: say what this run starts from.
foreach ($browser in $browsers) {
    Write-Output "Before: $browser has a NativeMessagingHosts key: $(Test-Path -LiteralPath "HKCU:\Software\$browser\NativeMessagingHosts")"
}
$manifestFolder = Join-Path $env:LOCALAPPDATA "LocalPasswordBrowser"
$manifestNames = @{ chrome = $keptKeys[0]; chromium = $keptKeys[1]; brave = $keptKeys[2]; edge = $keptKeys[3]; firefox = $keptKeys[4] }
$profiles = @("Google\Chrome\User Data", "Chromium\User Data", "BraveSoftware\Brave-Browser\User Data", "Microsoft\Edge\User Data" |
    ForEach-Object { Join-Path $env:LOCALAPPDATA $_ }) + (Join-Path $env:APPDATA "Mozilla\Firefox")
$madeProfiles = @()

function Invoke-AppStep([string]$step) {
    $said = & $probeAlias check $step
    if ($LASTEXITCODE -ne 0) { throw "The app's check '$step' failed: $($said -join "`n")" }
    $said | ForEach-Object { Write-Output "OK: $_." }
}

# Everything our browser entries hold: the values in the five keys, and what is in the folder of the files they name.
function Get-BrowserEntries {
    foreach ($key in $keptKeys | Where-Object { Test-Path -LiteralPath $_ }) {
        $item = Get-Item -LiteralPath $key
        $item.GetValueNames() | ForEach-Object { "$key\$_ = '$($item.GetValue($_))'" }
        $item.GetSubKeyNames() | ForEach-Object { "$key\$_" }
    }
    if (Test-Path -LiteralPath $manifestFolder) {
        Get-ChildItem -LiteralPath $manifestFolder -Recurse | ForEach-Object { $_.FullName }
    }
}

# Which of the five keys and their folder exist at all, empty or not.
function Get-BrowserPlaces {
    @($keptKeys) + $manifestFolder | Where-Object { Test-Path -LiteralPath $_ }
}

# Every vault and backup in the vault folder, with its SHA-256.
function Get-VaultFiles {
    (Get-ChildItem -LiteralPath $vaultFolder -Recurse -File -Filter *.vault -ErrorAction SilentlyContinue |
        Sort-Object FullName | ForEach-Object { "$($_.FullName) $((Get-FileHash -LiteralPath $_.FullName).Hash)" }) -join "`n"
}

$failures = @()
try {
    $probeAlias = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\LocalPasswordMsixProbe.exe"
    if (-not (Test-Path -LiteralPath $probeAlias)) {
        throw "The probe's app execution alias $probeAlias is missing."
    }
    $said = & $probeAlias
    if ($LASTEXITCODE -ne 0) { throw "The probe exited with $LASTEXITCODE" }
    Write-Output "Probe: $said"
    # Where Windows keeps the package's private copy of AppData.
    $privateCopy = Join-Path $env:LOCALAPPDATA "Packages\$($installed.PackageFamilyName)\LocalCache\Local"

    if (Test-Path -LiteralPath $kept) {
        Write-Output "OK: a file written inside the package's vault folder is in the real %LOCALAPPDATA%\local-password."
    } else {
        $failures += "A file written to %LOCALAPPDATA%\local-password inside the package is not in the real folder, so the vault would be hidden and deleted on uninstall."
    }
    if (Test-Path -LiteralPath $keptManifest) {
        Write-Output "OK: a file written inside the package's browser fill folder is in the real %LOCALAPPDATA%\LocalPasswordBrowser."
    } else {
        $failures += "A file written to %LOCALAPPDATA%\LocalPasswordBrowser inside the package is not in the real folder, so browsers would not find browser fill."
    }
    foreach ($key in $keptKeys) {
        if (Test-Path -LiteralPath $key) {
            Write-Output "OK: $key, written inside the package, is in the real registry."
        } else {
            $failures += "$key, written inside the package, is not in the real registry, so that browser would not find browser fill."
        }
    }
    # Everything else must stay private to the package.
    if (Test-Path -LiteralPath $private) {
        $failures += "A file elsewhere in AppData was written to the real folder: the package has more access than it declares."
    } elseif (Test-Path -LiteralPath (Join-Path $privateCopy "local-password-msix-probe-private.txt")) {
        Write-Output "OK: other AppData writes stay private to the package."
    } else {
        $failures += "The probe's private file is neither in AppData nor in the package's private copy."
    }
    foreach ($key in $privateKeys) {
        if (Test-Path -LiteralPath $key) {
            $failures += "$key was written to the real registry: the package has more access than it declares."
        } else {
            Write-Output "OK: $key, written inside the package, stays private to it."
        }
    }

    # Settings > Browser fill > Remove, from inside the package.
    $said = & $probeAlias remove
    if ($LASTEXITCODE -ne 0) { throw "The probe's remove exited with $LASTEXITCODE" }
    if (Test-Path -LiteralPath $removedKey) {
        $failures += "$removedKey is still in the real registry after the package deleted it."
    } else {
        Write-Output "OK: $removedKey is gone from the real registry after the package deleted it."
    }

    # The app itself, with the package's rules: it saves a vault and opens it again.
    $said = (& $probeAlias self-test) -join "`n"
    if ($LASTEXITCODE -eq 0) {
        Write-Output "OK: inside the package, $said."
    } else {
        $failures += "The app's self-test did not pass inside the package: $said"
    }

    # Browsers start the helper through its alias.
    $alias = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\LocalPasswordBrowser.exe"
    if (-not (Test-Path -LiteralPath $alias)) {
        $failures += "The app execution alias $alias is missing."
    } else {
        & $Python (Join-Path $root "tools\check_browser_host.py") $alias
        if ($LASTEXITCODE -ne 0) {
            $failures += "The browser fill helper did not answer through its alias."
        } else {
            Write-Output "OK: the browser fill helper answers through its alias."
        }
    }

    # From here the app does everything itself, so the probe's entries go first.
    Remove-Item -LiteralPath $keptManifest, (Split-Path $keptManifest) -ErrorAction SilentlyContinue
    Remove-Item -Path $keptKeys -Recurse -ErrorAction SilentlyContinue
    foreach ($folder in $profiles) {
        # The app sets up the browsers that have run for this account.
        if (-not (Test-Path -LiteralPath $folder)) {
            New-Item -ItemType Directory -Force -Path $folder | Out-Null
            $madeProfiles += $folder
        }
    }

    Invoke-AppStep save
    if (-not (Test-Path -LiteralPath $vault)) { throw "The app's vault is not in the real $vaultFolder." }
    $backups = @(Get-ChildItem -LiteralPath (Join-Path $vaultFolder "backups") -Filter *.vault)
    if ($backups.Count -eq 0) { throw "The app's automatic backup is not in the real $vaultFolder." }
    $sealed = Get-VaultFiles
    Invoke-AppStep browsers-on
    foreach ($name in $manifestNames.Keys) {
        $manifest = Join-Path $manifestFolder "$name\app.localpassword.browser.json"
        $registered = (Get-Item -LiteralPath $manifestNames[$name]).GetValue("")
        if ($registered -ne $manifest) { throw "$($manifestNames[$name]) names $registered, not $manifest." }
        $data = Get-Content -Raw -LiteralPath $manifest | ConvertFrom-Json
        $allowed = @($data.allowed_origins) + @($data.allowed_extensions) | Where-Object { $_ }
        $expected = if ($name -eq "firefox") { "browser@localpassword.app" } else { "chrome-extension://dmadlnapjlnlelfkemhlpomgnifffjkl/" }
        if ($data.path -ne $alias) { throw "$manifest starts $($data.path), not $alias." }
        if (($allowed -join " ") -ne $expected) { throw "$manifest allows $allowed, not only $expected." }
    }
    Write-Output "OK: each of the five browsers got one entry, which names the helper's alias and allows only the published extension."

    Remove-AppxPackage -Package $installed.PackageFullName
    Write-Output "Uninstalled $($installed.PackageFullName)"
    if (Test-Path -LiteralPath $kept) {
        Write-Output "OK: the vault folder's file is still there after uninstalling."
    } else {
        $failures += "Uninstalling the package deleted %LOCALAPPDATA%\local-password\msix-probe.txt; a vault there would be lost."
    }
    if ((Get-VaultFiles) -eq $sealed) {
        Write-Output "OK: after uninstalling, the vault and its automatic backup are still there, unchanged."
    } else {
        throw "Uninstalling the package changed or deleted the vault or its backup."
    }
    foreach ($key in $keptKeys) {
        if (Test-Path -LiteralPath $key) {
            Write-Output "OK: $key is still there after uninstalling."
        } else {
            $failures += "Uninstalling the package deleted $key."
        }
    }
    # What is left names a program Windows has removed, so a browser starts nothing.
    if (Test-Path -LiteralPath $alias) {
        $failures += "The browser fill helper's alias $alias is still there after uninstalling."
    } else {
        Write-Output "OK: the browser fill helper's alias is gone after uninstalling."
    }

    Add-AppxPackage -Path $package.FullName
    $installed = Get-AppxPackage -Name $ids.name
    if (-not $installed) { throw "The package did not install again." }
    Write-Output "Installed $($installed.PackageFullName) again"
    Invoke-AppStep reopen
    if ((Get-VaultFiles) -ne $sealed) { throw "Opening the vault after installing again changed it." }

    # A page, the extension, the registered helper and the app, with nothing replaced.
    $site = New-SelfSignedCertificate -DnsName localhost -CertStoreLocation Cert:\CurrentUser\My -NotAfter (Get-Date).AddDays(1)
    $env:STORE_PFX = Join-Path $probeDir "localhost.pfx"
    Export-PfxCertificate -Cert $site -FilePath $env:STORE_PFX -CryptoAlgorithmOption AES256_SHA256 `
        -Password (ConvertTo-SecureString test -AsPlainText -Force) | Out-Null
    Remove-Item -Path "Cert:\CurrentUser\My\$($site.Thumbprint)"
    $env:STORE_READY = Join-Path $vaultFolder ".browser-bridge.key"
    $env:STORE_APP = ConvertTo-Json -Compress @("cmd.exe", "/d", "/c", $probeAlias, "check", "serve")
    # The test browser reads Chrome's or Chromium's entry, depending on its version.
    $env:STORE_MANIFESTS = ConvertTo-Json -Compress @("chrome", "chromium" | ForEach-Object {
        Join-Path $manifestFolder "$_\app.localpassword.browser.json" })
    & node --test --test-reporter=spec (Join-Path $root "extensions\e2e\store.test.cjs")
    if ($LASTEXITCODE -ne 0) { throw "Browser fill with the installed package failed." }

    Invoke-AppStep browsers-off
    $left = @(Get-BrowserEntries) + @(Get-BrowserPlaces)
    if ($left.Count -gt 0) { throw "Remove left behind: $($left -join ', ')" }
    Write-Output "OK: after Remove, the registry has no entry of ours for any of the five browsers, and their folder is gone."
    # Windows makes the places the manifest excludes, empty, whenever a program of the package starts.
    & $probeAlias nothing
    $made = @(Get-BrowserPlaces)
    $left = @(Get-BrowserEntries)
    if ($LASTEXITCODE -ne 0 -or $left.Count -gt 0) { throw "A program that writes nothing left: $($left -join ', ')" }
    Write-Output "OK: starting a program of the package that writes nothing made $($made.Count) of the 6 excluded browser places again, all empty."
    Invoke-AppStep delete
    if (Get-VaultFiles) { throw "Delete vault left behind: $(Get-VaultFiles)" }
    $left = @(Get-BrowserEntries)
    if ($left.Count -gt 0) { throw "After Remove, the next start of the app brought back: $($left -join ', ')" }
    Write-Output "OK: the app started again after Remove and registered nothing."
    Write-Output "OK: after Delete vault, there is no vault and no backup in $vaultFolder."
} catch {
    $failures += "$_"
} finally {
    Get-AppxPackage -Name $ids.name | Remove-AppxPackage
    Write-Output "Uninstalled $($ids.name) at $((Get-Date).ToUniversalTime().ToString('HH:mm:ss')) UTC"
    if ($madeProfiles) { Remove-Item -LiteralPath $madeProfiles -Recurse -Force -ErrorAction SilentlyContinue }
}
if ($failures.Count -eq 0) {
    $left = @(Get-BrowserEntries) + @($alias | Where-Object { Test-Path -LiteralPath $_ })
    if ((Get-VaultFiles) -or $left.Count -gt 0) {
        $failures += "After Remove, Delete vault and uninstalling, this is left: $(Get-VaultFiles) $($left -join ', ')"
    } else {
        Write-Output "OK: Remove, Delete vault and then uninstalling leave no vault, backup, browser entry or helper. Empty keys and folders left: $(@(Get-BrowserPlaces).Count)."
    }
}

Remove-Item -LiteralPath $kept, $keptManifest, $private -ErrorAction SilentlyContinue
if ($failures.Count -gt 0) {
    # No vault was there at the start, so these are this test's own.
    Remove-Item -LiteralPath $vault, (Join-Path $vaultFolder "backups"), $manifestFolder -Recurse -ErrorAction SilentlyContinue
}
Remove-Item -LiteralPath $probeDir -Recurse -ErrorAction SilentlyContinue
Remove-Item -Path ($keptKeys + $privateKeys) -Recurse -ErrorAction SilentlyContinue
Remove-Item -Path "Cert:\CurrentUser\My\$($cert.Thumbprint)", "Cert:\LocalMachine\TrustedPeople\$($cert.Thumbprint)" -ErrorAction SilentlyContinue

if ($failures.Count -gt 0) {
    $failures | ForEach-Object { Write-Output "::error::$_" }
    throw "$($failures.Count) Microsoft Store package check(s) failed."
}
Write-Output "The Microsoft Store package keeps the vault through an uninstall, fills a login after approval, and removes every entry it registered."
