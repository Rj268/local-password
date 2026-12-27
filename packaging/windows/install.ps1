# Install Local Password into the Start menu and onto the desktop.
param(
    [string]$Source = ""
)

$ErrorActionPreference = "Stop"
# build.sh writes the app's version here.
$version = "@VERSION@"

if (-not $Source) {
    $Source = Join-Path $PSScriptRoot "LocalPassword"
}
# Relative paths like dist\windows\LocalPassword must be absolute before we walk parents.
if (-not [System.IO.Path]::IsPathRooted($Source)) {
    $Source = Join-Path (Get-Location).Path $Source
}
$Source = [System.IO.Path]::GetFullPath($Source)

$sourceExe = Join-Path $Source "LocalPassword.exe"
if (-not (Test-Path -LiteralPath $sourceExe)) {
    Write-Error "LocalPassword.exe was not found in $Source"
}

Get-Process -Name LocalPassword -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 400

$dest = Join-Path $env:LOCALAPPDATA "Programs\Local Password"
if (Test-Path -LiteralPath $dest) {
    Remove-Item -LiteralPath $dest -Recurse -Force
}
Copy-Item -LiteralPath $Source -Destination $dest -Recurse -Force

$exe = Join-Path $dest "LocalPassword.exe"
$icon = Join-Path $dest "local-password.ico"
# Prefer the ico shipped in the build folder, then walk up for the repo packaging copy.
$iconCandidates = New-Object System.Collections.Generic.List[string]
$iconCandidates.Add((Join-Path $Source "local-password.ico"))
$walk = $Source
for ($i = 0; $i -lt 6; $i++) {
    $parent = Split-Path -Parent $walk
    if (-not $parent -or $parent -eq $walk) {
        break
    }
    $walk = $parent
    $iconCandidates.Add((Join-Path $walk "local-password.ico"))
    $iconCandidates.Add((Join-Path $walk "packaging\windows\local-password.ico"))
}
foreach ($candidate in $iconCandidates) {
    if ($candidate -and (Test-Path -LiteralPath $candidate)) {
        Copy-Item -LiteralPath $candidate -Destination $icon -Force
        break
    }
}
$iconLocation = if (Test-Path -LiteralPath $icon) { $icon } else { "$exe,0" }

$uninstall = @'
param([switch]$Stage2)
$ErrorActionPreference = "SilentlyContinue"
$dest = Join-Path $env:LOCALAPPDATA "Programs\Local Password"
if (-not $Stage2) {
    $copy = Join-Path $env:TEMP "uninstall-local-password.ps1"
    Copy-Item -LiteralPath $PSCommandPath -Destination $copy -Force
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $copy, "-Stage2")
    exit 0
}
Start-Sleep -Seconds 1
Remove-Item -LiteralPath (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Local Password.lnk") -Force
$desktop = [Environment]::GetFolderPath("Desktop")
Remove-Item -LiteralPath (Join-Path $desktop "Local Password.lnk") -Force
Remove-Item -LiteralPath "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\LocalPassword" -Recurse -Force
$links = "HKCU:\Software\Classes\otpauth"
if ((Get-ItemProperty -LiteralPath "$links\shell\open\command").'(default)' -like "*Programs\Local Password\LocalPassword.exe*") {
    Remove-Item -LiteralPath $links -Recurse -Force
}
Remove-Item -LiteralPath "HKCU:\Software\Classes\LocalPassword.SetupLink" -Recurse -Force
Remove-ItemProperty -LiteralPath "HKCU:\Software\RegisteredApplications" -Name "Local Password" -Force
Remove-Item -LiteralPath "HKCU:\Software\LocalPassword" -Recurse -Force
Get-Process -Name LocalPassword -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 400
if (Test-Path -LiteralPath $dest) {
    Remove-Item -LiteralPath $dest -Recurse -Force
}
'@
$uninstallPath = Join-Path $dest "uninstall.ps1"
Set-Content -LiteralPath $uninstallPath -Value $uninstall -Encoding UTF8

$wsh = New-Object -ComObject WScript.Shell
function New-AppShortcut([string]$Path) {
    $shortcut = $wsh.CreateShortcut($Path)
    $shortcut.TargetPath = $exe
    $shortcut.WorkingDirectory = $dest
    $shortcut.WindowStyle = 1
    $shortcut.Description = "Local Password"
    $shortcut.IconLocation = $iconLocation
    $shortcut.Save()
}

$startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Local Password.lnk"
$desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "Local Password.lnk"
New-AppShortcut $startMenu
New-AppShortcut $desktop

$reg = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\LocalPassword"
New-Item -Path $reg -Force | Out-Null
$sizeKb = [int]((Get-ChildItem -LiteralPath $dest -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1KB)
Set-ItemProperty -LiteralPath $reg -Name DisplayName -Value "Local Password"
Set-ItemProperty -LiteralPath $reg -Name DisplayIcon -Value $iconLocation
Set-ItemProperty -LiteralPath $reg -Name Publisher -Value "Local Password"
if ($version -match '^\d') {
    Set-ItemProperty -LiteralPath $reg -Name DisplayVersion -Value $version
}
Set-ItemProperty -LiteralPath $reg -Name InstallLocation -Value $dest
Set-ItemProperty -LiteralPath $reg -Name UninstallString -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$uninstallPath`""
Set-ItemProperty -LiteralPath $reg -Name EstimatedSize -Value $sizeKb -Type DWord
Set-ItemProperty -LiteralPath $reg -Name NoModify -Value 1 -Type DWord
Set-ItemProperty -LiteralPath $reg -Name NoRepair -Value 1 -Type DWord

# Websites' set-up links for two-factor sign-in (otpauth://...). Windows then offers Local Password
# for them, also under Settings, Default apps. Another app that has the links already keeps them.
function Set-LinkClass([string]$Path) {
    New-Item -Path "$Path\shell\open\command" -Force | Out-Null
    Set-Item -LiteralPath $Path -Value "URL:Two-factor sign-in set-up link"
    Set-ItemProperty -LiteralPath $Path -Name "URL Protocol" -Value ""
    Set-Item -LiteralPath "$Path\shell\open\command" -Value "`"$exe`" `"%1`""
}
Set-LinkClass "HKCU:\Software\Classes\LocalPassword.SetupLink"
if (-not (Test-Path -LiteralPath "HKCU:\Software\Classes\otpauth")) {
    Set-LinkClass "HKCU:\Software\Classes\otpauth"
}
$capabilities = "HKCU:\Software\LocalPassword\Capabilities"
New-Item -Path "$capabilities\URLAssociations" -Force | Out-Null
Set-ItemProperty -LiteralPath $capabilities -Name ApplicationName -Value "Local Password"
Set-ItemProperty -LiteralPath $capabilities -Name ApplicationDescription -Value "An offline password manager"
Set-ItemProperty -LiteralPath $capabilities -Name ApplicationIcon -Value $iconLocation
Set-ItemProperty -LiteralPath "$capabilities\URLAssociations" -Name otpauth -Value "LocalPassword.SetupLink"
if (-not (Test-Path -LiteralPath "HKCU:\Software\RegisteredApplications")) {
    New-Item -Path "HKCU:\Software\RegisteredApplications" -Force | Out-Null
}
Set-ItemProperty -LiteralPath "HKCU:\Software\RegisteredApplications" -Name "Local Password" -Value "Software\LocalPassword\Capabilities"

Write-Host "Local Password is installed."
Write-Host "Open it from the Start menu, or from the desktop icon."
Start-Process -FilePath $exe
