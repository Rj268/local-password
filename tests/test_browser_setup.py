"""Registering the browser fill helper, and the extension builds it is registered for."""

from __future__ import annotations

import base64
import hashlib
import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import browser_setup
import password_app

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "extensions"))

import build as extension_build  # noqa: E402
import register_host  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import check_browser_host  # noqa: E402


def places(root: Path, platform: str = "linux") -> browser_setup.Places:
    return browser_setup.Places(
        platform=platform,
        home=root / "home",
        config=root / "home" / ".config",
        local_app_data=root / "local",
        app_data=root / "roaming",
    )


class ManifestTests(unittest.TestCase):
    def test_a_released_app_allows_only_the_store_extension(self) -> None:
        chrome, firefox = browser_setup.BY_KEY["chrome"], browser_setup.BY_KEY["firefox"]
        for packaged in (patch.object(sys, "frozen", True, create=True),
                         patch.object(browser_setup, "LINUX_APP", str(ROOT))):
            with packaged:
                self.assertEqual(browser_setup.manifest(chrome, Path("/opt/host"))["allowed_origins"],
                                 ["chrome-extension://dmadlnapjlnlelfkemhlpomgnifffjkl/"])
                self.assertEqual(browser_setup.extension_ids(firefox), ["browser@localpassword.app"])
        self.assertIn(browser_setup.CHROMIUM_DEVELOPMENT_ID, browser_setup.extension_ids(chrome))

    def test_from_source_chromium_browsers_also_allow_the_development_extension(self) -> None:
        data = browser_setup.manifest(browser_setup.BY_KEY["chrome"], Path("/opt/host"))
        self.assertEqual(data["name"], "app.localpassword.browser")
        self.assertEqual(data["type"], "stdio")
        self.assertEqual(data["path"], browser_setup.written_path(Path("/opt/host"), sys.platform))
        self.assertEqual(data["allowed_origins"], [
            "chrome-extension://dmadlnapjlnlelfkemhlpomgnifffjkl/",
            f"chrome-extension://{browser_setup.CHROMIUM_DEVELOPMENT_ID}/",
        ])
        self.assertNotIn("allowed_extensions", data)

    def test_firefox_allows_its_fixed_id(self) -> None:
        data = browser_setup.manifest(browser_setup.BY_KEY["firefox"], Path("/opt/host"))
        self.assertEqual(data["allowed_extensions"], ["browser@localpassword.app"])
        self.assertNotIn("allowed_origins", data)

    def test_paths_follow_each_browser_and_platform(self) -> None:
        root = Path("/r")
        chrome, firefox, edge = (browser_setup.BY_KEY[key] for key in ("chrome", "firefox", "edge"))
        name = "app.localpassword.browser.json"
        self.assertEqual(
            browser_setup.manifest_path(chrome, places(root)),
            root / "home/.config/google-chrome/NativeMessagingHosts" / name,
        )
        self.assertEqual(
            browser_setup.manifest_path(firefox, places(root)), root / "home/.mozilla/native-messaging-hosts" / name
        )
        self.assertEqual(
            browser_setup.manifest_path(edge, places(root, "darwin")),
            root / "home/Library/Application Support/Microsoft Edge/NativeMessagingHosts" / name,
        )
        self.assertEqual(
            browser_setup.manifest_path(chrome, places(root, "win32")), root / "local/LocalPasswordBrowser/chrome" / name
        )
        self.assertEqual(
            browser_setup.registry_key(firefox), r"Software\Mozilla\NativeMessagingHosts\app.localpassword.browser"
        )
        self.assertEqual(browser_setup.profile_folder(firefox, places(root, "win32")), root / "roaming/Mozilla/Firefox")


class RegisterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        # resolve(): macOS temporary folders sit behind the /var → /private/var link.
        self.root = Path(self.directory.name).resolve()
        self.places = places(self.root)
        # Windows accepts only a .exe helper; elsewhere the name does not matter.
        self.host = self.root / "host.exe"
        self.host.write_text("#!/bin/sh\n", encoding="utf-8")
        self.host.chmod(self.host.stat().st_mode | stat.S_IXUSR)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_installed_browsers_are_the_ones_with_a_profile(self) -> None:
        self.assertEqual(browser_setup.installed(self.places), [])
        (self.root / "home/.config/BraveSoftware/Brave-Browser").mkdir(parents=True)
        (self.root / "home/.mozilla").mkdir(parents=True)
        self.assertEqual([b.key for b in browser_setup.installed(self.places)], ["brave", "firefox"])

    def test_register_and_remove(self) -> None:
        brave = browser_setup.BY_KEY["brave"]
        path = browser_setup.register(brave, self.host, places=self.places)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["path"], browser_setup.written_path(self.host, sys.platform))
        self.assertEqual(browser_setup.registered(self.places), [brave])
        self.assertEqual(browser_setup.registered_host(brave, self.places), self.host)
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name], "no temporary file is left behind")
        browser_setup.unregister(brave, places=self.places)
        self.assertEqual(browser_setup.registered(self.places), [])
        browser_setup.unregister(brave, places=self.places)

    def test_removing_the_last_browser_on_windows_leaves_no_folder(self) -> None:
        places = browser_setup.Places("win32", self.root, self.root, self.root / "Local", self.root / "Roaming")
        with patch.dict(sys.modules, winreg=MagicMock()):
            for key in ("chrome", "edge"):
                browser_setup.register(browser_setup.BY_KEY[key], self.host, places=places)
            browser_setup.unregister(browser_setup.BY_KEY["chrome"], places=places)
            folder = places.local_app_data / "LocalPasswordBrowser"
            self.assertEqual([p.name for p in folder.iterdir()], ["edge"])
            browser_setup.unregister(browser_setup.BY_KEY["edge"], places=places)
        self.assertFalse(folder.exists())
        self.assertTrue(places.local_app_data.is_dir())

    def test_windows_paths_are_written_with_backslashes(self) -> None:
        # MSYS2's Python uses / when MSYSTEM is set; Firefox refuses to open such a path.
        host = Path("C:/Users/x/AppData/Local/Microsoft/WindowsApps/LocalPasswordBrowser.exe")
        written = r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\LocalPasswordBrowser.exe"
        with patch.object(browser_setup.sys, "platform", "win32"):
            self.assertEqual(browser_setup.manifest(browser_setup.BY_KEY["firefox"], host)["path"], written)
        self.assertEqual(browser_setup.written_path(Path("/opt/x"), "linux"), str(Path("/opt/x")))
        winreg = MagicMock()
        places = browser_setup.Places("win32", self.root, self.root, self.root / "Local", self.root / "Roaming")
        with patch.dict(sys.modules, winreg=winreg):
            browser_setup.register(browser_setup.BY_KEY["firefox"], host, places=places)
        self.assertNotIn("/", winreg.SetValueEx.call_args.args[-1])

    def test_bundled_host_is_found_next_to_a_frozen_app(self) -> None:
        name = browser_setup.HOST_NAMES.get(sys.platform, browser_setup.DEFAULT_HOST_NAME)
        executable = self.root / "LocalPassword"
        self.assertIsNone(browser_setup.bundled_host(frozen=True, executable=str(executable)))
        (self.root / name).write_text("", encoding="utf-8")
        (self.root / name).chmod(0o755)
        self.assertEqual(browser_setup.bundled_host(frozen=True, executable=str(executable)), self.root / name)

    @unittest.skipIf(sys.platform == "win32", "AppImages are Linux only")
    def test_an_appimage_gets_a_fixed_launcher_that_follows_it(self) -> None:
        import os
        import subprocess

        image = self.root / "My Apps" / "Local Password's.AppImage"
        image.parent.mkdir()
        image.write_text('#!/bin/sh\nprintf "%s|" "$@"\n', encoding="utf-8")
        image.chmod(0o755)
        data = self.root / "data"
        launcher = browser_setup.appimage_host(str(image), data)
        self.assertEqual(launcher, data / "local-password" / "local-password-browser-host")
        self.assertEqual(stat.S_IMODE(launcher.stat().st_mode), 0o700)
        run = subprocess.run([str(launcher), "chrome-extension://abc/"], capture_output=True, text=True, check=True)
        self.assertEqual(run.stdout, "--browser-host|chrome-extension://abc/|")
        moved = self.root / "Moved.AppImage"
        os.replace(image, moved)
        self.assertEqual(browser_setup.appimage_host(str(moved), data), launcher)
        self.assertIn(str(moved), launcher.read_text(encoding="utf-8"))
        with patch.dict(os.environ, {"APPIMAGE": str(moved), "XDG_DATA_HOME": str(data)}), patch.object(sys, "platform", "linux"):
            self.assertEqual(browser_setup.bundled_host(frozen=True, executable="/tmp/.mount_x/usr/lib/LocalPassword"), launcher)

    def test_command_line_registers_with_a_given_host(self) -> None:
        with patch.object(browser_setup.Places, "current", return_value=self.places), patch("builtins.print"):
            register_host.main(["--browser", "chrome", "--host", str(self.host)])
            self.assertEqual([b.key for b in browser_setup.registered(self.places)], ["chrome"])
            with self.assertRaises(SystemExit), patch("sys.stderr"):
                register_host.main(["--browser", "chrome", "--host", str(self.host), "--extension-id", "not-an-id"])
            register_host.main(["--browser", "chrome", "--remove"])
        self.assertEqual(browser_setup.registered(self.places), [])


