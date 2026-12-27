# The Linux AppImage. Build on the oldest distro the AppImage should run on
# (CI uses Ubuntu 22.04): the bundle uses that system's glibc and no older one.
from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata

root = Path(SPECPATH).resolve().parents[1]
datas = [(str(root / name), '.') for name in (
    'eff_large_wordlist.txt', 'eff_large_wordlist.LICENSE.txt',
    'common_words.txt', 'common_words.LICENSE.txt',
    'public_suffixes.txt', 'public_suffixes.LICENSE.txt',
    'LICENSE', 'PRIVACY.md', 'SECURITY.md', 'USER_GUIDE.md',
)]
# build.sh adds THIRD_PARTY_NOTICES.txt to the bundle afterwards: it lists the
# Ubuntu packages of the libraries PyInstaller collected.
datas += [(str(root / 'locale'), 'locale')]
datas += [(str(root / 'packaging/windows/local-password.png'), '.'),
          (str(root / 'packaging/appimage/fonts.conf'), 'etc/fonts')]
for distribution in ('PyGObject', 'pycairo', 'cryptography', 'pyperclip'):
    datas += copy_metadata(distribution)
a = Analysis(
    [str(root / 'packaging/appimage/main.py')],
    # packaging/macos holds the shared --self-test.
    pathex=[str(root), str(root / 'packaging/macos')], binaries=[], datas=datas,
    hiddenimports=['launcher', 'password_app', 'vault_sync', 'folder_sync', 'wifi_sync_protocol', 'wifi_sync', 'wifi_discovery', 'wifi_join', 'vault_model', 'vault_store', 'preferences',
                   'vault_entries', 'generation', 'ui_common', 'page_generator', 'page_dashboard', 'page_vault', 'page_codes', 'qr_reader', 'setup_links', 'page_settings', 'page_sync',
                   'vault_health', 'breach_check', 'update_check', 'crash_log', 'activity_log', 'vault_checkup', 'store_package', 'totp', 'sign_in', 'website_codes', 'recovery_words', 'passkeys', 'passkey_signing', 'passkey_sites', 'passkey_requests', 'browser_bridge', 'macos_objc', 'system_logins', 'app_transfer', 'credential_exchange', 'desktop_biometrics', 'system_lock',
                   'browser_native', 'browser_setup', 'i18n', 'theme', 'random_password_generator',
                   'gi.repository.Gtk', 'gi.repository.Gdk',
                   'gi.repository.GLib', 'gi.repository.Gio', 'gi.repository.GdkPixbuf',
                   'gi.repository.Pango', 'gi.repository.PangoCairo', 'cairo'],
    hooksconfig={'gi': {'module-versions': {'Gtk': '3.0', 'Gdk': '3.0'},
                        'icons': ['Adwaita', 'hicolor'], 'themes': ['Adwaita'],
                        'languages': ['en', 'es']}},
    runtime_hooks=[str(root / 'packaging/appimage/runtime.py')],
    # Ubuntu 22.04's own pkg_resources lacks its vendored packages; the app does not use it.
    excludes=['tkinter', 'pytest', 'pkg_resources'], noarchive=False,
)
pyz = PYZ(a.pure)
# One program: the browser fill helper is the same file started with --browser-host.
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='LocalPassword',
          console=False, debug=False, strip=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='LocalPassword')
