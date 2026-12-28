#!/bin/bash
# Build dist/appimage/LocalPassword-VERSION-x86_64.AppImage, which runs on most
# Linux distributions from the one it was built on onward. CI builds it on
# Ubuntu 22.04; see packaging/appimage/README.md. No signing secrets are used.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
PYTHON=${PYTHON:-python3}
if [ "$(uname -s)-$(uname -m)" != Linux-x86_64 ]; then
  echo "Build the AppImage on x86_64 Linux." >&2
  exit 1
fi
for tool in mksquashfs xvfb-run dpkg-query; do
  command -v "$tool" > /dev/null || { echo "$tool is missing; see packaging/appimage/README.md." >&2; exit 1; }
done
VERSION=$($PYTHON -c 'import ast; t=ast.parse(open("password_app.py").read()); print(next(n.value.value for n in t.body if isinstance(n,ast.Assign) and any(isinstance(v,ast.Name) and v.id=="APP_VERSION" for v in n.targets)))')
OUT="$ROOT/dist/appimage"
BUILD="$ROOT/build/appimage"
IMAGE="$OUT/LocalPassword-$VERSION-x86_64.AppImage"
# The AppImage runtime: the small program at the front of the file that mounts
# the image and starts AppRun. Pinned by hash; no other download is run.
RUNTIME_URL=https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64
RUNTIME_SHA256=2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d
rm -rf "$BUILD" "$OUT"
mkdir -p "$BUILD" "$OUT"
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || date +%s)}

curl --fail --silent --show-error --location --retry 3 --output "$BUILD/runtime" "$RUNTIME_URL"
echo "$RUNTIME_SHA256  $BUILD/runtime" | sha256sum --check --quiet

$PYTHON -m PyInstaller --noconfirm --clean --distpath "$BUILD/dist" --workpath "$BUILD/pyinstaller" \
  packaging/appimage/LocalPassword.spec
BUNDLE="$BUILD/dist/LocalPassword"
# The licences of the Python runtime, the Python packages, and the Ubuntu
# packages every bundled library and theme came from.
$PYTHON tools/third_party_notices.py "$BUNDLE/_internal/THIRD_PARTY_NOTICES.txt" \
  --debian-bundle "$BUNDLE" --debian adwaita-icon-theme libgtk-3-common hicolor-icon-theme
test -s "$BUNDLE/_internal/THIRD_PARTY_NOTICES.txt"

APPDIR="$BUILD/AppDir"
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -a "$BUNDLE" "$APPDIR/usr/lib/local-password"
install -m 755 packaging/appimage/AppRun "$APPDIR/AppRun"
sed -e "s/^Exec=.*/Exec=LocalPassword %u/" packaging/local-password.desktop > "$APPDIR/local-password.desktop"
echo "X-AppImage-Version=$VERSION" >> "$APPDIR/local-password.desktop"
cp "$APPDIR/local-password.desktop" "$APPDIR/usr/share/applications/"
cp packaging/windows/local-password.png "$APPDIR/local-password.png"
cp packaging/windows/local-password.png "$APPDIR/usr/share/icons/hicolor/256x256/apps/"
cp packaging/windows/local-password.png "$APPDIR/.DirIcon"
cp LICENSE "$APPDIR/LICENSE.txt"

mksquashfs "$APPDIR" "$BUILD/image.squashfs" -root-owned -noappend -no-xattrs -comp zstd -quiet
cat "$BUILD/runtime" "$BUILD/image.squashfs" > "$IMAGE"
chmod 755 "$IMAGE"

# Start the built AppImage with an empty home, no desktop session and a
# minimal environment, as a fresh user would. FUSE is often missing on build
# machines and in containers, so let the runtime unpack instead of mounting.
TEST_HOME=$(mktemp -d "$BUILD/test-home.XXXXXX")
env -i HOME="$TEST_HOME" PATH=/usr/bin:/bin LANG=C.UTF-8 APPIMAGE_EXTRACT_AND_RUN=1 TMPDIR="$BUILD" \
  xvfb-run -a "$IMAGE" --self-test "$OUT/smoke-test.json"
grep -q '"result": "passed"' "$OUT/smoke-test.json"
# The browser fill helper inside the image starts and answers.
env -i HOME="$TEST_HOME" PATH=/usr/bin:/bin APPIMAGE_EXTRACT_AND_RUN=1 TMPDIR="$BUILD" \
  $PYTHON tools/check_browser_host.py "$IMAGE" --browser-host
(cd "$OUT" && sha256sum "$(basename "$IMAGE")" > SHA256SUMS.txt)
echo "Built and checked $IMAGE"
