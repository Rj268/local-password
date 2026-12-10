# Package the built Windows app (dist\windows\LocalPassword, from build.sh) as an
# MSIX for the Microsoft Store. Needs the Windows SDK's makeappx.exe, which the
# GitHub Windows runners have.
#
#   -Identity store  the package uploaded to Partner Center, unsigned: the Store
#                    signs it. Needs the values in identity.json.
#   -Identity test   the same files under a test identity, which CI signs with a
#                    throwaway certificate, installs and uninstalls.
param(
    [ValidateSet("store", "test")]
    [string]$Identity = "test",
    [string]$Source = "dist\windows\LocalPassword",
    [string]$Out = "dist\windows\store"
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$root = (Resolve-Path (Join-Path $here "..\..\..")).Path
$Source = (Resolve-Path $Source).Path
if (-not (Test-Path -LiteralPath (Join-Path $Source "LocalPassword.exe"))) {
    throw "LocalPassword.exe is not in $Source. Run packaging/windows/build.sh first."
}
if (-not (Test-Path -LiteralPath (Join-Path $Source "LocalPasswordBrowser.exe"))) {
    throw "LocalPasswordBrowser.exe is not in $Source."
}

$ids = (Get-Content -Raw -LiteralPath (Join-Path $here "identity.json") | ConvertFrom-Json).$Identity
foreach ($field in "name", "publisher", "publisher_display_name") {
    if (-not $ids.$field) {
        throw "identity.json has no $Identity.$field yet. Copy it from Partner Center (Product identity)."
    }
}

# The Store needs four numbers, the last one 0.
$app = Get-Content -Raw -LiteralPath (Join-Path $root "password_app.py")
if ($app -notmatch '(?m)^APP_VERSION = "(\d+\.\d+\.\d+)"\r?$') {
    throw "APP_VERSION not found in password_app.py"
}
$appVersion = $Matches[1]
$version = "$appVersion.0"

$layout = Join-Path ([System.IO.Path]::GetTempPath()) "local-password-msix-$Identity"
if (Test-Path -LiteralPath $layout) {
    Remove-Item -LiteralPath $layout -Recurse -Force
}
New-Item -ItemType Directory -Path $layout | Out-Null
Copy-Item -LiteralPath $Source -Destination (Join-Path $layout "LocalPassword") -Recurse
# The ZIP's read-me is about installing the ZIP and SmartScreen; neither applies here.
Remove-Item -LiteralPath (Join-Path $layout "LocalPassword\Read-this.txt") -ErrorAction SilentlyContinue
Copy-Item -LiteralPath (Join-Path $here "Assets") -Destination (Join-Path $layout "Assets") -Recurse

function Escape-Xml([string]$text) { [System.Security.SecurityElement]::Escape($text) }
$manifest = Get-Content -Raw -LiteralPath (Join-Path $here "AppxManifest.xml.in")
$manifest = $manifest.Replace("@NAME@", (Escape-Xml $ids.name)).
    Replace("@PUBLISHER@", (Escape-Xml $ids.publisher)).
    Replace("@PUBLISHER_DISPLAY_NAME@", (Escape-Xml $ids.publisher_display_name)).
    Replace("@VERSION@", $version)
[System.IO.File]::WriteAllText((Join-Path $layout "AppxManifest.xml"), $manifest, (New-Object System.Text.UTF8Encoding $false))

$kits = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
$makeappx = Get-ChildItem -LiteralPath $kits -Recurse -Filter makeappx.exe -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -like "*\x64\*" } | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $makeappx) {
    throw "makeappx.exe was not found under $kits. Install the Windows SDK."
}

New-Item -ItemType Directory -Force -Path $Out | Out-Null
$suffix = if ($Identity -eq "test") { "-test" } else { "" }
$package = Join-Path (Resolve-Path $Out).Path "LocalPassword-$appVersion$suffix.msix"
& $makeappx.FullName pack /d $layout /p $package /o
if ($LASTEXITCODE -ne 0) {
    throw "makeappx failed with exit code $LASTEXITCODE"
}
Remove-Item -LiteralPath $layout -Recurse -Force
Write-Output "Built $package (version $version, identity $Identity)"
