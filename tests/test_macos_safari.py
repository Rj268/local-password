"""The Safari extension inside the Mac app, and Developer ID signing of the Mac builds.

The Swift side is built and run against the real Python bridge on the Mac runners
(packaging/macos/safari/build.sh runs tools/check_safari_bridge.py). These tests keep the
names both sides rely on in step, and check the signing setup, on every system.
"""
from __future__ import annotations

import multiprocessing.connection as mp
import plistlib
import re
import sys
import unittest
from pathlib import Path

import browser_bridge

ROOT = Path(__file__).resolve().parents[1]
SAFARI = ROOT / "packaging/macos/safari"


def read(path: str | Path) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def swift_string(source: str, name: str) -> str:
    match = re.search(rf'static let {name} = (?:Data\()?"([^"]*)"', source)
    assert match, name
    return match.group(1)


class SafariExtensionTests(unittest.TestCase):
    def test_the_swift_client_uses_the_bridge_names_and_limits(self) -> None:
        client = read(SAFARI / "BridgeClient.swift")
        self.assertEqual(swift_string(client, "socketName"), browser_bridge.SOCKET_NAME)
        self.assertEqual(swift_string(client, "keyName"), browser_bridge.KEY_NAME)
        self.assertIn(f"static let maxRequest = {browser_bridge.MAX_REQUEST // 1024} * 1024", client)
        self.assertEqual(browser_bridge.MAX_RESPONSE, 1024 * 1024)
        self.assertIn("static let maxResponse = 1024 * 1024", client)
        self.assertIn(f"static let replySeconds = {browser_bridge.REQUEST_SECONDS}", client)
        errors = set(re.findall(r'"(\w+)"', client.split("static let errors", 1)[1].split("]", 1)[0]))
        self.assertEqual(errors, set(browser_bridge.ERRORS))

    def test_the_swift_handshake_is_pythons(self) -> None:
        # The handshake of Python 3.12 and later, which both Mac builds bundle.
        client = read(SAFARI / "BridgeClient.swift")
        self.assertEqual(swift_string(client, "challenge"), "#CHALLENGE#")
        self.assertEqual(swift_string(client, "welcome"), "#WELCOME#")
        self.assertEqual(swift_string(client, "failure"), "#FAILURE#")
        self.assertEqual(swift_string(client, "digest"), "{sha256}")
        self.assertIn("static let randomLength = 40", client)
        if sys.version_info >= (3, 12):
            self.assertEqual(mp._CHALLENGE, b"#CHALLENGE#")
            self.assertEqual(mp._WELCOME, b"#WELCOME#")
            self.assertEqual(mp._FAILURE, b"#FAILURE#")
            self.assertEqual(mp.MESSAGE_LENGTH, 40)

    def test_the_extension_bundle_names_its_handler_and_the_app_group(self) -> None:
        handler = read(SAFARI / "SafariWebExtensionHandler.swift")
        info = plistlib.loads((SAFARI / "Info.plist").read_bytes())
        extension = info["NSExtension"]
        self.assertEqual(extension["NSExtensionPointIdentifier"], "com.apple.Safari.web-extension")
        self.assertIn(f'@objc({extension["NSExtensionPrincipalClass"]})', handler)
        self.assertEqual(info["CFBundlePackageType"], "XPC!")
        self.assertEqual(info["CFBundleIdentifier"], "@APP_ID@.safari")
        self.assertEqual(info[browser_bridge.APP_GROUP_KEY], "@GROUP@")
        self.assertIn(f'"{browser_bridge.APP_GROUP_KEY}"', handler)

    def test_the_extension_is_sandboxed_with_only_the_app_group(self) -> None:
        entitlements = plistlib.loads((SAFARI / "Extension.entitlements").read_bytes())
        self.assertEqual(entitlements, {
            "com.apple.security.app-sandbox": True,
            "com.apple.security.application-groups": ["@GROUP@"],
        })

    def test_the_build_uses_the_names_the_app_looks_for(self) -> None:
        build = read(SAFARI / "build.sh")
        self.assertIn(f'PlugIns/{browser_bridge.SAFARI_EXTENSION}"', build)
        self.assertIn(f"Add :{browser_bridge.APP_GROUP_KEY} string", build)
        self.assertIn('GROUP="$TEAM_ID.app.localpassword"', build)
        self.assertTrue(browser_bridge.APP_GROUP.fullmatch("ABCDE12345.app.localpassword"))
        self.assertIn("check_safari_bridge.py", build)
        self.assertIn("pluginkit -m", build)
        self.assertIn("packaging/macos/safari/build.sh", read("packaging/macos/build.sh"))

    def test_the_team_id_file_when_present_is_one_team_id(self) -> None:
        path = ROOT / "packaging/macos/apple-team-id.txt"
        if path.exists():
            self.assertRegex(path.read_text(encoding="ascii"), r"^[A-Z0-9]{10}\n?$")

    def test_the_popup_explains_a_closed_app(self) -> None:
        self.assertIn('app_not_running: "errorAppNotRunning"', read("extensions/shared/popup.js"))

    def test_safari_never_asks_for_the_helper_the_other_browsers_need(self) -> None:
        # Safari has no browser bridge to install: a failed native message means the app.
        popup = read("extensions/shared/popup.js")
        self.assertIn('safari_unreachable: "errorSafariUnreachable"', popup)
        self.assertIn('(SAFARI ? "errorSafariUnreachable" : "popupNoBridge")', popup)
        self.assertIn('error: "safari_unreachable"', read("extensions/shared/background.js"))
        for language in ("en", "es"):
            self.assertIn('"errorSafariUnreachable"', read(f"extensions/_locales/{language}/messages.json"))


