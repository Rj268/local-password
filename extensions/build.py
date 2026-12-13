"""Create the extension folders, development ZIPs and store ZIPs from an explicit file list."""
import argparse
import ast
import json
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent


def app_version() -> str:
    """The extension ships with the desktop app, so it carries the app's version."""
    tree = ast.parse((ROOT.parent / 'password_app.py').read_text(encoding='utf-8'))
    return next(node.value.value for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == 'APP_VERSION' for target in node.targets))


VERSION = app_version()
# Public half of a key pair whose private half was discarded. In the development build's
# manifest it fixes the Chrome, Brave and Edge extension ID (browser_setup.CHROMIUM_DEVELOPMENT_ID),
# so the app can register the browser fill helper without asking for an ID. Stores assign
# their own ID, and the Chrome Web Store refuses a manifest with a key, so store ZIPs leave it out.
DEVELOPMENT_KEY = (
    'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA3y61fFsWxuYzktD//APnz+UV4p+GEcDv8tTwWxkmlOB5lK8vWrrRiIpIwebmTjo4H3oP'
    'Luk91cNMqYFBcBi+OyhWnGyCNoRZJww099F9QghaXowsg20zpl1Px3QB6Tvv6ruTe/OzKtTTra0U5YBF4ImzNzmDs0/bDcZnCVTiH35SW4O6wi+eNFtR'
    'k1I1Ao6JkDxn9wTRfk5qXe4J8B3UQBeadjZBVlqM3wueWDHa9O29JkI/TixZ4vaQALqo0j+oz+Hq6pn75wmfTIgrYt1xrlTPjpMEaC7PRzKZ6zfvf+3L'
    'xVVYnHjiZJfuTeENNjxbKDAEFyiehQIQNF7iIKPvXwIDAQAB'
)
BROWSERS = ('chromium', 'firefox')
# Safari loads the extension from inside the Mac app (packaging/macos/safari), so it gets a folder, not a store ZIP.
SAFARI = 'safari'
SCRIPTS = ('background.js', 'popup.html', 'popup.css', 'popup.js', 'passkeys-page.js', 'passkeys-relay.js')
# Asked for only when the user turns on passkeys in the popup (see background.js).
PASSKEY_ORIGINS = ['https://*/*', 'http://localhost/*']
ICON_SIZES = (16, 32, 48, 128)
LOCALES = ('en', 'es')
ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def manifest(browser: str, *, store: bool = False) -> dict:
    icons = {str(size): f'icons/icon-{size}.png' for size in ICON_SIZES}
    result = {
        'manifest_version': 3, 'name': '__MSG_extName__', 'version': VERSION,
        'description': '__MSG_extDescription__', 'default_locale': 'en',
        'homepage_url': 'https://localpassword.org/',
        'permissions': ['activeTab', 'scripting', 'nativeMessaging'],
        'action': {'default_popup': 'popup.html', 'default_title': 'Local Password',
                   'default_icon': {size: icons[size] for size in ('16', '32')}},
        'icons': icons,
        'background': ({'service_worker': 'background.js'} if browser == 'chromium' else
                       {'scripts': ['background.js']}),
    }
    # Optional: the browser asks the user only when they turn on passkeys (Safari's popup hides the switch).
    result['optional_host_permissions'] = list(PASSKEY_ORIGINS)
    if browser == 'chromium' and not store:
        result['key'] = DEVELOPMENT_KEY
    if browser == 'firefox':
        result['browser_specific_settings'] = {'gecko': {
            'id': 'browser@localpassword.app', 'strict_min_version': '140.0',
            'data_collection_permissions': {'required': ['none']},
        }}
    return result


def package_files(browser: str, *, store: bool = False) -> dict[str, bytes]:
    files = {name: (ROOT / 'shared' / name).read_bytes() for name in SCRIPTS}
    for size in ICON_SIZES:
        files[f'icons/icon-{size}.png'] = (ROOT / 'icons' / f'icon-{size}.png').read_bytes()
    for locale in LOCALES:
        name = f'_locales/{locale}/messages.json'
        files[name] = (ROOT / name).read_bytes()
    files['manifest.json'] = (json.dumps(manifest(browser, store=store), indent=2) + '\n').encode('utf-8')
    # The MIT License asks for its notice to go with every copy. The extension has no third-party code.
    files['LICENSE'] = (ROOT.parent / 'LICENSE').read_bytes()
    return files


def write_zip(path: Path, files: dict[str, bytes]) -> None:
    """Fixed order, dates and modes, so the same sources give the same bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name])


def build(output: Path) -> list[Path]:
    written = []
    for browser in BROWSERS:
        files = package_files(browser)
        destination = write_folder(output / browser, files)
        write_zip(output / f'local-password-{browser}-development.zip', files)
        store = output / 'store' / f'local-password-{browser}-{VERSION}.zip'
        write_zip(store, package_files(browser, store=True))
        written += [destination, store]
    written.append(write_folder(output / SAFARI, package_files(SAFARI)))
    return written


def write_folder(destination: Path, files: dict[str, bytes]) -> Path:
    if (destination / 'manifest.json').exists():
        shutil.rmtree(destination)
    for name, data in files.items():
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        (destination / name).write_bytes(data)
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT.parent / 'dist' / 'extensions')
    for path in build(parser.parse_args().output):
        print(path)
