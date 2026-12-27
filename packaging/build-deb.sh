#!/bin/sh
# Build an architecture-independent Debian package for the local window.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
VERSION=$(python3 - "$ROOT/password_app.py" <<'PY'
import ast
import sys
tree = ast.parse(open(sys.argv[1], encoding='utf-8').read())
print(next(ast.literal_eval(node.value) for node in tree.body
           if isinstance(node, ast.Assign)
           and any(isinstance(target, ast.Name) and target.id == 'APP_VERSION'
                   for target in node.targets)))
PY
)
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/local-password"

mkdir -p \
  "$PKG/DEBIAN" \
  "$PKG/usr/bin" \
  "$PKG/usr/share/local-password" \
  "$PKG/usr/share/applications" \
  "$PKG/usr/share/doc/local-password" \
  "$PKG/usr/share/icons/hicolor/scalable/apps" \
  "$PKG/usr/share/icons/hicolor/256x256/apps"

install -m 0755 "$ROOT/packaging/local-password" "$PKG/usr/bin/local-password"
install -m 0755 "$ROOT/packaging/random-password-generator" "$PKG/usr/bin/random-password-generator"
# The browser fill helper. Browsers start it by path; Settings → Browser fill registers that path.
install -D -m 0755 "$ROOT/packaging/local-password-browser-host" "$PKG/usr/lib/local-password/local-password-browser-host"
install -m 0644 \
  "$ROOT/password_app.py" \
  "$ROOT/random_password_generator.py" \
  "$ROOT/vault_sync.py" \
  "$ROOT/folder_sync.py" \
  "$ROOT/wifi_sync_protocol.py" \
  "$ROOT/wifi_sync.py" \
  "$ROOT/wifi_discovery.py" \
  "$ROOT/wifi_join.py" \
  "$ROOT/vault_model.py" \
  "$ROOT/vault_store.py" \
  "$ROOT/preferences.py" \
  "$ROOT/vault_entries.py" \
  "$ROOT/generation.py" \
  "$ROOT/ui_common.py" \
  "$ROOT/page_generator.py" \
  "$ROOT/page_dashboard.py" \
  "$ROOT/page_vault.py" \
  "$ROOT/page_settings.py" \
  "$ROOT/page_sync.py" \
  "$ROOT/page_codes.py" \
  "$ROOT/qr_reader.py" \
  "$ROOT/setup_links.py" \
  "$ROOT/vault_health.py" \
  "$ROOT/breach_check.py" \
  "$ROOT/update_check.py" \
  "$ROOT/crash_log.py" \
  "$ROOT/activity_log.py" \
  "$ROOT/vault_checkup.py" \
  "$ROOT/store_package.py" \
  "$ROOT/totp.py" \
  "$ROOT/sign_in.py" \
  "$ROOT/website_codes.py" \
  "$ROOT/recovery_words.py" \
  "$ROOT/passkeys.py" \
  "$ROOT/passkey_signing.py" \
  "$ROOT/passkey_sites.py" \
  "$ROOT/passkey_requests.py" \
  "$ROOT/browser_bridge.py" \
  "$ROOT/macos_objc.py" \
  "$ROOT/system_logins.py" \
  "$ROOT/app_transfer.py" \
  "$ROOT/credential_exchange.py" \
  "$ROOT/desktop_biometrics.py" \
  "$ROOT/system_lock.py" \
  "$ROOT/browser_native.py" \
  "$ROOT/browser_setup.py" \
  "$ROOT/i18n.py" \
  "$ROOT/theme.py" \
  "$ROOT/eff_large_wordlist.txt" \
  "$ROOT/eff_large_wordlist.LICENSE.txt" \
  "$ROOT/common_words.txt" \
  "$ROOT/common_words.LICENSE.txt" \
  "$ROOT/public_suffixes.txt" \
  "$ROOT/public_suffixes.LICENSE.txt" \
  "$ROOT/packaging/local-password.svg" \
  "$PKG/usr/share/local-password/"
