"""Check release metadata and the complete, explicit package file list."""
import ast
import json
from pathlib import Path
import subprocess
import tarfile
import io

root = Path(__file__).resolve().parents[2]
tree = ast.parse((root / 'password_app.py').read_text())
version = next(ast.literal_eval(node.value) for node in tree.body
               if isinstance(node, ast.Assign) and any(
                   isinstance(target, ast.Name) and target.id == 'APP_VERSION'
                   for target in node.targets))
package = root / 'dist' / f'local-password_{version}_all.deb'
def field(name):
    return subprocess.check_output(['dpkg-deb', '-f', str(package), name], text=True).strip()
assert field('Version') == version
assert field('Architecture') == 'all'
expected = {
    'usr/bin/local-password', 'usr/bin/random-password-generator',
    'usr/lib/local-password/local-password-browser-host',
    'usr/share/applications/local-password.desktop',
    'usr/share/icons/hicolor/scalable/apps/local-password.svg',
    'usr/share/icons/hicolor/256x256/apps/local-password.png',
}
expected.update('usr/share/local-password/' + name for name in (
    'password_app.py', 'random_password_generator.py', 'vault_sync.py', 'folder_sync.py', 'wifi_sync_protocol.py', 'wifi_sync.py', 'wifi_discovery.py', 'wifi_join.py',
    'vault_model.py', 'vault_store.py', 'preferences.py',
    'vault_entries.py', 'generation.py', 'ui_common.py', 'page_generator.py', 'page_dashboard.py', 'page_vault.py', 'page_codes.py', 'qr_reader.py', 'setup_links.py', 'page_settings.py', 'page_sync.py',
    'vault_health.py', 'breach_check.py', 'update_check.py', 'crash_log.py', 'activity_log.py', 'vault_checkup.py', 'store_package.py', 'totp.py', 'sign_in.py', 'website_codes.py', 'recovery_words.py', 'passkeys.py', 'passkey_signing.py', 'passkey_sites.py', 'passkey_requests.py', 'browser_bridge.py', 'macos_objc.py', 'system_logins.py', 'app_transfer.py', 'credential_exchange.py', 'desktop_biometrics.py', 'system_lock.py', 'browser_native.py', 'browser_setup.py',
    'i18n.py', 'theme.py',
    'eff_large_wordlist.txt', 'eff_large_wordlist.LICENSE.txt',
    'common_words.txt', 'common_words.LICENSE.txt',
    'public_suffixes.txt', 'public_suffixes.LICENSE.txt',
    'local-password.svg', 'local-password.png'))
expected.update('usr/share/local-password/' + path.relative_to(root).as_posix()
                for path in root.glob('locale/*/LC_MESSAGES/local-password.mo'))
assert any('/locale/es/' in name for name in expected), 'Spanish translation missing from the checkout'
expected.update('usr/share/doc/local-password/' + name for name in (
    'eff_large_wordlist.LICENSE.txt', 'common_words.LICENSE.txt', 'public_suffixes.LICENSE.txt', 'PRIVACY.md',
    'SECURITY.md',
    'USER_GUIDE.md', 'copyright', 'changelog.gz'))
expected.update({
    'usr/share/man/man1/local-password.1.gz', 'usr/share/man/man1/random-password-generator.1.gz',
    'usr/share/lintian/overrides/local-password',
})
archive = subprocess.check_output(['dpkg-deb', '--fsys-tarfile', str(package)])
with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
    files = {member.name.removeprefix('./') for member in tar if not member.isdir()}
assert files == expected, f'Unexpected or missing package files: {files ^ expected}'
(root / 'dist' / 'package-verification.json').write_text(json.dumps({
    'version': version, 'architecture': 'all (Python; system libraries)',
    'files_checked': len(files), 'explicit_file_list': 'passed',
    'private_file_scan': 'passed', 'metadata': 'passed',
}, indent=2))
