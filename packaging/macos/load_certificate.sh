#!/bin/bash
# Put the Developer ID certificate from the repository secrets into a throwaway keychain for
# this build, and tell later steps to sign with it. Release builds only; see docs/CODE_SIGNING.md.
#
# Reads MACOS_CERTIFICATE (the .p12 file, base64) and MACOS_CERTIFICATE_PASSWORD.
# Without them it does nothing, and the build stays unsigned.
set -euo pipefail
if [ -z "${MACOS_CERTIFICATE:-}" ]; then
  echo "No Developer ID certificate in the repository secrets, so this build stays unsigned."
  exit 0
fi
keychain="$RUNNER_TEMP/signing.keychain-db"
password=$(openssl rand -hex 24)
certificate="$RUNNER_TEMP/developer-id.p12"
trap 'rm -f "$certificate"' EXIT
security create-keychain -p "$password" "$keychain"
security set-keychain-settings -lut 7200 "$keychain"
security unlock-keychain -p "$password" "$keychain"
printf '%s' "$MACOS_CERTIFICATE" | base64 --decode > "$certificate"
security import "$certificate" -k "$keychain" -P "${MACOS_CERTIFICATE_PASSWORD:-}" -T /usr/bin/codesign > /dev/null
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$password" "$keychain" > /dev/null
# shellcheck disable=SC2046
security list-keychains -d user -s "$keychain" $(security list-keychains -d user | tr -d '"')
identity=$(security find-identity -v -p codesigning "$keychain" | awk '/"Developer ID Application: / {print $2; exit}')
if [ -z "$identity" ]; then
  echo "The certificate in MACOS_CERTIFICATE is not a Developer ID Application certificate." >&2
  exit 1
fi
team=$(security find-certificate -c "Developer ID Application" -p "$keychain" | openssl x509 -noout -subject | sed -n 's/.*OU *= *\([A-Z0-9]\{10\}\).*/\1/p')
expected=$(tr -d '[:space:]' < packaging/macos/apple-team-id.txt 2>/dev/null || true)
if [ -n "$expected" ] && [ "$team" != "$expected" ]; then
  echo "The certificate belongs to team $team, but packaging/macos/apple-team-id.txt says $expected." >&2
  exit 1
fi
echo "Signing with the Developer ID certificate of team $team."
{
  echo "MACOS_SIGN_IDENTITY=$identity"
  echo "MACOS_KEYCHAIN=$keychain"
} >> "$GITHUB_ENV"
