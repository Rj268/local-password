"""Entry point of LocalPassword.exe: the app, or the build's self-test."""
import sys

if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--self-test':
        import traceback
        from pathlib import Path

        report = Path(sys.argv[2])
        # The program has no console, and PyInstaller would show an error in a window that waits for a
        # click. So the steps go to a log, and what went wrong goes to the report.
        with open(f'{report}.log', 'w', encoding='utf-8') as log:
            sys.stdout = sys.stderr = log
            try:
                from launcher import self_test  # packaging/macos/launcher.py, shared with the Mac and Linux builds

                self_test(str(report))
            except BaseException:
                report.write_text(traceback.format_exc(), encoding='utf-8')
                sys.exit(1)
            finally:
                sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__
    else:
        import password_app

        password_app.main()
