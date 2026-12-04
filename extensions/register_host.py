"""Register the browser fill helper for one browser; never reads a vault or secret.

The desktop app does the same from Settings → Browser fill. Use this script for a
host built by hand, or for an extension ID other than the ones the app knows.
"""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import browser_setup  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--browser', choices=sorted(browser_setup.BY_KEY), required=True)
    parser.add_argument('--extension-id', action='append',
                        help='Extension ID to allow (repeatable); defaults to the IDs the app knows')
    parser.add_argument('--host', type=Path, help='Absolute path to the native host executable; defaults to the bundled one')
    parser.add_argument('--remove', action='store_true')
    args = parser.parse_args(argv)
    browser = browser_setup.BY_KEY[args.browser]
    if args.remove:
        browser_setup.unregister(browser)
        print('Removed browser fill registration for', browser.label)
        return
    for value in args.extension_id or []:
        if browser.firefox and value != browser_setup.FIREFOX_ID:
            parser.error(f'Use the Firefox ID {browser_setup.FIREFOX_ID}')
        if not browser.firefox and not browser_setup.valid_chromium_id(value):
            parser.error('Use the 32-letter extension ID shown by your browser')
    host = args.host or browser_setup.bundled_host()
    if host is None:
        parser.error('No bundled host found; build one with extensions/build_native_host.py and pass --host')
    host = host.resolve(strict=True)
    if not host.is_file() or (sys.platform == 'win32' and host.suffix.lower() != '.exe'):
        parser.error('The host must be a native executable (.exe on Windows)')
    if sys.platform != 'win32' and not os.access(host, os.X_OK):
        parser.error('The host is not executable')
    path = browser_setup.register(browser, host, ids=args.extension_id)
    print('Registered browser fill:', path)


if __name__ == '__main__':
    main()
