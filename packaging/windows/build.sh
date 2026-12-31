#!/bin/bash
# Build LocalPassword.exe on a Windows computer, inside the MSYS2 UCRT64 shell.
# This script cannot run on Linux. GTK's Windows libraries come from MSYS2.
set -eu

if [ "${MSYSTEM:-}" != "UCRT64" ]; then
  echo "Open the MSYS2 UCRT64 shell on Windows, then run this script." >&2
  echo "Install MSYS2 from https://www.msys2.org/ if that shell is not there." >&2
  echo "Then install the build tools:" >&2
  echo "  pacman -S --needed \\" >&2
  echo "    mingw-w64-ucrt-x86_64-gtk3 \\" >&2
  echo "    mingw-w64-ucrt-x86_64-python \\" >&2
  echo "    mingw-w64-ucrt-x86_64-python-gobject \\" >&2
  echo "    mingw-w64-ucrt-x86_64-python-cryptography \\" >&2
  echo "    mingw-w64-ucrt-x86_64-python-pillow \\" >&2
  echo "    mingw-w64-ucrt-x86_64-pyinstaller \\" >&2
  echo "    mingw-w64-ucrt-x86_64-librsvg" >&2
  exit 1
fi

ROOT=$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)
# PyInstaller is a Windows program. An MSYS path such as /c/Users, once it
# sits in a --add-data argument that contains ";", is left unconverted and
# Windows then reads it as C:/c/Users. cygpath -m yields C:/Users/...
WINROOT=$(cygpath -m "$ROOT")
PREFIX="${MINGW_PREFIX:-/ucrt64}"
DEST="$ROOT/dist/windows/LocalPassword"
VERSION=$(sed -n 's/^APP_VERSION = "\([0-9.]*\)".*/\1/p' "$ROOT/password_app.py")
if [ -z "$VERSION" ]; then
  echo "APP_VERSION not found in password_app.py" >&2
  exit 1
fi

missing=0
for tool in python pyinstaller gdk-pixbuf-query-loaders glib-compile-schemas; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "Missing $tool." >&2
    missing=1
  fi
done
if [ "$missing" -ne 0 ]; then
  echo "From the UCRT64 shell, install:" >&2
  echo "  pacman -S --needed mingw-w64-ucrt-x86_64-gtk3 mingw-w64-ucrt-x86_64-python mingw-w64-ucrt-x86_64-python-gobject mingw-w64-ucrt-x86_64-python-cryptography mingw-w64-ucrt-x86_64-python-pillow mingw-w64-ucrt-x86_64-pyinstaller mingw-w64-ucrt-x86_64-librsvg" >&2
  exit 1
fi

# Refresh icon assets for the exe, shortcuts, and window. Pillow is only needed
# to regenerate them; committed .ico/.png files are enough for a normal build.
ICO="$ROOT/packaging/windows/local-password.ico"
PNG="$ROOT/packaging/windows/local-password.png"
if python -c "from PIL import Image" >/dev/null 2>&1; then
  python "$ROOT/packaging/windows/make_icon.py"
elif [ -f "$ICO" ] && [ -f "$PNG" ]; then
  echo "Pillow not installed; using existing packaging/windows/local-password.ico" >&2
  echo "To regenerate icons later: pacman -S --needed mingw-w64-ucrt-x86_64-python-pillow" >&2
else
  echo "Missing Pillow and no prebuilt icon files." >&2
  echo "From the UCRT64 shell, install:" >&2
  echo "  pacman -S --needed mingw-w64-ucrt-x86_64-python-pillow" >&2
  echo "Then re-run this script." >&2
  exit 1
fi

