"""Build a separate console host; GUI-only desktop executables cannot use stdio."""
from pathlib import Path
import os
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
if sys.platform == 'win32':
    os.environ['PATH'] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get('PATH', '')
command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--console', '--onedir',
           '--name', 'LocalPasswordBrowser', '--distpath', str(root / 'dist/browser-host'),
           '--workpath', str(root / 'build/browser-host'), '--specpath', str(root / 'build/browser-host'),
           '--paths', str(root), '--hidden-import', 'password_app', '--hidden-import', 'vault_sync', '--hidden-import', 'folder_sync', '--hidden-import', 'wifi_sync_protocol', '--hidden-import', 'wifi_sync', '--hidden-import', 'wifi_discovery', '--hidden-import', 'wifi_join',
           '--hidden-import', 'vault_model', '--hidden-import', 'vault_store', '--hidden-import', 'preferences',
           '--hidden-import', 'vault_entries', '--hidden-import', 'generation', '--hidden-import', 'ui_common', '--hidden-import', 'page_generator', '--hidden-import', 'page_dashboard', '--hidden-import', 'page_vault', '--hidden-import', 'page_codes', '--hidden-import', 'qr_reader', '--hidden-import', 'setup_links', '--hidden-import', 'page_settings', '--hidden-import', 'page_sync',
           '--hidden-import', 'vault_health', '--hidden-import', 'breach_check', '--hidden-import', 'update_check', '--hidden-import', 'crash_log', '--hidden-import', 'activity_log', '--hidden-import', 'vault_checkup', '--hidden-import', 'store_package',
           '--hidden-import', 'totp', '--hidden-import', 'sign_in', '--hidden-import', 'website_codes', '--hidden-import', 'recovery_words', '--hidden-import', 'passkeys', '--hidden-import', 'passkey_signing', '--hidden-import', 'passkey_sites', '--hidden-import', 'passkey_requests', '--hidden-import', 'browser_bridge', '--hidden-import', 'macos_objc', '--hidden-import', 'system_logins', '--hidden-import', 'app_transfer', '--hidden-import', 'credential_exchange', '--hidden-import', 'desktop_biometrics', '--hidden-import', 'system_lock', '--hidden-import', 'browser_setup', '--hidden-import', 'i18n',
           '--hidden-import', 'theme', '--hidden-import', 'random_password_generator',
           '--hidden-import', 'gi.repository.Gtk', '--hidden-import', 'gi.repository.Gdk',
           '--hidden-import', 'gi.repository.GLib', '--hidden-import', 'cairo']
if sys.platform == 'win32':
    command.extend(['--icon', str(root / 'packaging/windows/local-password.ico'),
                    '--runtime-hook', str(root / 'packaging/windows/pyi_rth_gtk.py')])
elif sys.platform == 'darwin':
    command.extend(['--runtime-hook', str(root / 'packaging/macos/runtime.py')])
for name in ('packaging/windows/local-password.png', 'eff_large_wordlist.txt', 'eff_large_wordlist.LICENSE.txt',
             'common_words.txt', 'common_words.LICENSE.txt', 'public_suffixes.txt', 'public_suffixes.LICENSE.txt', 'LICENSE'):
    command.extend(['--add-data', f'{root / name}{";" if sys.platform == "win32" else ":"}.'])
command.extend(['--add-data', f'{root / "locale"}{";" if sys.platform == "win32" else ":"}locale'])
command.append(str(root / 'browser_native.py'))
subprocess.run(command, cwd=root, check=True)
print('Keep the complete LocalPasswordBrowser folder together when installing the host.')
