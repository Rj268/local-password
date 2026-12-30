# Install the built ZIP the way people do, check what Windows then lists, let the installed app
# save a vault and open it again, and remove it.
# For CI: it replaces and removes a Local Password that is already installed.
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if ((Get-Content -Raw -LiteralPath (Join-Path $root "password_app.py")) -notmatch '(?m)^APP_VERSION = "(\d+\.\d+\.\d+)"\r?$') {
    throw "APP_VERSION not found in password_app.py"
}
$version = $Matches[1]
$folder = Join-Path ([System.IO.Path]::GetTempPath()) "local-password install check"
if (Test-Path -LiteralPath $folder) { Remove-Item -LiteralPath $folder -Recurse -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $root "dist\windows\LocalPassword-windows.zip"), $folder)

$dest = Join-Path $env:LOCALAPPDATA "Programs\Local Password"
$startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Local Password.lnk"
$desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "Local Password.lnk"
$reg = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\LocalPassword"
$kept = Join-Path $env:LOCALAPPDATA "local-password\install-check.txt"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $kept) | Out-Null
Set-Content -LiteralPath $kept -Value "kept"

# Wait up to two minutes for [$Test], then stop with [$Problem].
function Wait-Until([scriptblock]$Test, [string]$Problem) {
    for ($i = 0; $i -lt 240; $i++) {
        if (& $Test) { return }
        Start-Sleep -Milliseconds 500
    }
    throw $Problem
}

# What a double click on "Install Local Password" starts.
$installer = Start-Process -FilePath (Join-Path $folder "Install Local Password.cmd") -PassThru -NoNewWindow
Wait-Until { $installer.HasExited } "The installer did not finish."
$entry = Get-ItemProperty -LiteralPath $reg
if ($entry.DisplayVersion -ne $version) {
    throw "Windows lists version '$($entry.DisplayVersion)' instead of $version."
}
Write-Output "OK: Windows lists $($entry.DisplayName) $($entry.DisplayVersion)."
foreach ($path in (Join-Path $dest "LocalPassword.exe"), $startMenu, $desktop) {
    if (-not (Test-Path -LiteralPath $path)) { throw "$path is missing after the install." }
}
Wait-Until { Get-Process -Name LocalPassword -ErrorAction SilentlyContinue } "The app did not start after the install."
Write-Output "OK: the app is in the Start menu and on the desktop, and it opened."

# The app's self-test (packaging/windows/main.py) keeps its vault in a temporary folder.
# The program has no console, so it leaves a report, and a log of how far it came.
$report = Join-Path $folder "self-test.json"
$vault = Join-Path $env:LOCALAPPDATA "local-password\saved.vault"
$before = Get-Item -LiteralPath $vault -ErrorAction SilentlyContinue
$check = Start-Process -FilePath (Join-Path $dest "LocalPassword.exe") -ArgumentList "--self-test", "`"$report`"" -PassThru
$null = $check.Handle  # Without it, PowerShell forgets the exit code.
try {
    Wait-Until { $check.HasExited } "The self-test did not finish."
    $said = if (Test-Path -LiteralPath $report) { Get-Content -Raw -LiteralPath $report } else { "no report" }
    if ($check.ExitCode -ne 0) { throw "The self-test ended with exit code $($check.ExitCode): $said" }
    $result = $said | ConvertFrom-Json
    if ($result.result -ne "passed" -or $result.version -ne $version) { throw "The self-test did not pass: $said" }
} catch {
    Get-Content -LiteralPath "$report.log" -ErrorAction SilentlyContinue
    throw
} finally {
    if (-not $check.HasExited) { Stop-Process -Id $check.Id -Force }
}
$after = Get-Item -LiteralPath $vault -ErrorAction SilentlyContinue
if ($before.LastWriteTimeUtc -ne $after.LastWriteTimeUtc) { throw "The self-test touched the real vault." }
Write-Output "OK: the installed app saved a vault and opened it again ($($result.checks -join ', '))."

# What Settings, Apps, Uninstall runs.
cmd.exe /c $entry.UninstallString
Wait-Until { -not (Test-Path -LiteralPath $dest) } "$dest is still there after the uninstall."
foreach ($path in $startMenu, $desktop, $reg) {
    if (Test-Path -LiteralPath $path) { throw "$path is still there after the uninstall." }
}
if (-not (Test-Path -LiteralPath $kept)) { throw "The uninstall removed files from the vault folder." }
Remove-Item -LiteralPath $kept
Remove-Item -LiteralPath $folder -Recurse -Force
Write-Output "OK: the uninstall removed the app and left the vault folder alone."
