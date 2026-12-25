"""Set-up links websites open for two-factor sign-in, and how each system knows to give them to this app."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import browser_bridge as bridge
import setup_links

ROOT = Path(__file__).resolve().parents[1]
LINK = "otpauth://totp/Site:alex?secret=JBSWY3DPEHPK3PXP&issuer=Site"


class ArgumentTests(unittest.TestCase):
    def test_only_a_lone_set_up_link_counts(self) -> None:
        self.assertEqual(setup_links.from_arguments([LINK]), LINK)
        self.assertEqual(setup_links.from_arguments([LINK.replace("otpauth", "OTPAUTH")])[:7], "OTPAUTH")
        for arguments in ([], [LINK, LINK], ["https://example.com"], ["--self-test"], ["otpauth:totp"], [LINK + "a" * 8000]):
            with self.subTest(arguments=arguments):
                self.assertIsNone(setup_links.from_arguments(arguments))


class HandOverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.folder, ignore_errors=True))
        self.calls: list = []

    def serve(self, *, system: bool = False, answer=None) -> bridge.BridgeServer:
        def handle(request):
            self.calls.append(request)
            return answer or {"ok": True}

        server = bridge.BridgeServer(self.folder, handle, system=system)
        self.assertTrue(server.start())
        self.addCleanup(server.stop)
        return server

    def test_the_open_app_gets_the_link(self) -> None:
        self.serve()
        self.assertTrue(setup_links.hand_over(LINK, self.folder))
        self.assertEqual(self.calls, [bridge.SetupLink(LINK)])

    def test_it_does_not_wait_for_a_browser_request(self) -> None:
        server = self.serve()
        with server._busy:
            self.assertTrue(setup_links.hand_over(LINK, self.folder))

    def test_nobody_listening(self) -> None:
        self.assertFalse(setup_links.hand_over(LINK, self.folder))

    def test_the_mac_app_group_listener_refuses_links(self) -> None:
        self.serve(system=True)
        self.assertFalse(setup_links.hand_over(LINK, self.folder))
        self.assertEqual(self.calls, [])

    def test_a_browser_cannot_send_one(self) -> None:
        message = bridge.message_for(bridge.SetupLink(LINK))
        with self.assertRaises(ValueError):
            bridge.parse_message(message)
        self.assertEqual(bridge.parse_message(message, links=True), bridge.SetupLink(LINK))
        for changed in ({"link": "https://example.com"}, {"link": 5}, {"extra": 1}):
            with self.assertRaises(ValueError):
                bridge.parse_message({**message, **changed}, links=True)

    @unittest.skipIf(sys.platform == "darwin", "macOS has the real thing")
    def test_no_mac_listener_elsewhere(self) -> None:
        self.assertFalse(setup_links.listen_on_mac(lambda _link: None, lambda: None))
        with mock.patch.object(sys, "platform", "darwin"), mock.patch("macos_objc.load", return_value=None):
            self.assertFalse(setup_links.listen_on_mac(lambda _link: None, lambda: None))


class RegistrationTests(unittest.TestCase):
    """Set Up Codes In on a Mac, and what the other systems call it."""

    def text(self, path: str) -> str:
        return (ROOT / path).read_text(encoding="utf-8")

    def test_linux(self) -> None:
        entry = self.text("packaging/local-password.desktop")
        self.assertIn("MimeType=x-scheme-handler/otpauth;", entry)
        self.assertIn("Exec=local-password %u\n", entry)
        self.assertIn('"$@"', self.text("packaging/local-password"))
        self.assertIn("Exec=LocalPassword %u", self.text("packaging/appimage/build.sh"))

    def test_mac(self) -> None:
        self.assertIn("'CFBundleURLSchemes': ['otpauth']", self.text("packaging/macos/LocalPassword.spec"))
        self.assertIn("open urls: [URL]", self.text("packaging/macos/transfer/Transfer.swift"))

    def test_windows(self) -> None:
        script = self.text("packaging/windows/install.ps1")
        install, uninstall = script.split("$uninstallPath = Join-Path")[1], script.split("$uninstall = @'")[1].split("\n'@")[0]
        for key in (r"Software\Classes\LocalPassword.SetupLink", r"Software\Classes\otpauth",
                    r"Software\RegisteredApplications", r"Software\LocalPassword"):
            self.assertIn(key, install)
            self.assertIn(key, uninstall)
        # Another app's links are left alone, both ways.
        self.assertIn(r'if (-not (Test-Path -LiteralPath "HKCU:\Software\Classes\otpauth"))', install)
        self.assertIn(r'-like "*Programs\Local Password\LocalPassword.exe*"', uninstall)
        manifest = self.text("packaging/windows/msix/AppxManifest.xml.in")
        self.assertIn('<uap3:Protocol Name="otpauth" Parameters="&quot;%1&quot;"/>', manifest)


if __name__ == "__main__":
    unittest.main()
