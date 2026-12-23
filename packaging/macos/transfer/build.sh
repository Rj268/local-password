#!/bin/bash
# Build the part of the Mac app that moves logins and passkeys to and from other password
# managers with Apple's credential exchange, and put it inside the app.
#
#   packaging/macos/transfer/build.sh "dist/macos-ARCH/Local Password.app"
#   packaging/macos/transfer/build.sh --bundle DIRECTORY   # only the bundle, for checks
#
# The exchange exists from macOS 26 on. This part is built for macOS 26 and says so in its own
# Info.plist; app_transfer.py loads it only there, so the app still runs on older Macs. It needs
# the macOS 26 SDK (Xcode 26 or later), which this script looks for when an older Xcode is
# selected. The rest of the app keeps being built with the selected one.
#
# No signing secrets are used here; sign.sh signs it with the rest of the app.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
HERE="$ROOT/packaging/macos/transfer"
KIT="$ROOT/ios/LocalPasswordKit/Sources/LocalPasswordKit"
MINIMUM=26.0
NAME=LocalPasswordTransfer

if [ "$1" = --bundle ]; then
  APP=
  OUT=$2/$NAME.bundle
  VERSION=0
  APP_ID=app.localpassword.desktop
else
  APP=$1
  OUT=$APP/Contents/PlugIns/$NAME.bundle
  VERSION=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist")
  APP_ID=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist")
fi

# The app's own settings (an older minimum macOS, conda's SDK) are not for this part.
unset MACOSX_DEPLOYMENT_TARGET SDKROOT
sdk() { xcrun --sdk macosx --show-sdk-version; }
if [ "$(sdk | cut -d. -f1)" -lt "${MINIMUM%%.*}" ]; then
  # Released versions only: betas are named Xcode_26_beta.app and the like.
  xcode=$(find /Applications -maxdepth 1 -name 'Xcode_*.app' | grep -E '/Xcode_[0-9]+(\.[0-9]+)*\.app$' | sort -V | tail -1 || true)
  if [ -n "$xcode" ]; then export DEVELOPER_DIR="$xcode/Contents/Developer"; fi
  if [ "$(sdk | cut -d. -f1)" -lt "${MINIMUM%%.*}" ]; then
    echo "Moving logins between password managers needs the macOS 26 SDK: install Xcode 26 or later." >&2
    exit 1
  fi
fi
echo "Building $NAME with the macOS $(sdk) SDK."

rm -rf "$OUT"
mkdir -p "$OUT/Contents/MacOS"
# The iPhone app's vault code, so both use the same conversion. Only the functions
# app_transfer.py calls are exported, and what they do not use is left out.
xcrun --sdk macosx swiftc -O -whole-module-optimization -swift-version 5 \
  -target "$(uname -m)-apple-macos$MINIMUM" -module-name "$NAME" -parse-as-library \
  -emit-library -Xlinker -install_name -Xlinker "@rpath/$NAME" \
  -Xlinker -exported_symbol -Xlinker '_lp_transfer_*' -Xlinker -dead_strip \
  -o "$OUT/Contents/MacOS/$NAME" "$KIT"/*.swift "$HERE/Transfer.swift" "$HERE/Resources.swift"
sed -e "s/@APP_ID@/$APP_ID/g" -e "s/@VERSION@/$VERSION/g" -e "s/@MINIMUM@/$MINIMUM/g" \
  "$HERE/Info.plist" > "$OUT/Contents/Info.plist"
/usr/bin/plutil -lint "$OUT/Contents/Info.plist"
for function in listen receive choose send forget; do
  # Into a variable first: with pipefail, grep -q stopping early would fail the build.
  symbols=$(xcrun nm -gU "$OUT/Contents/MacOS/$NAME")
  if ! grep -q "_lp_transfer_$function\$" <<<"$symbols"; then
    echo "$NAME does not export lp_transfer_$function." >&2
    exit 1
  fi
done
/usr/bin/codesign --force --sign - "$OUT"
if [ -n "$APP" ]; then
  /usr/bin/codesign --force --sign - "$APP"
  /usr/bin/codesign --verify --deep --strict "$APP"
fi