class SigningTests(unittest.TestCase):
    def test_only_release_builds_load_the_certificate_and_always_remove_it(self) -> None:
        for workflow in ("macos-dmg.yml", "macos-intel-monterey.yml"):
            text = read(f".github/workflows/{workflow}")
            with self.subTest(workflow=workflow):
                self.assertIn("&& 'macos-release' || ''", text)
                load = text.split("- name: Load the Developer ID certificate", 1)[1].split("- name:", 1)[0]
                self.assertIn("if: startsWith(github.ref, 'refs/tags/v') || github.event_name == 'workflow_dispatch'", load)
                self.assertIn("secrets.MACOS_CERTIFICATE }}", load)
                self.assertIn("load_certificate.sh", load)
                for name in ("NOTARY_KEY", "NOTARY_KEY_ID", "NOTARY_ISSUER_ID"):
                    self.assertIn(f"{name}: ${{{{ secrets.{name} }}}}", text)
                remove = text.split("- name: Remove the signing keychain", 1)[1].split("- name:", 1)[0]
                self.assertIn("if: always()", remove)
                self.assertIn("security delete-keychain", remove)

    def test_signing_is_inside_out_and_never_deep(self) -> None:
        sign = read("packaging/macos/sign.sh")
        self.assertNotRegex(sign, r"codesign [^\n]*--deep[^\n]*--sign")
        self.assertIn("--options runtime", sign)
        self.assertIn("--timestamp", sign)
        # The extension keeps its sandbox; the app's entitlements never reach it.
        self.assertIn('--entitlements "$extension_entitlements" "$appex"', sign)
        self.assertIn('"$appex"/*|', sign)
        self.assertLess(sign.index('"$appex"\n'), sign.index('--entitlements "$app_entitlements" "$app"\n'))

    def test_a_signed_build_must_be_notarized(self) -> None:
        sign = read("packaging/macos/sign.sh")
        dmg = sign.split("notarize_dmg() {", 1)[1]
        self.assertIn("NOTARY_KEY:?", dmg)
        self.assertIn("notarytool submit", dmg)
        self.assertIn("stapler staple", dmg)
        self.assertIn('rm -f "$key"', dmg)
        build = read("packaging/macos/build.sh")
        self.assertIn('sign.sh app "$APP"', build)
        self.assertIn('sign.sh dmg "$DMG"', build)
        # The smoke test runs the signed, notarized copy from the disk image.
        self.assertLess(build.index('sign.sh dmg "$DMG"'), build.index("--self-test"))

    def test_the_app_entitlements_are_few(self) -> None:
        entitlements = plistlib.loads((ROOT / "packaging/macos/LocalPassword.entitlements").read_bytes())
        self.assertEqual(set(entitlements), {
            "com.apple.security.cs.allow-unsigned-executable-memory",
            "com.apple.security.application-groups",
        })

    def test_the_certificate_never_lands_in_the_build(self) -> None:
        load = read("packaging/macos/load_certificate.sh")
        self.assertIn('trap \'rm -f "$certificate"\' EXIT', load)
        self.assertIn('certificate="$RUNNER_TEMP/', load)
        self.assertIn("openssl rand", load)


if __name__ == "__main__":
    unittest.main()
