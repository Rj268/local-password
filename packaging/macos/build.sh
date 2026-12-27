#!/bin/bash
# Run on a Mac matching the desired architecture. Unsigned unless MACOS_SIGN_IDENTITY is set
# (release builds; see sign.sh and docs/CODE_SIGNING.md).
set -euo pipefail
if [ "$(uname -s)" != Darwin ]; then
  echo "A macOS host is required to build a working Mac app and DMG." >&2
  exit 1
fi
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
PYTHON=${PYTHON:-python3}
ARCH=$(uname -m)
case "$ARCH" in arm64|x86_64) ;; *) echo "Unsupported architecture: $ARCH" >&2; exit 1 ;; esac
VERSION=$($PYTHON -c 'import ast; t=ast.parse(open("password_app.py").read()); print(next(n.value.value for n in t.body if isinstance(n,ast.Assign) and any(isinstance(v,ast.Name) and v.id=="APP_VERSION" for v in n.targets)))')
OUT="$ROOT/dist/macos-$ARCH"
BUILD="$ROOT/build/macos"
mkdir -p "$OUT" "$BUILD"
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-15.0}"

# Generate only the Mac icon, with macOS's own tools. Do not regenerate Android or Windows assets.
ICONS="$BUILD/LocalPassword.iconset"
rm -rf "$ICONS"
mkdir "$ICONS"
for size in 16 32 128 256 512; do
  /usr/bin/sips -z "$size" "$size" packaging/branding/app-icon.png --out "$ICONS/icon_${size}x$size.png" > /dev/null
  /usr/bin/sips -z $((size * 2)) $((size * 2)) packaging/branding/app-icon.png --out "$ICONS/icon_${size}x$size@2x.png" > /dev/null
done
/usr/bin/iconutil --convert icns "$ICONS" --output "$BUILD/LocalPassword.icns"
# The licences of the Python runtime, Python packages and native libraries the app bundles.
if [ -n "${CONDA_PREFIX:-}" ]; then
  $PYTHON tools/third_party_notices.py "$BUILD/THIRD_PARTY_NOTICES.txt" --conda "$CONDA_PREFIX"
else
  $PYTHON tools/third_party_notices.py "$BUILD/THIRD_PARTY_NOTICES.txt" \
    --homebrew gtk+3 gobject-introspection cairo adwaita-icon-theme librsvg
fi
test -s "$BUILD/THIRD_PARTY_NOTICES.txt"
$PYTHON -m PyInstaller --noconfirm --clean --distpath "$OUT" --workpath "$BUILD/pyinstaller" packaging/macos/LocalPassword.spec
APP="$OUT/Local Password.app"
# The Safari extension goes inside the app (see packaging/macos/safari/build.sh), and so does
# the AutoFill extension for passkeys in Safari and other apps (packaging/macos/autofill/build.sh).
PYTHON="$PYTHON" bash packaging/macos/safari/build.sh "$APP"
PYTHON="$PYTHON" bash packaging/macos/autofill/build.sh "$APP"
# Moving logins to and from other password managers on macOS 26 (packaging/macos/transfer/build.sh).
bash packaging/macos/transfer/build.sh "$APP"
$PYTHON packaging/macos/verify_bundle.py "$APP" "$ARCH" "$OUT/bundle-verification.json"
# Release builds with the Developer ID certificate loaded (load_certificate.sh) are signed here.
if [ -n "${MACOS_SIGN_IDENTITY:-}" ]; then
  bash packaging/macos/sign.sh app "$APP"
fi

# On the hosted runners hdiutil sometimes answers "Resource temporarily unavailable" or
# "Resource busy" just after a disk image is made, and works when asked again.
hdiutil_retry() {
  local attempt
  for attempt in 1 2 3 4 5; do
    /usr/bin/hdiutil "$@" && return 0
    [ "$attempt" = 5 ] && return 1
    echo "hdiutil $1 failed (attempt $attempt); trying again in $((attempt * 5)) seconds."
    sleep $((attempt * 5))
  done
}

STAGE=$(mktemp -d "$BUILD/dmg-stage.XXXXXX")
MOUNT=$(mktemp -d "$BUILD/dmg-mount.XXXXXX")
TEST_HOME=$(mktemp -d "$BUILD/test-home.XXXXXX")
MOUNTED=0
cleanup() {
  if [ "$MOUNTED" = 1 ]; then /usr/bin/hdiutil detach "$MOUNT" -quiet || true; fi
}
trap cleanup EXIT
/usr/bin/ditto "$APP" "$STAGE/Local Password.app"
ln -s /Applications "$STAGE/Applications"
cp packaging/macos/README.md "$STAGE/Read Me.md"
cp LICENSE "$STAGE/LICENSE.txt"
cp "$BUILD/THIRD_PARTY_NOTICES.txt" "$STAGE/Third-party notices.txt"
DMG="$OUT/LocalPassword-$VERSION-macos${MACOSX_DEPLOYMENT_TARGET%%.*}-$ARCH.dmg"
hdiutil_retry create -volname "Local Password $VERSION" -srcfolder "$STAGE" -format UDZO -ov "$DMG"
if [ -n "${MACOS_SIGN_IDENTITY:-}" ]; then
  bash packaging/macos/sign.sh dmg "$DMG"
fi
hdiutil_retry verify "$DMG"
hdiutil_retry attach "$DMG" -readonly -nobrowse -mountpoint "$MOUNT"
MOUNTED=1
test -L "$MOUNT/Applications"

# Start the mounted, read-only application with no Homebrew environment and an
# empty home directory. This checks the actual distributed app, not source Python.
$PYTHON - "$MOUNT/Local Password.app/Contents/MacOS/LocalPassword" "$TEST_HOME" "$OUT/smoke-test.json" <<'PY'
import os
import subprocess
import sys
executable, home, report = sys.argv[1:]
environment = {k: v for k, v in os.environ.items() if k in ('TMPDIR', 'USER', 'LOGNAME', 'LANG')}
environment.update(HOME=home, PATH='/usr/bin:/bin:/usr/sbin:/sbin')
subprocess.run([executable, '--self-test', report], env=environment, check=True, timeout=90)
PY
# The bundled browser fill helper starts and answers, with the same bare environment.
env -i HOME="$TEST_HOME" PATH=/usr/bin:/bin:/usr/sbin:/sbin TMPDIR="${TMPDIR:-/tmp}" \
  $PYTHON "$ROOT/tools/check_browser_host.py" "$MOUNT/Local Password.app/Contents/MacOS/LocalPasswordBrowser"
/usr/bin/codesign --verify --deep --strict "$MOUNT/Local Password.app"
/usr/bin/hdiutil detach "$MOUNT" -quiet
MOUNTED=0
(cd "$OUT" && /usr/bin/shasum -a 256 "$(basename "$DMG")" > SHA256SUMS.txt)
echo "Verified DMG: $DMG"