# Keep MSYS from rewriting the Windows paths in this command line.
MSYS2_ARG_CONV_EXCL='*' python -m PyInstaller --noconfirm --windowed --onedir --name LocalPassword \
  --distpath "$WINROOT/dist/windows" \
  --workpath "$WINROOT/build/windows" \
  --specpath "$WINROOT/build/windows" \
  --runtime-hook "$WINROOT/packaging/windows/pyi_rth_gtk.py" \
  --paths "$WINROOT" \
  --paths "$WINROOT/packaging/macos" \
  --hidden-import launcher \
  --hidden-import password_app \
  --hidden-import random_password_generator \
  --hidden-import vault_sync \
  --hidden-import folder_sync \
  --hidden-import wifi_sync_protocol \
  --hidden-import wifi_sync \
  --hidden-import wifi_discovery \
  --hidden-import wifi_join \
  --hidden-import vault_model \
  --hidden-import vault_store \
  --hidden-import preferences \
  --hidden-import vault_entries \
  --hidden-import generation \
  --hidden-import ui_common \
  --hidden-import page_generator \
  --hidden-import page_dashboard \
  --hidden-import page_vault \
  --hidden-import page_settings \
  --hidden-import page_sync \
  --hidden-import page_codes \
  --hidden-import qr_reader \
  --hidden-import setup_links \
  --hidden-import vault_health \
  --hidden-import breach_check \
  --hidden-import update_check \
  --hidden-import crash_log \
  --hidden-import activity_log \
  --hidden-import vault_checkup \
  --hidden-import store_package \
  --hidden-import store_check \
  --hidden-import totp \
  --hidden-import sign_in \
  --hidden-import website_codes \
  --hidden-import recovery_words \
  --hidden-import passkeys \
  --hidden-import passkey_signing \
  --hidden-import passkey_sites \
  --hidden-import passkey_requests \
  --hidden-import browser_bridge \
  --hidden-import macos_objc \
  --hidden-import system_logins \
  --hidden-import app_transfer \
  --hidden-import credential_exchange \
  --hidden-import desktop_biometrics \
  --hidden-import system_lock \
  --hidden-import browser_native \
  --hidden-import browser_setup \
  --hidden-import i18n \
  --hidden-import theme \
  --add-data "$WINROOT/eff_large_wordlist.txt;." \
  --add-data "$WINROOT/eff_large_wordlist.LICENSE.txt;." \
  --add-data "$WINROOT/common_words.txt;." \
  --add-data "$WINROOT/common_words.LICENSE.txt;." \
  --add-data "$WINROOT/public_suffixes.txt;." \
  --add-data "$WINROOT/public_suffixes.LICENSE.txt;." \
  --add-data "$WINROOT/locale;locale" \
  --add-data "$WINROOT/PRIVACY.md;." \
  --add-data "$WINROOT/SECURITY.md;." \
  --add-data "$WINROOT/USER_GUIDE.md;." \
  --add-data "$WINROOT/LICENSE;." \
  --icon "$WINROOT/packaging/windows/local-password.ico" \
  --add-data "$WINROOT/packaging/windows/local-password.png;." \
  --add-data "$WINROOT/packaging/windows/scrub_icons.py;." \
  "$WINROOT/packaging/windows/main.py"

# The browser fill helper: a console program the browser starts. It sits next to
# LocalPassword.exe and shares its _internal folder, so Settings → Browser fill finds it.
python "$WINROOT/extensions/build_native_host.py"
HOST="$ROOT/dist/browser-host/LocalPasswordBrowser"
cp "$HOST/LocalPasswordBrowser.exe" "$DEST/LocalPasswordBrowser.exe"
cp -an "$HOST/_internal/." "$DEST/_internal/"

mkdir -p \
  "$DEST/lib/girepository-1.0" \
  "$DEST/lib/gdk-pixbuf-2.0/2.10.0" \
  "$DEST/share/glib-2.0/schemas" \
  "$DEST/etc/fonts"
if [ ! -f "$PREFIX/lib/gdk-pixbuf-2.0/2.10.0/loaders/pixbufloader_svg.dll" ]; then
  echo "Missing the SVG icon loader. From the UCRT64 shell, install:" >&2
  echo "  pacman -S --needed mingw-w64-ucrt-x86_64-librsvg" >&2
  exit 1