class HostCheckTests(unittest.TestCase):
    def test_the_build_check_accepts_the_helper_from_source(self) -> None:
        reply = check_browser_host.check([sys.executable, str(ROOT / "browser_native.py")])
        self.assertEqual(reply, {"ok": False, "error": "request_failed"})

    def test_the_build_check_refuses_a_helper_that_does_not_answer(self) -> None:
        with self.assertRaises(SystemExit):
            check_browser_host.check([sys.executable, "-c", "pass"])

    def test_windows_and_macos_builds_put_the_helper_next_to_the_app(self) -> None:
        windows = (ROOT / "packaging/windows/build.sh").read_text(encoding="utf-8")
        self.assertIn("extensions/build_native_host.py", windows)
        self.assertIn('"$DEST/LocalPasswordBrowser.exe"', windows)
        spec = (ROOT / "packaging/macos/LocalPassword.spec").read_text(encoding="utf-8")
        self.assertIn("name='LocalPasswordBrowser'", spec)
        self.assertIn("COLLECT(exe, host,", spec)
        self.assertIn("check_browser_host.py", (ROOT / "packaging/macos/build.sh").read_text(encoding="utf-8"))
        self.assertIn("check_browser_host.py", (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"))


class ExtensionBuildTests(unittest.TestCase):
    def test_extension_carries_the_app_version(self) -> None:
        self.assertEqual(extension_build.VERSION, password_app.APP_VERSION)

    def test_development_key_gives_the_id_the_app_registers(self) -> None:
        digest = hashlib.sha256(base64.b64decode(extension_build.DEVELOPMENT_KEY)).hexdigest()[:32]
        self.assertEqual("".join("abcdefghijklmnop"[int(c, 16)] for c in digest), browser_setup.CHROMIUM_DEVELOPMENT_ID)

    def test_only_the_development_build_has_the_key(self) -> None:
        self.assertEqual(extension_build.manifest("chromium")["key"], extension_build.DEVELOPMENT_KEY)
        self.assertNotIn("key", extension_build.manifest("chromium", store=True))
        self.assertNotIn("key", extension_build.manifest("firefox"))

    def test_store_ids_are_well_formed(self) -> None:
        for value in (browser_setup.CHROMIUM_DEVELOPMENT_ID, *browser_setup.CHROMIUM_STORE_IDS):
            self.assertTrue(browser_setup.valid_chromium_id(value), value)
        # The Chrome Web Store listing's ID, allowed alongside the development build.
        self.assertIn("dmadlnapjlnlelfkemhlpomgnifffjkl", browser_setup.CHROMIUM_STORE_IDS)
        self.assertEqual(len(set(browser_setup.CHROMIUM_STORE_IDS)), len(browser_setup.CHROMIUM_STORE_IDS))


if __name__ == "__main__":
    unittest.main()
