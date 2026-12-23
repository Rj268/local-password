#!/bin/bash
# Sign the Mac app with the Developer ID certificate, then sign and notarize the disk image.
#
#   packaging/macos/sign.sh app "dist/macos-ARCH/Local Password.app"
#   packaging/macos/sign.sh dmg dist/macos-ARCH/LocalPassword-VERSION-....dmg
#
# build.sh calls it only when MACOS_SIGN_IDENTITY is set, which load_certificate.sh does on
# release builds. Notarizing needs the App Store Connect API key in NOTARY_KEY (the .p8 text),
# NOTARY_KEY_ID and NOTARY_ISSUER_ID. See docs/CODE_SIGNING.md for where each comes from.
#
# The AutoFill extension needs two Developer ID provisioning profiles, base64 in
# MACOS_AUTOFILL_PROFILE (for the extension) and MACOS_APP_PROFILE (for the app that holds it):
# macOS accepts the AutoFill entitlement only with a profile, and System Settings lists the
# extension only when the containing app has that entitlement too, as on iPhone. Without both
# the extension is taken out of the app, and with LOCALPASSWORD_REQUIRE_AUTOFILL=1 (tag builds)
# the build stops instead.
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

# Write the provisioning profile held, base64, in the variable named $1 into bundle $2, and check
# that it is for bundle ID $3 of team $4 and allows AutoFill. Returns non-zero when the variable
# is empty; stops the build when the profile is for something else.
# Since macOS 15 a signed app's app group claim must be allowed by its provisioning profile
# (App Groups on the App ID): otherwise macOS keeps the app out of the group folder, and the
# AutoFill extension cannot reach the app. Prints what the profile allows; true when it
# allows [group] itself or the team's wildcard.
profile_allows_group() {
  local decoded=$1 group=$2 team=$3 allowed
  allowed=$(/usr/libexec/PlistBuddy -c 'Print :Entitlements:com.apple.security.application-groups' "$decoded" 2>/dev/null |
    sed -e '1d' -e '$d' -e 's/^[[:space:]]*//' || true)
  echo "  App groups in this profile: ${allowed:-none}" >&2
  printf '%s\n' "$allowed" | grep -Fxq -e "$group" -e "$team.*"
}

embed_profile() {
  local variable=$1 bundle=$2 app_id=$3 team=$4 profile decoded
  [ -n "${!variable:-}" ] || return 1
  profile="$bundle/Contents/embedded.provisionprofile"
  printf '%s' "${!variable}" | /usr/bin/base64 --decode > "$profile"
  decoded=$(mktemp)
  /usr/bin/security cms -D -i "$profile" > "$decoded"
  if [ "$(/usr/libexec/PlistBuddy -c 'Print :Entitlements:com.apple.application-identifier' "$decoded")" != "$team.$app_id" ] ||
     [ "$(/usr/libexec/PlistBuddy -c 'Print :Entitlements:com.apple.developer.authentication-services.autofill-credential-provider' "$decoded")" != "true" ]; then
    rm -f "$decoded" "$profile"
    echo "$variable is not a Developer ID profile for $team.$app_id with AutoFill Credential Provider." >&2
    exit 1
  fi
  echo "$variable: Developer ID profile for $team.$app_id." >&2
  if ! profile_allows_group "$decoded" "$group" "$team"; then
    if [ "${LOCALPASSWORD_REQUIRE_AUTOFILL:-}" = 1 ]; then
      rm -f "$decoded" "$profile"
      echo "$variable does not allow the app group $group: tick App Groups on the App ID" >&2
      echo "$team.$app_id and make the profile again (docs/CODE_SIGNING.md, step 6)." >&2
      exit 1
    fi
    echo "warning: $variable does not allow the app group $group; Safari and other apps" >&2
    echo "will not reach the app (see docs/CODE_SIGNING.md, step 6)." >&2
  fi
  rm -f "$decoded"
}