# Translations, as locale/<language>/LC_MESSAGES/local-password.mo next to i18n.py.
for catalog in "$ROOT"/locale/*/LC_MESSAGES/local-password.mo; do
  language="${catalog#"$ROOT/locale/"}"
  language="${language%%/*}"
  install -D -m 0644 "$catalog" "$PKG/usr/share/local-password/locale/$language/LC_MESSAGES/local-password.mo"
done
install -m 0644 "$ROOT/packaging/local-password.desktop" "$PKG/usr/share/applications/local-password.desktop"
install -m 0644 "$ROOT/packaging/local-password.svg" \
  "$PKG/usr/share/icons/hicolor/scalable/apps/local-password.svg"
install -m 0644 "$ROOT/packaging/windows/local-password.png" \
  "$PKG/usr/share/local-password/local-password.png"
install -m 0644 "$ROOT/packaging/windows/local-password.png" \
  "$PKG/usr/share/icons/hicolor/256x256/apps/local-password.png"
install -m 0644 "$ROOT/eff_large_wordlist.LICENSE.txt" \
  "$PKG/usr/share/doc/local-password/eff_large_wordlist.LICENSE.txt"
install -m 0644 "$ROOT/common_words.LICENSE.txt" \
  "$PKG/usr/share/doc/local-password/common_words.LICENSE.txt"
install -m 0644 "$ROOT/public_suffixes.LICENSE.txt" \
  "$PKG/usr/share/doc/local-password/public_suffixes.LICENSE.txt"
install -m 0644 "$ROOT/PRIVACY.md" "$PKG/usr/share/doc/local-password/PRIVACY.md"
install -m 0644 "$ROOT/SECURITY.md" "$PKG/usr/share/doc/local-password/SECURITY.md"
install -m 0644 "$ROOT/USER_GUIDE.md" "$PKG/usr/share/doc/local-password/USER_GUIDE.md"

mkdir -p "$PKG/usr/share/man/man1" "$PKG/usr/share/lintian/overrides"
for page in local-password random-password-generator; do
  gzip -9n -c "$ROOT/packaging/man/$page.1" > "$PKG/usr/share/man/man1/$page.1.gz"
  chmod 0644 "$PKG/usr/share/man/man1/$page.1.gz"
done

# A fixed date keeps rebuilds of one commit identical.
STAMP=${SOURCE_DATE_EPOCH:-$(git -C "$ROOT" log -1 --format=%ct 2>/dev/null || date +%s)}
cat > "$STAGE/changelog" <<EOF
local-password (${VERSION}) unstable; urgency=medium

  * Release ${VERSION}. Changes are listed in RELEASE_NOTES.md at
    https://github.com/Rj268/local-password

 -- Ronnie Samuel <79293620+Rj268@users.noreply.github.com>  $(LC_ALL=C date -u -R -d "@$STAMP")
EOF
gzip -9n -c "$STAGE/changelog" > "$PKG/usr/share/doc/local-password/changelog.gz"
chmod 0644 "$PKG/usr/share/doc/local-password/changelog.gz"

{
  cat <<'EOF'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: Local Password
Source: https://github.com/Rj268/local-password

Files: *
Copyright: 2026 Ronnie Samuel
License: MIT

Files: usr/share/local-password/eff_large_wordlist.txt
       usr/share/local-password/eff_large_wordlist.LICENSE.txt
       usr/share/doc/local-password/eff_large_wordlist.LICENSE.txt
Copyright: Joseph Bonneau and the Electronic Frontier Foundation
License: CC-BY-3.0-US
 The EFF large wordlist is included unmodified under CC BY 3.0 US.
 https://creativecommons.org/licenses/by/3.0/us/
 The EFF does not endorse this project.

Files: usr/share/local-password/common_words.txt
       usr/share/local-password/common_words.LICENSE.txt
       usr/share/doc/local-password/common_words.LICENSE.txt
Copyright: 2012-2016 Dan Wheeler and Dropbox, Inc.
           zxcvbn-ts
           the OpenSubtitles contributors and rights holders
License: MIT and ODC-BY-1.0
 Words for the strength estimate, merged from zxcvbn (MIT) and
 @zxcvbn-ts/language-es-es (MIT), whose Spanish words come from OpenSubtitles
 through OPUS (https://opendatacommons.org/licenses/by/1-0/). The full notice is
 in /usr/share/doc/local-password/common_words.LICENSE.txt.

Files: usr/share/local-password/public_suffixes.txt
       usr/share/local-password/public_suffixes.LICENSE.txt
       usr/share/doc/local-password/public_suffixes.LICENSE.txt
Copyright: Mozilla Foundation and the Public Suffix List contributors
License: MPL-2.0
 The Public Suffix List (https://publicsuffix.org/list/), with comments
 removed and internationalised names written as xn-- labels. The full
 licence text is in /usr/share/doc/local-password/public_suffixes.LICENSE.txt.

License: MPL-2.0
 On Debian systems, the full text of the Mozilla Public License 2.0 is in
 /usr/share/common-licenses/MPL-2.0.

License: MIT
EOF
  # The MIT text from LICENSE, after its copyright line, in copyright-format layout.
  awk '{ sub(/\r$/, "") } started { if ($0 == "") print " ."; else print " " $0 } /^Copyright/ { started = 1; getline }' "$ROOT/LICENSE"
} > "$PKG/usr/share/doc/local-password/copyright"

cat > "$PKG/usr/share/lintian/overrides/local-password" <<'EOF'
# The generator reads this wordlist at run time; it is data, not documentation.
local-password: package-contains-documentation-outside-usr-share-doc [usr/share/local-password/eff_large_wordlist.txt]
# CC BY 3.0 attribution travels with the wordlist it covers.
local-password: package-contains-documentation-outside-usr-share-doc [usr/share/local-password/eff_large_wordlist.LICENSE.txt]
# The strength estimate reads this word list at run time; its notice travels with it.
local-password: package-contains-documentation-outside-usr-share-doc [usr/share/local-password/common_words.txt]
local-password: package-contains-documentation-outside-usr-share-doc [usr/share/local-password/common_words.LICENSE.txt]
# The passkey site check reads the public suffix list at run time; its MPL-2.0 text travels with it.
local-password: package-contains-documentation-outside-usr-share-doc [usr/share/local-password/public_suffixes.txt]
local-password: package-contains-documentation-outside-usr-share-doc [usr/share/local-password/public_suffixes.LICENSE.txt]
EOF
chmod 0644 "$PKG/usr/share/lintian/overrides/local-password"

cat > "$PKG/DEBIAN/control" <<EOF
Package: local-password
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, python3-cryptography, xclip
Suggests: fprintd
Maintainer: Ronnie Samuel <79293620+Rj268@users.noreply.github.com>
Homepage: https://github.com/Rj268/local-password
Description: Password manager with an encrypted vault on this computer
 Generate passwords and word passphrases and keep logins in an encrypted
 vault on your own devices. With the browser extension, a login is filled
 only after you approve it. There is no account and no telemetry; the
 optional breach check sends only a short hash prefix.
 .
 A passphrase locks the vault, and a recovery key is shown once. Either
 one opens it; if both are lost, the saved passwords cannot be recovered.
 Encrypted backups are kept automatically.
 .
 To use the vault on several devices, choose a folder that Syncthing,
 Dropbox or a similar app shares: each device writes its own encrypted
 file there and merges the others'. Send vault moves the encrypted file
 over the local network instead, opening a port only while another
 device pulls it.
EOF

cat > "$PKG/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q /usr/share/icons/hicolor || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
EOF
chmod 0755 "$PKG/DEBIAN/postinst"
(cd "$PKG" && find usr -type f | LC_ALL=C sort | while IFS= read -r file; do md5sum "$file"; done) > "$PKG/DEBIAN/md5sums"
chmod 0644 "$PKG/DEBIAN/md5sums"

mkdir -p "$ROOT/dist"
SOURCE_DATE_EPOCH=$STAMP dpkg-deb --root-owner-group --build "$PKG" "$ROOT/dist/local-password_${VERSION}_all.deb"
(cd "$ROOT/dist" && sha256sum "local-password_${VERSION}_all.deb" > SHA256SUMS-linux.txt)
echo "Built $ROOT/dist/local-password_${VERSION}_all.deb"
