#!/bin/bash
# Sign the Mac app with the Developer ID certificate, then sign and notarize the disk image.
#
#   packaging/macos/sign.sh app "dist/macos-ARCH/Local Password.app"
#   packaging/macos/sign.sh dmg dist/macos-ARCH/LocalPassword-VERSION-....dmg
#
# build.sh calls it only when MACOS_SIGN_IDENTITY is set, which load_certificate.sh does on
# release builds. Notarizing needs the App Store Connect API key in NOTARY_KEY (the .p8 text),
# NOTARY_KEY_ID and NOTARY_ISSUER_ID. See docs/CODE_SIGNING.md for where each comes from.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
MODE=$1
TARGET=$2
IDENTITY=${MACOS_SIGN_IDENTITY:?MACOS_SIGN_IDENTITY is not set}
KEYCHAIN_ARGS=()
if [ -n "${MACOS_KEYCHAIN:-}" ]; then KEYCHAIN_ARGS=(--keychain "$MACOS_KEYCHAIN"); fi
SIGN=(/usr/bin/codesign --force --timestamp --options runtime --sign "$IDENTITY" "${KEYCHAIN_ARGS[@]}")

is_macho() {
  case "$(head -c 4 "$1" | xxd -p)" in
    feedface|cefaedfe|feedfacf|cffaedfe|cafebabe|bebafeca|cafebabf) return 0 ;;
    *) return 1 ;;
  esac
}

sign_app() {
  local app=$1 appex="$1/Contents/PlugIns/LocalPasswordSafari.appex" group entitlements
  entitlements=$(mktemp)
  group=$(/usr/libexec/PlistBuddy -c 'Print :LocalPasswordAppGroup' "$app/Contents/Info.plist" 2>/dev/null || true)
  if [ -n "$group" ]; then
    sed "s/@GROUP@/$group/g" "$ROOT/packaging/macos/LocalPassword.entitlements" > "$entitlements"
  else
    sed '/application-groups/,/<\/array>/d' "$ROOT/packaging/macos/LocalPassword.entitlements" > "$entitlements"
  fi
  /usr/bin/plutil -lint "$entitlements"
  # Inside out: every library and helper first, then the Safari extension with its own
  # sandbox entitlements, then the two programs and the app with the app's entitlements.
  while IFS= read -r -d '' file; do
    case "$file" in
      "$appex"/*|"$app/Contents/MacOS/LocalPassword"|"$app/Contents/MacOS/LocalPasswordBrowser") continue ;;
    esac
    if is_macho "$file"; then "${SIGN[@]}" "$file"; fi
  done < <(find "$app/Contents" -type f -print0)
  # Bundled frameworks (the Python runtime) are signed as bundles too, innermost first.
  while IFS= read -r -d '' framework; do
    "${SIGN[@]}" "$framework"
  done < <(find "$app/Contents" -type d -name '*.framework' -not -path "$appex/*" -print0 | sort -rz)
  if [ -d "$appex" ]; then
    local extension_entitlements
    extension_entitlements=$(mktemp)
    sed "s/@GROUP@/$group/g" "$ROOT/packaging/macos/safari/Extension.entitlements" > "$extension_entitlements"
    "${SIGN[@]}" --entitlements "$extension_entitlements" "$appex"
    rm -f "$extension_entitlements"
  fi
  "${SIGN[@]}" --entitlements "$entitlements" "$app/Contents/MacOS/LocalPasswordBrowser"
  "${SIGN[@]}" --entitlements "$entitlements" "$app/Contents/MacOS/LocalPassword"
  "${SIGN[@]}" --entitlements "$entitlements" "$app"
  rm -f "$entitlements"
  /usr/bin/codesign --verify --deep --strict --verbose=2 "$app"
}

notarize_dmg() {
  local dmg=$1 key
  /usr/bin/codesign --force --timestamp --sign "$IDENTITY" "${KEYCHAIN_ARGS[@]}" "$dmg"
  : "${NOTARY_KEY:?NOTARY_KEY is not set: a signed build must also be notarized}"
  : "${NOTARY_KEY_ID:?NOTARY_KEY_ID is not set}"
  : "${NOTARY_ISSUER_ID:?NOTARY_ISSUER_ID is not set}"
  key=$(mktemp -d)/AuthKey.p8
  printf '%s\n' "$NOTARY_KEY" > "$key"
  chmod 600 "$key"
  if ! /usr/bin/xcrun notarytool submit "$dmg" --key "$key" --key-id "$NOTARY_KEY_ID" \
      --issuer "$NOTARY_ISSUER_ID" --wait --timeout 45m --output-format json > "$dmg.notary.json"; then
    rm -f "$key"
    cat "$dmg.notary.json" >&2 || true
    exit 1
  fi
  rm -f "$key"
  if ! grep -q '"status" *: *"Accepted"' "$dmg.notary.json"; then
    cat "$dmg.notary.json" >&2
    echo "Apple did not accept the disk image. Run 'xcrun notarytool log' with the id above to see why." >&2
    exit 1
  fi
  /usr/bin/xcrun stapler staple "$dmg"
  /usr/bin/xcrun stapler validate "$dmg"
  /usr/sbin/spctl --assess --type open --context context:primary-signature --verbose=2 "$dmg"
  rm -f "$dmg.notary.json"
}

case "$MODE" in
  app) sign_app "$TARGET" ;;
  dmg) notarize_dmg "$TARGET" ;;
  *) echo "usage: sign.sh app APP | sign.sh dmg DMG" >&2; exit 2 ;;
esac
