"""The AutoFill extension inside the Mac app: passkeys and passwords in Safari and other apps.

The Swift side is built and run against the real Python bridge on the Mac runners
(packaging/macos/autofill/build.sh runs tools/check_autofill_bridge.py). These tests keep the
names both sides rely on in step, and check the signing setup, on every system.
"""
from __future__ import annotations

import plistlib
import re
import unittest
from pathlib import Path

import browser_bridge

ROOT = Path(__file__).resolve().parents[1]
AUTOFILL = ROOT / "packaging/macos/autofill"


def read(path: str | Path) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class AutoFillExtensionTests(unittest.TestCase):
    def test_the_messages_are_the_bridges_version_three(self) -> None:
        requests = read(AUTOFILL / "SystemRequests.swift")
        for action in browser_bridge.SYSTEM_ACTIONS:
            self.assertIn(f'"action": "{action}"', requests)
        sign_in = requests.split("static func signIn", 1)[1].split("static func create", 1)[0]
        keys = set(re.findall(r'"(\w+)":', sign_in))
        self.assertEqual(keys, browser_bridge.SYSTEM_GET_KEYS)
        create = requests.split("static func create", 1)[1].split("static func checkSignIn", 1)[0]
        self.assertEqual(set(re.findall(r'"(\w+)":', create)), browser_bridge.SYSTEM_CREATE_KEYS)
        self.assertIn(f"static let maxListed = {browser_bridge.MAX_LISTED_IDS}", requests)
        errors = set(re.findall(r'"(\w+)"', requests.split("static let passkeyErrors", 1)[1].split("]", 1)[0]))
        self.assertEqual(errors, set(browser_bridge.PASSKEY_ERRORS))

    def test_every_error_has_a_text_in_both_languages(self) -> None:
        texts = read(AUTOFILL / "Texts.swift")
        english = texts.split("static let english", 1)[1].split("static let spanish", 1)[0]
        spanish = texts.split("static let spanish", 1)[1].split("static func", 1)[0]
        english_keys = set(re.findall(r'^\s*"(\w+)":', english, re.M))
        self.assertEqual(english_keys, set(re.findall(r'^\s*"(\w+)":', spanish, re.M)))
        for error in browser_bridge.ERRORS + browser_bridge.PASSKEY_ERRORS + ("app_not_running",):
            if error != "cancelled":  # A cancel closes the sheet; nothing is shown.
                self.assertIn(error, english_keys)

    def test_the_bundle_is_a_credential_provider_for_passkeys_and_passwords(self) -> None:
        info = plistlib.loads((AUTOFILL / "Info.plist").read_bytes())
        extension = info["NSExtension"]
        self.assertEqual(extension["NSExtensionPointIdentifier"], "com.apple.authentication-services-credential-provider-ui")
        self.assertIn(f'@objc({extension["NSExtensionPrincipalClass"]})', read(AUTOFILL / "CredentialProviderViewController.swift"))
        self.assertEqual(extension["NSExtensionAttributes"]["ASCredentialProviderExtensionCapabilities"],
                         {"ProvidesPasswords": True, "ProvidesPasskeys": True,
                          "SupportsCredentialExchange": True, "SupportedCredentialExchangeVersions": ["1.0"]})
        self.assertEqual(info["CFBundleIdentifier"], "@APP_ID@.autofill")
        self.assertEqual(info["CFBundleExecutable"], "LocalPasswordAutoFill")
        self.assertEqual(info["CFBundlePackageType"], "XPC!")
        self.assertEqual(info[browser_bridge.APP_GROUP_KEY], "@GROUP@")
        self.assertEqual(info["LSMinimumSystemVersion"], "@MINIMUM@")
        self.assertIn("MINIMUM=14.0", read(AUTOFILL / "build.sh"))

    def test_the_extension_is_sandboxed_and_its_autofill_right_needs_the_profile(self) -> None:
        entitlements = plistlib.loads((AUTOFILL / "AutoFill.entitlements").read_bytes())
        self.assertEqual(entitlements, {
            "com.apple.security.app-sandbox": True,
            "com.apple.security.application-groups": ["@GROUP@"],
            "com.apple.developer.authentication-services.autofill-credential-provider": True,
            "com.apple.application-identifier": "@TEAM@.@APP_ID@.autofill",
            "com.apple.developer.team-identifier": "@TEAM@",
        })
        build = read(AUTOFILL / "build.sh")
        self.assertIn(f'PlugIns/{browser_bridge.AUTOFILL_EXTENSION}"', build)
        self.assertIn("check_autofill_bridge.py", build)
        self.assertIn("pluginkit -m", build)
        self.assertIn("packaging/macos/autofill/build.sh", read("packaging/macos/build.sh"))

    def test_signing_embeds_the_profile_or_leaves_the_extension_out(self) -> None:
        sign = read("packaging/macos/sign.sh")
        self.assertIn('"$autofill"/*|', sign)
        self.assertIn("embedded.provisionprofile", sign)
        self.assertIn("security cms -D", sign)
        self.assertIn('--entitlements "$autofill_entitlements" "$autofill"', sign)
        self.assertIn('rm -rf "$autofill"', sign)
        self.assertIn('LOCALPASSWORD_REQUIRE_AUTOFILL:-}" = 1', sign)
        # The app that holds the extension needs the AutoFill entitlement and its own profile too
        # (System Settings does not list the extension otherwise); the browser helper does not.
        self.assertIn('embed_profile MACOS_AUTOFILL_PROFILE "$autofill"', sign)
        self.assertIn('embed_profile MACOS_APP_PROFILE "$app"', sign)
        # macOS 15 keeps an app out of its group folder unless the profile allows the group.
        self.assertIn('profile_allows_group "$decoded" "$group" "$team"', sign)
        self.assertIn("com.apple.security.application-groups", sign)
        self.assertIn("Add :com.apple.developer.authentication-services.autofill-credential-provider bool true", sign)
        self.assertIn('--entitlements "$entitlements" "$app/Contents/MacOS/LocalPasswordBrowser"', sign)
        self.assertIn('--entitlements "$app_entitlements" "$app/Contents/MacOS/LocalPassword"', sign)
        self.assertIn('--entitlements "$app_entitlements" "$app"\n', sign)
        self.assertLess(sign.index('"$autofill"\n'), sign.index('--entitlements "$app_entitlements" "$app"\n'))
        for workflow in ("macos-dmg.yml", "macos-intel-monterey.yml"):
            text = read(f".github/workflows/{workflow}")
            with self.subTest(workflow=workflow):
                self.assertIn("MACOS_AUTOFILL_PROFILE: ${{ secrets.MACOS_AUTOFILL_PROFILE }}", text)
                self.assertEqual(text.count("MACOS_APP_PROFILE: ${{ secrets.MACOS_APP_PROFILE }}"),
                                 text.count("MACOS_AUTOFILL_PROFILE: ${{ secrets.MACOS_AUTOFILL_PROFILE }}"))
                self.assertIn("LOCALPASSWORD_REQUIRE_AUTOFILL: ${{ startsWith(github.ref, 'refs/tags/v') && '1' || '' }}", text)

    def test_the_extension_never_reads_the_vault(self) -> None:
        for path in AUTOFILL.glob("*.swift"):
            source = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                self.assertNotIn("saved.vault", source)
                self.assertNotIn("LocalPasswordKit", source)
                self.assertNotRegex(source, r"URLSession|NWConnection")


if __name__ == "__main__":
    unittest.main()
