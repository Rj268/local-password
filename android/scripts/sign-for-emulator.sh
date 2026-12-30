#!/usr/bin/env bash
# Signs apps with a key made on the spot, so that an emulator installs them. For tests only:
# the key is deleted at once, and nothing signed with it is ever published.
#
#   scripts/sign-for-emulator.sh OUTPUT_FOLDER APP.apk...
#
# Apps signed in one call can update each other. A signature that was there is replaced.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  sed -n '2,7p' "$0" >&2
  exit 2
fi
out="$1"
shift
tools="$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$out"
keytool -genkeypair -keystore "$work/key.jks" -storepass throwaway -alias throwaway \
  -keyalg RSA -keysize 2048 -validity 1 -dname "CN=Test on an emulator" > /dev/null 2>&1
for app in "$@"; do
  "$tools/zipalign" -f -p 4 "$app" "$work/aligned.apk"
  "$tools/apksigner" sign --ks "$work/key.jks" --ks-pass pass:throwaway --out "$out/$(basename "$app")" "$work/aligned.apk"
  rm -f "$out/$(basename "$app").idsig"
  echo "$out/$(basename "$app")"
done
