# Build natively on the target Mac architecture.
import ast
import os
from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata

root = Path(SPECPATH).resolve().parents[1]
tree = ast.parse((root / 'password_app.py').read_text(encoding='utf-8'))
version = next(node.value.value for node in tree.body if isinstance(node, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == 'APP_VERSION' for t in node.targets))
datas = [(str(root / name), '.') for name in (
    'eff_large_wordlist.txt', 'eff_large_wordlist.LICENSE.txt',
    'common_words.txt', 'common_words.LICENSE.txt',
    'public_suffixes.txt', 'public_suffixes.LICENSE.txt',
    'LICENSE', 'PRIVACY.md', 'SECURITY.md', 'USER_GUIDE.md',
)]
# Written by tools/third_party_notices.py in build.sh before PyInstaller runs.
datas += [(str(root / 'build/macos/THIRD_PARTY_NOTICES.txt'), '.')]
datas += [(str(root / 'locale'), 'locale')]
datas += [(str(root / 'packaging/windows/local-password.png'), '.'),
          (str(root / 'packaging/macos/fonts.conf'), 'etc/fonts')]
for distribution in ('PyGObject', 'pycairo', 'cryptography', 'pyperclip'):
    datas += copy_metadata(distribution)
a = Analysis(
    [str(root / 'packaging/macos/launcher.py')],
    pathex=[str(root)], binaries=[], datas=datas,
    hiddenimports=['password_app', 'vault_sync', 'folder_sync', 'wifi_sync_protocol', 'wifi_sync', 'wifi_discovery', 'wifi_join', 'vault_model', 'vault_store', 'preferences',
                   'vault_entries', 'generation', 'ui_common', 'page_generator', 'page_dashboard', 'page_vault', 'page_codes', 'qr_reader', 'setup_links', 'page_settings', 'page_sync',
                   'vault_health', 'breach_check', 'update_check', 'crash_log', 'activity_log', 'vault_checkup', 'store_package', 'totp', 'sign_in', 'website_codes', 'recovery_words', 'passkeys', 'passkey_signing', 'passkey_sites', 'passkey_requests', 'browser_bridge', 'macos_objc', 'system_logins', 'app_transfer', 'credential_exchange', 'desktop_biometrics', 'system_lock',
                   'browser_native', 'browser_setup', 'i18n', 'theme', 'random_password_generator',
                   'gi.repository.Gtk', 'gi.repository.Gdk',
                   'gi.repository.GLib', 'gi.repository.Gio', 'gi.repository.GdkPixbuf',
                   'gi.repository.Pango', 'gi.repository.PangoCairo', 'cairo'],
    hooksconfig={'gi': {'module-versions': {'Gtk': '3.0', 'Gdk': '3.0'},
                        'icons': ['Adwaita', 'hicolor'], 'themes': ['Adwaita'],
                        'languages': ['en']}},
    runtime_hooks=[str(root / 'packaging/macos/runtime.py')],
    excludes=['tkinter', 'pytest'], noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='LocalPassword',
          console=False, debug=False, strip=False, upx=False,
          argv_emulation=False, codesign_identity=None)
# The browser fill helper: a console program the browser starts. It lands in
# Contents/MacOS next to LocalPassword, where Settings → Browser fill looks for it.
host_analysis = Analysis(
    [str(root / 'browser_native.py')],
    pathex=[str(root)], binaries=[], datas=[],
    hiddenimports=list(a.hiddenimports),
    hooksconfig={'gi': {'module-versions': {'Gtk': '3.0', 'Gdk': '3.0'},
                        'icons': ['Adwaita', 'hicolor'], 'themes': ['Adwaita'],
                        'languages': ['en']}},
    runtime_hooks=[str(root / 'packaging/macos/runtime.py')],
    excludes=['tkinter', 'pytest'], noarchive=False,
)
host = EXE(PYZ(host_analysis.pure), host_analysis.scripts, [], exclude_binaries=True, name='LocalPasswordBrowser',
           console=True, debug=False, strip=False, upx=False,
           argv_emulation=False, codesign_identity=None)
coll = COLLECT(exe, host, a.binaries, a.datas, host_analysis.binaries, host_analysis.datas,
               strip=False, upx=False, name='LocalPassword')
app = BUNDLE(coll, name='Local Password.app',
             icon=str(root / 'build/macos/LocalPassword.icns'),
             bundle_identifier='app.localpassword.desktop',
             info_plist={'CFBundleShortVersionString': version,
                         'CFBundleVersion': version,
                         'NSHighResolutionCapable': True,
                         'LSMinimumSystemVersion': os.environ.get('MACOSX_DEPLOYMENT_TARGET', '15.0'),
                         # macOS 26 opens the app with this activity when another password
                         # manager sends its logins here (app_transfer.py).
                         'NSUserActivityTypes': ['ASCredentialExchangeActivity'],
                         # Websites' set-up links for two-factor sign-in (setup_links.py): macOS lists the
                         # app under Set Up Codes In.
                         'CFBundleURLTypes': [{'CFBundleURLName': 'app.localpassword.setup-link',
                                               'CFBundleTypeRole': 'Viewer',
                                               'CFBundleURLSchemes': ['otpauth']}],
                         'NSLocalNetworkUsageDescription':
                         'Send or receive your encrypted vault, and sync it with your own devices, on the same Wi-Fi.',
                         # Sync over Wi-Fi announces and finds devices with this Bonjour type
                         # (wifi_sync_protocol.SERVICE_TYPE); macOS blocks types not listed here.
                         'NSBonjourServices': ['_localpassword._tcp', '_lpjoin._tcp']})