sign_app() {
  local app=$1 appex="$1/Contents/PlugIns/LocalPasswordSafari.appex" group entitlements
  local autofill="$1/Contents/PlugIns/LocalPasswordAutoFill.appex"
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
      "$appex"/*|"$autofill"/*|"$app/Contents/MacOS/LocalPassword"|"$app/Contents/MacOS/LocalPasswordBrowser") continue ;;
    esac
    if is_macho "$file"; then "${SIGN[@]}" "$file"; fi
  done < <(find "$app/Contents" -type f -print0)
  # Bundled frameworks (the Python runtime) and the credential exchange part (transfer/build.sh)
  # are signed as bundles too, innermost first.
  while IFS= read -r -d '' framework; do
    "${SIGN[@]}" "$framework"
  done < <(find "$app/Contents" -type d \( -name '*.framework' -o -name 'LocalPasswordTransfer.bundle' \) -not -path "$appex/*" -not -path "$autofill/*" -print0 | sort -rz)
  if [ -d "$appex" ]; then
    local extension_entitlements
    extension_entitlements=$(mktemp)
    sed "s/@GROUP@/$group/g" "$ROOT/packaging/macos/safari/Extension.entitlements" > "$extension_entitlements"
    "${SIGN[@]}" --entitlements "$extension_entitlements" "$appex"
    rm -f "$extension_entitlements"
  fi
  # The app keeps its plain entitlements for the browser helper; the app itself gets the AutoFill
  # ones below when it carries the extension.
  local app_entitlements
  app_entitlements=$(mktemp)
  cp "$entitlements" "$app_entitlements"
  if [ -d "$autofill" ]; then
    local team app_id main_id autofill_entitlements
    team=${group%%.*}
    app_id=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$autofill/Contents/Info.plist")
    main_id=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Contents/Info.plist")
    if embed_profile MACOS_AUTOFILL_PROFILE "$autofill" "$app_id" "$team" &&
       embed_profile MACOS_APP_PROFILE "$app" "$main_id" "$team"; then
      /usr/libexec/PlistBuddy \
        -c "Add :com.apple.developer.authentication-services.autofill-credential-provider bool true" \
        -c "Add :com.apple.application-identifier string $team.$main_id" \
        -c "Add :com.apple.developer.team-identifier string $team" "$app_entitlements"
      /usr/bin/plutil -lint "$app_entitlements"
      autofill_entitlements=$(mktemp)
      sed -e "s/@GROUP@/$group/g" -e "s/@TEAM@/$team/g" -e "s/@APP_ID@\.autofill/$app_id/g" \
        "$ROOT/packaging/macos/autofill/AutoFill.entitlements" > "$autofill_entitlements"
      /usr/bin/plutil -lint "$autofill_entitlements"
      "${SIGN[@]}" --entitlements "$autofill_entitlements" "$autofill"
      rm -f "$autofill_entitlements"
    elif [ "${LOCALPASSWORD_REQUIRE_AUTOFILL:-}" = 1 ]; then
      echo "MACOS_AUTOFILL_PROFILE and MACOS_APP_PROFILE must both be set, or this release would" >&2
      echo "have no passkeys in Safari. See docs/CODE_SIGNING.md, the AutoFill provisioning profiles." >&2
      exit 1
    else
      echo "warning: MACOS_AUTOFILL_PROFILE or MACOS_APP_PROFILE is not set; leaving the AutoFill extension out of this build." >&2
      rm -rf "$autofill" "$app/Contents/embedded.provisionprofile"
    fi
  fi
  "${SIGN[@]}" --entitlements "$entitlements" "$app/Contents/MacOS/LocalPasswordBrowser"
  "${SIGN[@]}" --entitlements "$app_entitlements" "$app/Contents/MacOS/LocalPassword"
  "${SIGN[@]}" --entitlements "$app_entitlements" "$app"
  rm -f "$entitlements" "$app_entitlements"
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
