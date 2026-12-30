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
#   6. uninstalls the package and checks the vault's file and the other entries
#      are still there, and that the helper they name is not.
param(
    [string]$Source = "dist\windows\LocalPassword",
    [string]$Out = "dist\windows\store",
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$root = (Resolve-Path (Join-Path $here "..\..\..")).Path
$ids = (Get-Content -Raw -LiteralPath (Join-Path $here "identity.json") | ConvertFrom-Json).test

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
        if (args.Length == 1 && args[0] == "self-test") {
            return SelfTest();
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
} finally {
    Remove-AppxPackage -Package $installed.PackageFullName
    Write-Output "Uninstalled $($installed.PackageFullName)"
}

if (Test-Path -LiteralPath $kept) {
    Write-Output "OK: the vault folder's file is still there after uninstalling."
} else {
    $failures += "Uninstalling the package deleted %LOCALAPPDATA%\local-password\msix-probe.txt; a vault there would be lost."
}
foreach ($key in ($keptKeys | Where-Object { $_ -ne $removedKey })) {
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

Remove-Item -LiteralPath $kept, $keptManifest, $private -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $probeDir -Recurse -ErrorAction SilentlyContinue
Remove-Item -Path ($keptKeys + $privateKeys) -Recurse -ErrorAction SilentlyContinue
Remove-Item -Path "Cert:\CurrentUser\My\$($cert.Thumbprint)", "Cert:\LocalMachine\TrustedPeople\$($cert.Thumbprint)" -ErrorAction SilentlyContinue

if ($failures.Count -gt 0) {
    $failures | ForEach-Object { Write-Output "::error::$_" }
    throw "$($failures.Count) Microsoft Store package check(s) failed."
}
Write-Output "The Microsoft Store package keeps the vault and browser fill outside the package and survives an uninstall."
