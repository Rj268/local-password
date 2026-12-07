#!/bin/bash
# Build the Safari extension and put it inside the Mac app.
#
# Usage: packaging/macos/safari/build.sh "dist/macos-ARCH/Local Password.app"
#
# 1. Checks the extension's Swift bridge client against the real Python bridge.
# 2. When the Apple Team ID is known (APPLE_TEAM_ID, or packaging/macos/apple-team-id.txt),
#    builds Contents/PlugIns/LocalPasswordSafari.appex, names the shared app group in both
#    Info.plists, signs the extension and the app ad hoc, and checks that macOS accepts the
#    extension. Without the Team ID, it builds and checks a test copy with a made-up team
#    and leaves it out of the app.
#
# No signing secrets are used. Developer ID signing happens afterwards, in sign.sh.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
HERE="$ROOT/packaging/macos/safari"
APP=$1
PYTHON=${PYTHON:-python3}
BUILD="$ROOT/build/macos/safari"
INFO="$APP/Contents/Info.plist"
MINIMUM=${MACOSX_DEPLOYMENT_TARGET:-15.0}
SWIFT=(xcrun swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos$MINIMUM")
rm -rf "$BUILD"
mkdir -p "$BUILD"

"${SWIFT[@]}" -o "$BUILD/check" \
  "$HERE/BridgeClient.swift" "$HERE/SafariWebExtensionHandler.swift" "$HERE/check/main.swift"
"$PYTHON" "$ROOT/tools/check_safari_bridge.py" "$BUILD/check"

TEAM_ID=${APPLE_TEAM_ID:-}
if [ -z "$TEAM_ID" ] && [ -f "$ROOT/packaging/macos/apple-team-id.txt" ]; then
  TEAM_ID=$(tr -d '[:space:]' < "$ROOT/packaging/macos/apple-team-id.txt")
fi
VERSION=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$INFO")
APP_ID=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$INFO")
"$PYTHON" "$ROOT/extensions/build.py" --output "$BUILD/extensions" > /dev/null

# Build, sign (ad hoc) and check LocalPasswordSafari.appex at $1 for app group $2.
build_extension() {
  local appex=$1 group=$2
  rm -rf "$appex"
  mkdir -p "$appex/Contents/MacOS" "$appex/Contents/Resources"
  # An app extension has no main(): Foundation's NSExtensionMain starts it and loads the
  # class Info.plist names.
  "${SWIFT[@]}" -module-name LocalPasswordSafari -parse-as-library -application-extension \
    -Xlinker -application_extension -Xlinker -e -Xlinker _NSExtensionMain \
    -o "$appex/Contents/MacOS/LocalPasswordSafari" \
    "$HERE/BridgeClient.swift" "$HERE/SafariWebExtensionHandler.swift"
  cp -R "$BUILD/extensions/safari/." "$appex/Contents/Resources/"
  sed -e "s/@APP_ID@/$APP_ID/g" -e "s/@VERSION@/$VERSION/g" -e "s/@MINIMUM@/$MINIMUM/g" -e "s/@GROUP@/$group/g" \
    "$HERE/Info.plist" > "$appex/Contents/Info.plist"
  sed "s/@GROUP@/$group/g" "$HERE/Extension.entitlements" > "$BUILD/Extension.entitlements"
  /usr/bin/plutil -lint "$appex/Contents/Info.plist" "$BUILD/Extension.entitlements"
  /usr/bin/codesign --force --sign - --entitlements "$BUILD/Extension.entitlements" "$appex"
  /usr/bin/codesign --display --entitlements - "$appex" | grep -q "$group"
  # macOS must accept it as a Safari extension. Register it only long enough to ask.
  /usr/bin/pluginkit -a "$appex"
  local found
  found=$(/usr/bin/pluginkit -m -A -i "$APP_ID.safari" || true)
  /usr/bin/pluginkit -r "$appex" || true
  if ! grep -q "$APP_ID.safari" <<<"$found"; then
    echo "macOS did not register the Safari extension." >&2
    exit 1
  fi
}

if ! [[ "$TEAM_ID" =~ ^[A-Z0-9]{10}$ ]]; then
  # Still build and check the extension, with a made-up team, but leave it out of the app.
  build_extension "$BUILD/check-extension/LocalPasswordSafari.appex" "TESTTEAM00.app.localpassword"
  echo "No Apple Team ID yet, so this app has no Safari extension. A test copy built and registered."
  exit 0
fi
GROUP="$TEAM_ID.app.localpassword"
APPEX="$APP/Contents/PlugIns/LocalPasswordSafari.appex"
build_extension "$APPEX" "$GROUP"
# The app reads the group from its own Info.plist to know where Safari's requests arrive.
/usr/libexec/PlistBuddy -c "Delete :LocalPasswordAppGroup" "$INFO" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :LocalPasswordAppGroup string $GROUP" "$INFO"
/usr/bin/codesign --force --sign - "$APP"
/usr/bin/codesign --verify --deep --strict "$APP"
echo "Safari extension added: $APPEX ($GROUP)"