fi
cp -a "$PREFIX/bin/"*.dll "$DEST/"
# PyInstaller searches _internal for DLLs. The SVG loader also needs those
# libraries beside itself, under both filenames Windows asks for.
mkdir -p "$DEST/_internal" "$DEST/lib/gdk-pixbuf-2.0/2.10.0/loaders"
cp -a "$PREFIX/bin/"*.dll "$DEST/_internal/"
cp -a "$PREFIX/lib/girepository-1.0/." "$DEST/lib/girepository-1.0/"
cp -a "$PREFIX/lib/gdk-pixbuf-2.0/2.10.0/." "$DEST/lib/gdk-pixbuf-2.0/2.10.0/"
cp -a "$PREFIX/share/glib-2.0/schemas/." "$DEST/share/glib-2.0/schemas/"
glib-compile-schemas "$DEST/share/glib-2.0/schemas"
loaders="$DEST/lib/gdk-pixbuf-2.0/2.10.0/loaders"
cp -a "$loaders/pixbufloader_svg.dll" "$loaders/libpixbufloader_svg.dll"
cp -a "$PREFIX/bin/"*.dll "$loaders/"
gdk-pixbuf-query-loaders > "$DEST/lib/gdk-pixbuf-2.0/2.10.0/loaders.cache"
cp "$ROOT/packaging/windows/fonts.conf" "$DEST/etc/fonts/fonts.conf"

# Adwaita symbolic icons are SVG. The Windows SVG loader aborts GTK when it
# cannot open, including on the fallback image-missing icon. Keep the PNG icons.
# cygpath -m so Windows Python sees C:/Users/... even when MSYS leaves
# arguments that start with /c/ unconverted.
WINDEST=$(cygpath -m "$DEST")
WINBIN=$(cygpath -m "$PREFIX/bin")
python "$WINROOT/packaging/windows/scrub_icons.py" "$WINDEST" "$WINBIN"
cp "$ROOT/packaging/windows/SHARE.txt" "$DEST/Read-this.txt"
# The licences of the Python runtime, Python packages and MSYS2 libraries bundled above.
mkdir -p "$ROOT/build/windows"
pacman -Qi > "$ROOT/build/windows/pacman-info.txt"
python "$WINROOT/tools/third_party_notices.py" "$WINDEST/THIRD_PARTY_NOTICES.txt" \
  --msys2 "$(cygpath -m "$PREFIX")" --pacman-info "$WINROOT/build/windows/pacman-info.txt"
test -s "$DEST/THIRD_PARTY_NOTICES.txt"
cp "$ROOT/packaging/windows/local-password.ico" "$DEST/local-password.ico"
cp "$ROOT/packaging/windows/local-password.png" "$DEST/local-password.png"
# Settings, Apps in Windows shows the version the installer writes.
sed "s/@VERSION@/$VERSION/" "$ROOT/packaging/windows/install.ps1" > "$ROOT/dist/windows/install.ps1"
cp "$ROOT/packaging/windows/Install Local Password.cmd" "$ROOT/dist/windows/Install Local Password.cmd"

# The exe needs the libraries beside it. The zip is the file other people download.
python - "$WINDEST" "$WINROOT/dist/windows/LocalPassword-windows.zip" "$WINROOT/dist/windows" << 'PY'
import sys
import zipfile
from pathlib import Path

folder = Path(sys.argv[1])
archive_path = Path(sys.argv[2])
bundle = Path(sys.argv[3])
exe = folder / "LocalPassword.exe"
if not exe.is_file():
    raise SystemExit(f"Missing {exe}")
if archive_path.exists():
    archive_path.unlink()
with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
    for name in ("install.ps1", "Install Local Password.cmd"):
        path = bundle / name
        if path.is_file():
            archive.write(path, name)
    for path in folder.rglob("*"):
        if path.is_file():
            archive.write(path, "LocalPassword/" + path.relative_to(folder).as_posix())
print(f"Shareable zip: {archive_path}")
PY

echo "Built $DEST/LocalPassword.exe"
echo "Install it into the Start menu with: powershell.exe -NoProfile -ExecutionPolicy Bypass -File dist/windows/install.ps1 -Source dist/windows/LocalPassword"
echo "Other people unzip dist/windows/LocalPassword-windows.zip and double-click Install Local Password."
echo "The saved vault will be in %LOCALAPPDATA%\\local-password\\saved.vault"
