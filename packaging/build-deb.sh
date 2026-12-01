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
install -m 0644 \
  "$ROOT/password_app.py" \
  "$ROOT/random_password_generator.py" \
  "$ROOT/vault_sync.py" \
  "$ROOT/folder_sync.py" \
  "$ROOT/vault_model.py" \
  "$ROOT/vault_health.py" \
  "$ROOT/breach_check.py" \
  "$ROOT/totp.py" \
  "$ROOT/browser_bridge.py" \
  "$ROOT/i18n.py" \
  "$ROOT/eff_large_wordlist.txt" \
  "$ROOT/eff_large_wordlist.LICENSE.txt" \
  "$ROOT/packaging/local-password.svg" \
  "$PKG/usr/share/local-password/"
install -m 0644 "$ROOT/packaging/local-password.desktop" "$PKG/usr/share/applications/local-password.desktop"
install -m 0644 "$ROOT/packaging/local-password.svg" \
  "$PKG/usr/share/icons/hicolor/scalable/apps/local-password.svg"
install -m 0644 "$ROOT/packaging/windows/local-password.png" \
  "$PKG/usr/share/local-password/local-password.png"
install -m 0644 "$ROOT/packaging/windows/local-password.png" \
  "$PKG/usr/share/icons/hicolor/256x256/apps/local-password.png"
install -m 0644 "$ROOT/eff_large_wordlist.LICENSE.txt" \
  "$PKG/usr/share/doc/local-password/eff_large_wordlist.LICENSE.txt"
install -m 0644 "$ROOT/PRIVACY.md" "$PKG/usr/share/doc/local-password/PRIVACY.md"
install -m 0644 "$ROOT/SECURITY.md" "$PKG/usr/share/doc/local-password/SECURITY.md"
install -m 0644 "$ROOT/USER_GUIDE.md" "$PKG/usr/share/doc/local-password/USER_GUIDE.md"
install -m 0644 "$ROOT/LICENSE" "$PKG/usr/share/doc/local-password/LICENSE"

cat > "$PKG/usr/share/doc/local-password/copyright" <<'EOF'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/

Files: *
Copyright: 2026 Ronnie Samuel
License: MIT
 See /usr/share/doc/local-password/LICENSE

Files: usr/share/local-password/eff_large_wordlist.txt
       usr/share/doc/local-password/eff_large_wordlist.LICENSE.txt
Copyright: Joseph Bonneau and the Electronic Frontier Foundation
License: CC-BY-3.0-US
 The EFF large wordlist is included unmodified under CC BY 3.0 US.
 https://creativecommons.org/licenses/by/3.0/us/
 The EFF does not endorse this project.
EOF

cat > "$PKG/DEBIAN/control" <<EOF
Package: local-password
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, python3-cryptography, xclip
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

mkdir -p "$ROOT/dist"
dpkg-deb --root-owner-group --build "$PKG" "$ROOT/dist/local-password_${VERSION}_all.deb"
(cd "$ROOT/dist" && sha256sum "local-password_${VERSION}_all.deb" > SHA256SUMS-linux.txt)
echo "Built $ROOT/dist/local-password_${VERSION}_all.deb"
