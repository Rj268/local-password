"""Entry point of the Linux AppImage: the app, its browser fill helper, or the build's self-test."""
import sys

if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == '--browser-host':
        # Browsers start the helper through the small script browser_setup.appimage_host() writes.
        import browser_native
        browser_native.main()
    elif len(sys.argv) == 3 and sys.argv[1] == '--self-test':
        from launcher import self_test  # packaging/macos/launcher.py, shared with the macOS build

        self_test(sys.argv[2])
    else:
        import password_app
        password_app.main()
