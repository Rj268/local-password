"""Entry point of LocalPassword.exe: the app, or one of the build's own checks."""
import sys


def check(report_path, run):
    """Run a check that has no console to write to. PyInstaller would show an error in a window that waits
    for a click, so the steps go to a log, and what went wrong goes to the report."""
    import traceback
    from pathlib import Path

    with open(f'{report_path}.log', 'w', encoding='utf-8') as log:
        sys.stdout = sys.stderr = log
        try:
            run()
        except BaseException:
            Path(report_path).write_text(traceback.format_exc(), encoding='utf-8')
            sys.exit(1)
        finally:
            sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--self-test':
        def run():
            from launcher import self_test  # packaging/macos/launcher.py, shared with the Mac and Linux builds

            self_test(sys.argv[2])

        check(sys.argv[2], run)
    elif len(sys.argv) == 4 and sys.argv[1] == '--package-check':
        def run():
            import store_check  # Refuses outside CI's test package.

            store_check.run(sys.argv[2])

        check(sys.argv[3], run)
    else:
        import password_app

        password_app.main()
