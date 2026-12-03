"""Create the extension folders, development ZIPs and store ZIPs from an explicit file list."""
import argparse
import json
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent
VERSION = '0.2.0'
BROWSERS = ('chromium', 'firefox')
SCRIPTS = ('background.js', 'popup.html', 'popup.css', 'popup.js')
ICON_SIZES = (16, 32, 48, 128)
LOCALES = ('en', 'es')
ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def manifest(browser: str) -> dict:
    icons = {str(size): f'icons/icon-{size}.png' for size in ICON_SIZES}
    result = {
        'manifest_version': 3, 'name': '__MSG_extName__', 'version': VERSION,
        'description': '__MSG_extDescription__', 'default_locale': 'en',
        'homepage_url': 'https://github.com/Rj268/local-password',
        'permissions': ['activeTab', 'scripting', 'nativeMessaging'],
        'action': {'default_popup': 'popup.html', 'default_title': 'Local Password',
                   'default_icon': {size: icons[size] for size in ('16', '32')}},
        'icons': icons,
        'background': ({'service_worker': 'background.js'} if browser == 'chromium' else
                       {'scripts': ['background.js']}),
    }
    if browser == 'firefox':
        result['browser_specific_settings'] = {'gecko': {
            'id': 'browser@localpassword.app', 'strict_min_version': '140.0',
            'data_collection_permissions': {'required': ['none']},
        }}
    return result


def package_files(browser: str) -> dict[str, bytes]:
    files = {name: (ROOT / 'shared' / name).read_bytes() for name in SCRIPTS}
    for size in ICON_SIZES:
        files[f'icons/icon-{size}.png'] = (ROOT / 'icons' / f'icon-{size}.png').read_bytes()
    for locale in LOCALES:
        name = f'_locales/{locale}/messages.json'
        files[name] = (ROOT / name).read_bytes()
    files['manifest.json'] = (json.dumps(manifest(browser), indent=2) + '\n').encode('utf-8')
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
        destination = output / browser
        if (destination / 'manifest.json').exists():
            shutil.rmtree(destination)
        for name, data in files.items():
            (destination / name).parent.mkdir(parents=True, exist_ok=True)
            (destination / name).write_bytes(data)
        write_zip(output / f'local-password-{browser}-development.zip', files)
        store = output / 'store' / f'local-password-{browser}-{VERSION}.zip'
        write_zip(store, files)
        written += [destination, store]
    return written


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT.parent / 'dist' / 'extensions')
    for path in build(parser.parse_args().output):
        print(path)
