"""The Windows build installs like a normal Start-menu app."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import password_app

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "packaging" / "windows"


class WindowsInstallTests(unittest.TestCase):
    def test_installer_registers_a_start_menu_app(self) -> None:
        script = (WINDOWS / "install.ps1").read_text(encoding="utf-8")
        self.assertIn(r"Programs\Local Password", script)
        self.assertIn(r"Start Menu\Programs\Local Password.lnk", script)
        self.assertIn("Desktop", script)
        self.assertIn("Uninstall\\LocalPassword", script)
        self.assertIn("LocalPassword.exe", script)
        command = (WINDOWS / "Install Local Password.cmd").read_bytes()
        self.assertIn(b"\r\n", command)
        self.assertIn(b"install.ps1", command)

    def test_build_puts_the_installer_in_the_zip(self) -> None:
        script = (WINDOWS / "build.sh").read_text(encoding="utf-8")
        self.assertIn('"$ROOT/packaging/windows/install.ps1" > "$ROOT/dist/windows/install.ps1"', script)
        self.assertIn("Install Local Password.cmd", script)

    def test_windows_shows_the_version_that_was_built(self) -> None:
        installer = (WINDOWS / "install.ps1").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\d+\.\d+\.\d+", installer), [], "a version written here is wrong at the next release")
        self.assertEqual(installer.count("@VERSION@"), 1)
        self.assertIn("-Name DisplayVersion -Value $version", installer)
        build = (WINDOWS / "build.sh").read_text(encoding="utf-8")
        found = re.search(r"^VERSION=\$\(sed -n '(.+)' \"\$ROOT/password_app\.py\"\)$", build, re.MULTILINE)
        assert found is not None
        self.assertIn('sed "s/@VERSION@/$VERSION/"', build)
        if sys.platform != "win32" and shutil.which("sed"):  # On Windows, the real build runs it.
            for newline in ("\n", "\r\n"):  # Windows checks files out with CRLF.
                source = (ROOT / "password_app.py").read_text(encoding="utf-8").replace("\n", newline)
                version = subprocess.run(["sed", "-n", found[1]], input=source.encode(), capture_output=True, check=True)
                self.assertEqual(version.stdout.decode().strip("\n"), password_app.APP_VERSION)

    def test_every_build_installs_the_zip_on_windows_and_removes_it(self) -> None:
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertIn("packaging/windows/test_install.ps1", workflow)

    def test_the_installed_app_has_to_save_and_open_a_vault(self) -> None:
        build = (WINDOWS / "build.sh").read_text(encoding="utf-8")
        self.assertIn('  "$WINROOT/packaging/windows/main.py"\n', build)
        self.assertIn('--paths "$WINROOT/packaging/macos"', build)
        self.assertIn("--hidden-import launcher ", build)
        for script in (WINDOWS / "test_install.ps1", WINDOWS / "msix" / "test_msix.ps1"):
            with self.subTest(script=script.name):
                self.assertIn("--self-test", script.read_text(encoding="utf-8"))
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertIn("packaging/windows/msix/test_msix.ps1", workflow)

    def test_a_failed_self_test_ends_with_an_error_and_says_why(self) -> None:
        # The .exe has no console: whoever runs it sees only the exit code and these files.
        for name, body, code in (("passes", "print('step'); open(path, 'w').write('passed')", 0),
                                 ("fails", "print('step'); open(path, 'w').write('passed'); raise ValueError('boom')", 1)):
            with self.subTest(name), tempfile.TemporaryDirectory(prefix="self test ") as folder:
                (Path(folder) / "launcher.py").write_text(f"def self_test(path):\n    {body}\n", encoding="utf-8")
                report = Path(folder) / "report.json"
                run = subprocess.run(
                    [sys.executable, str(WINDOWS / "main.py"), "--self-test", str(report)],
                    env={**os.environ, "PYTHONPATH": folder}, capture_output=True, text=True, timeout=60, check=False,
                )
                self.assertEqual((run.returncode, run.stdout, run.stderr), (code, "", ""))
                self.assertEqual(Path(f"{report}.log").read_text(encoding="utf-8"), "step\n")
                self.assertEqual(report.read_text(encoding="utf-8").splitlines()[-1], "ValueError: boom" if code else "passed")

    def test_taskbar_id_is_skipped_off_windows(self) -> None:
        with patch.object(password_app.sys, "platform", "linux"):
            password_app.set_windows_app_id()
