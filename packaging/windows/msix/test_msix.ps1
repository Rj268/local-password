# CI check of the Microsoft Store package. Run as an administrator (the GitHub
# Windows runners are), after build.sh. It:
#   1. builds the package under the test identity and signs it with a throwaway
#      certificate, then installs it;
#   2. runs a small probe program from inside the package, through its own alias,
#      which writes files and registry keys where the vault and the browser fill
#      registration live, and elsewhere; checks the first are real and the
#      others stay private to the package;
#   3. starts the browser fill helper through its app execution alias;
#   4. uninstalls the package and checks the file and key are still there.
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
using System.IO;
using Microsoft.Win32;

static class Probe {
    static int Main() {
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        Directory.CreateDirectory(Path.Combine(local, "local-password"));
        File.WriteAllText(Path.Combine(local, "local-password", "msix-probe.txt"), "kept");
        File.WriteAllText(Path.Combine(local, "local-password-msix-probe-private.txt"), "private");
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\Google\Chrome\NativeMessagingHosts\msix.probe")) {
            key.SetValue("", "kept");
        }
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\LocalPasswordMsixProbe")) {
            key.SetValue("", "private");
        }
        Console.WriteLine("probe wrote its files and keys");
        return 0;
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
$keptKey = "HKCU:\Software\Google\Chrome\NativeMessagingHosts\msix.probe"
$privateKey = "HKCU:\Software\LocalPasswordMsixProbe"
# Leftovers from an earlier run would make the checks pass without the probe.
Remove-Item -LiteralPath $kept, $private -ErrorAction SilentlyContinue
Remove-Item -Path $keptKey, $privateKey -Recurse -ErrorAction SilentlyContinue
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
    if (Test-Path -LiteralPath $keptKey) {
        Write-Output "OK: a key written under Chrome's NativeMessagingHosts inside the package is in the real registry."
    } else {
        $failures += "A key written under NativeMessagingHosts inside the package is not in the real registry, so browsers would not find browser fill."
    }
    # Everything else stays private to the package where Windows reads the
    # Windows 11 lists; the Windows 10 fallback unvirtualizes all of AppData.
    if (Test-Path -LiteralPath $private) {
        Write-Output "::warning::Other AppData writes are not virtualized here (the Windows 10 fallback applies)."
    } elseif (Test-Path -LiteralPath (Join-Path $privateCopy "local-password-msix-probe-private.txt")) {
        Write-Output "OK: other AppData writes stay private to the package."
    } else {
        $failures += "The probe's private file is neither in AppData nor in the package's private copy."
    }
    if (Test-Path -LiteralPath $privateKey) {
        Write-Output "::warning::Other HKCU writes are not virtualized here (the Windows 10 fallback applies)."
    } else {
        Write-Output "OK: other HKCU writes stay private to the package."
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
if (Test-Path -LiteralPath $keptKey) {
    Write-Output "OK: the NativeMessagingHosts key is still there after uninstalling."
} else {
    $failures += "Uninstalling the package deleted the NativeMessagingHosts key."
}

Remove-Item -LiteralPath (Join-Path $env:LOCALAPPDATA "local-password\msix-probe.txt"), $private -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $probeDir -Recurse -ErrorAction SilentlyContinue
Remove-Item -Path $keptKey, $privateKey -Recurse -ErrorAction SilentlyContinue
Remove-Item -Path "Cert:\CurrentUser\My\$($cert.Thumbprint)", "Cert:\LocalMachine\TrustedPeople\$($cert.Thumbprint)" -ErrorAction SilentlyContinue

if ($failures.Count -gt 0) {
    $failures | ForEach-Object { Write-Output "::error::$_" }
    throw "$($failures.Count) Microsoft Store package check(s) failed."
}
Write-Output "The Microsoft Store package keeps the vault and browser fill outside the package and survives an uninstall."
