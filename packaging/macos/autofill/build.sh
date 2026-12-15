#!/bin/bash
# Build the AutoFill extension (passkeys and passwords in Safari and other Mac apps) and put it
# inside the Mac app.
#
# Usage: packaging/macos/autofill/build.sh "dist/macos-ARCH/Local Password.app"
#
# 1. Checks the extension's Swift bridge code against the real Python bridge.
# 2. When the Apple Team ID is known (APPLE_TEAM_ID, or packaging/macos/apple-team-id.txt),
#    builds Contents/PlugIns/LocalPasswordAutoFill.appex, signs it ad hoc without the
#    restricted AutoFill entitlement, and checks that macOS registers it as a credential
#    provider. sign.sh later signs it with that entitlement and its provisioning profile, or
#    takes it out of the app when there is no profile. Without the Team ID, it builds and
#    checks a test copy with a made-up team and leaves it out of the app.
#
# No signing secrets are used here.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
HERE="$ROOT/packaging/macos/autofill"
SHARED="$ROOT/packaging/macos/safari/BridgeClient.swift"
APP=$1
PYTHON=${PYTHON:-python3}
BUILD="$ROOT/build/macos/autofill"
INFO="$APP/Contents/Info.plist"
# Passkeys from other password managers need macOS 14. Older Macs ignore the extension.
MINIMUM=14.0
SWIFT=(xcrun swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos$MINIMUM")
SOURCES=("$SHARED" "$HERE/SystemRequests.swift" "$HERE/Texts.swift")
rm -rf "$BUILD"
mkdir -p "$BUILD"

"${SWIFT[@]}" -o "$BUILD/check" "${SOURCES[@]}" "$HERE/check/main.swift"
"$PYTHON" "$ROOT/tools/check_autofill_bridge.py" "$BUILD/check"

TEAM_ID=${APPLE_TEAM_ID:-}
if [ -z "$TEAM_ID" ] && [ -f "$ROOT/packaging/macos/apple-team-id.txt" ]; then
  TEAM_ID=$(tr -d '[:space:]' < "$ROOT/packaging/macos/apple-team-id.txt")
fi
VERSION=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$INFO")
APP_ID=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$INFO")

# Build, sign (ad hoc) and check LocalPasswordAutoFill.appex at $1 for app group $2.
build_extension() {
  local appex=$1 group=$2
  rm -rf "$appex"
  mkdir -p "$appex/Contents/MacOS"
  # An app extension has no main(): Foundation's NSExtensionMain starts it and loads the
  # class Info.plist names.
  "${SWIFT[@]}" -module-name LocalPasswordAutoFill -parse-as-library -application-extension \
    -Xlinker -application_extension -Xlinker -e -Xlinker _NSExtensionMain \
    -o "$appex/Contents/MacOS/LocalPasswordAutoFill" \
    "${SOURCES[@]}" "$HERE/CredentialProviderViewController.swift"
  sed -e "s/@APP_ID@/$APP_ID/g" -e "s/@VERSION@/$VERSION/g" -e "s/@MINIMUM@/$MINIMUM/g" -e "s/@GROUP@/$group/g" \
    "$HERE/Info.plist" > "$appex/Contents/Info.plist"
  # Ad hoc: the sandbox and the app group only. The restricted AutoFill entitlement needs the
  # provisioning profile, which only sign.sh adds.
  /usr/bin/python3 - "$HERE/AutoFill.entitlements" "$BUILD/AdHoc.entitlements" "$group" <<'PY'
import plistlib, sys
with open(sys.argv[1], "rb") as stream:
    entitlements = plistlib.load(stream)
keep = {"com.apple.security.app-sandbox": True, "com.apple.security.application-groups": [sys.argv[3]]}
assert set(keep) <= set(entitlements)
with open(sys.argv[2], "wb") as stream:
    plistlib.dump(keep, stream)
PY
  /usr/bin/plutil -lint "$appex/Contents/Info.plist" "$HERE/AutoFill.entitlements" "$BUILD/AdHoc.entitlements"
  /usr/bin/codesign --force --sign - --entitlements "$BUILD/AdHoc.entitlements" "$appex"
  /usr/bin/codesign --display --entitlements - "$appex" | grep -q "$group"
  # macOS must accept it as a credential provider. Register it only long enough to ask.
  /usr/bin/pluginkit -a "$appex"
  local found
  found=$(/usr/bin/pluginkit -m -A -p com.apple.authentication-services-credential-provider-ui -i "$APP_ID.autofill" || true)
  /usr/bin/pluginkit -r "$appex" || true
  if ! grep -q "$APP_ID.autofill" <<<"$found"; then
    echo "macOS did not register the AutoFill extension." >&2
    exit 1
  fi
}

if ! [[ "$TEAM_ID" =~ ^[A-Z0-9]{10}$ ]]; then
  build_extension "$BUILD/check-extension/LocalPasswordAutoFill.appex" "TESTTEAM00.app.localpassword"
  echo "No Apple Team ID yet, so this app has no AutoFill extension. A test copy built and registered."
  exit 0
fi
GROUP="$TEAM_ID.app.localpassword"
APPEX="$APP/Contents/PlugIns/LocalPasswordAutoFill.appex"
build_extension "$APPEX" "$GROUP"
# The app listens in the app group folder when it carries this extension or the Safari one;
# safari/build.sh writes the same LocalPasswordAppGroup key.
/usr/libexec/PlistBuddy -c "Delete :LocalPasswordAppGroup" "$INFO" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :LocalPasswordAppGroup string $GROUP" "$INFO"
/usr/bin/codesign --force --sign - "$APP"
/usr/bin/codesign --verify --deep --strict "$APP"
