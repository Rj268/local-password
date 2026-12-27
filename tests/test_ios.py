"""The iPhone app's files that are not Swift: data copies and the Xcode project settings."""

from __future__ import annotations

import json
import plistlib
import re
import unittest
from pathlib import Path

from tools import check_ios_signature

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ios/LocalPasswordKit"
APP = ROOT / "ios/App"
PROJECT = (APP / "LocalPassword.xcodeproj/project.pbxproj").read_text(encoding="utf-8")


class IosTests(unittest.TestCase):
    def test_word_list_copy_matches_the_root(self) -> None:
        for name in ("eff_large_wordlist.txt", "eff_large_wordlist.LICENSE.txt", "common_words.txt",
                     "common_words.LICENSE.txt"):
            with self.subTest(name=name):
                self.assertEqual(
                    (ROOT / name).read_bytes(), (KIT / "Sources/LocalPasswordKit/Resources" / name).read_bytes()
                )

    def test_import_help_and_activity_log_match_the_other_apps(self) -> None:
        import activity_log

        views = (APP / "LocalPassword/Views/ImportHelpView.swift").read_text(encoding="utf-8")
        android = ROOT / "android/app/src/main"
        kotlin = (android / "java/app/localpassword/ImportHelp.kt").read_text(encoding="utf-8")
        links = re.findall(r'"(https://[^"]+)"', kotlin)
        self.assertEqual(re.findall(r'"(https://[^"]+)"', views), links)
        steps = dict(re.findall(r'<string name="csv_steps_(\w+)">(.+)</string>',
                                (android / "res/values/strings.xml").read_text(encoding="utf-8")))
        self.assertEqual(re.findall(r'steps: "([^"]+)"', views), list(steps.values()))
        swift = (KIT / "Sources/LocalPasswordKit/Diagnostics.swift").read_text(encoding="utf-8")

        def values(name: str) -> set[str]:
            body = re.search(rf"enum {name}: String, CaseIterable {{(.+?)}}", swift, re.DOTALL).group(1)
            cases = re.sub(r"\bcase\b", ",", body).split(",")
            return {(case.split('"')[1] if '"' in case else case.strip()) for case in cases if case.strip()}

        self.assertEqual(values("Event"), set(activity_log.EVENTS))
        self.assertEqual(values("Count"), set(activity_log.COUNTS))

    def test_no_third_party_packages(self) -> None:
        self.assertNotIn("XCRemoteSwiftPackageReference", PROJECT)
        self.assertNotIn(".package(", (KIT / "Package.swift").read_text(encoding="utf-8"))
        self.assertFalse(
            (APP / "LocalPassword.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved").exists()
        )

    def test_project_settings(self) -> None:
        settings = dict(re.findall(r"^\t+(\w+) = (.+);$", PROJECT, flags=re.MULTILINE))
        self.assertIn("PRODUCT_BUNDLE_IDENTIFIER = app.localpassword;", PROJECT)
        self.assertIn("PRODUCT_BUNDLE_IDENTIFIER = app.localpassword.uitests;", PROJECT)
        self.assertIn("\t\t\t\tes,\n", PROJECT, "Spanish must be in knownRegions")
        self.assertEqual(settings["IPHONEOS_DEPLOYMENT_TARGET"], "17.0")
        self.assertIn("Face ID", settings["INFOPLIST_KEY_NSFaceIDUsageDescription"])
        # Each object id is defined once and every reference points at a defined object.
        defined = re.findall(r"^\t\t([0-9A-F]{24}) ", PROJECT, flags=re.MULTILINE)
        self.assertEqual(len(defined), len(set(defined)))
        self.assertLessEqual(set(re.findall(r"\b[0-9A-F]{24}\b", PROJECT)), set(defined))

    def test_every_sheet_has_the_privacy_cover(self) -> None:
        # A sheet is drawn above the cover of the view that opens it, so it showed in the app switcher.
        views = {path.name: path.read_text(encoding="utf-8") for path in (APP / "LocalPassword").rglob("*.swift")}
        self.assertIn(".coveredWhileAway()", views["RootView.swift"])
        cover = views.pop("PrivacyCover.swift")
        self.assertEqual(len(re.findall(r"\bsheet\(", cover)), cover.count("().coveredWhileAway()")
                         + cover.count("($0).coveredWhileAway()"))
        for name, source in views.items():
            with self.subTest(name=name):
                self.assertNotRegex(source, r"\.(sheet|fullScreenCover|popover)\b", "use coveredSheet")

    def test_archive_never_makes_a_certificate(self) -> None:
        # Signing the archive with the App Store Connect key made a certificate on every run.
        archive = (APP / "archive.sh").read_text(encoding="utf-8")
        self.assertIn("CODE_SIGN_IDENTITY=- AD_HOC_CODE_SIGNING_ALLOWED=YES", archive)
        self.assertNotIn("-allowProvisioningUpdates", archive)
        self.assertNotIn("-authenticationKey", archive)
        upload = (ROOT / ".github/workflows/ios-testflight.yml").read_text(encoding="utf-8")
        self.assertNotIn("xcodebuild archive", upload)
        # The key is written only after the archive, and the signed app is checked before the upload.
        steps = ("ios/App/archive.sh", "secrets.APPSTORE_KEY }}", "export_archive export",
                 "check_ios_signature.py --distribution", "export_archive upload")
        self.assertEqual([upload.index(step) for step in steps], sorted(upload.index(step) for step in steps))
        self.assertIn("ios/App/archive.sh", (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"))

    def test_signature_check_finds_lost_entitlements(self) -> None:
        for _, bundle_id, name in check_ios_signature.PARTS:
            with self.subTest(bundle_id=bundle_id):
                expected = plistlib.loads((APP / "Entitlements" / name).read_bytes())
                self.assertEqual(set(expected), {
                    "com.apple.developer.authentication-services.autofill-credential-provider",
                    "com.apple.security.application-groups",
                })

                def found(signed: dict, distribution: bool, bundle_id=bundle_id, expected=expected) -> int:
                    return len(check_ios_signature.problems(signed, expected, bundle_id, "TEAM", distribution))

                self.assertEqual(found({}, False), 2)
                self.assertEqual(found(expected, False), 0)
                ready = {**expected, "application-identifier": f"TEAM.{bundle_id}", "get-task-allow": False}
                self.assertEqual(found(ready, True), 0)
                self.assertEqual(found({**ready, "get-task-allow": True}, True), 1)
                self.assertEqual(found(expected, True), 1)

    def test_app_icon_is_one_opaque_1024_image(self) -> None:
        icon = APP / "LocalPassword/Assets.xcassets/AppIcon.appiconset"
        contents = json.loads((icon / "Contents.json").read_text(encoding="utf-8"))
        self.assertEqual([image["size"] for image in contents["images"]], ["1024x1024"])
        png = (icon / contents["images"][0]["filename"]).read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        width, height = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
        self.assertEqual((width, height), (1024, 1024))
        self.assertEqual(png[25], 2, "the App Store refuses icons with transparency: use RGB")

    def test_string_catalog_has_spanish_for_every_key(self) -> None:
        catalog = json.loads((APP / "Shared/Localizable.xcstrings").read_text(encoding="utf-8"))
        self.assertEqual(catalog["sourceLanguage"], "en")
        specifier = re.compile(r"%(?:\d+\$)?(lld|@)")
        for key, entry in catalog["strings"].items():
            with self.subTest(key=key):
                units = _units(entry["localizations"]["es"])
                if len(units) > 1:
                    # Plural forms: one number, and Spanish needs one, many and other.
                    self.assertEqual(sorted(units), ["many", "one", "other"])
                    self.assertEqual(specifier.findall(key), ["lld"])
                for unit in units.values():
                    self.assertEqual(unit["state"], "translated")
                    # The same values, in any order: %lld for numbers, %@ for text.
                    self.assertEqual(sorted(specifier.findall(key)), sorted(specifier.findall(unit["value"])))
                    if len(specifier.findall(key)) > 1:
                        self.assertNotRegex(unit["value"], r"%(lld|@)", "use %1$ and %2$ with two or more values")

    def test_every_vault_core_message_can_be_translated(self) -> None:
        # Messages thrown by LocalPasswordKit reach the screen through KitText.translate.
        catalog = json.loads((APP / "Shared/Localizable.xcstrings").read_text(encoding="utf-8"))["strings"]
        sources = "\n".join(
            path.read_text(encoding="utf-8") for path in (KIT / "Sources/LocalPasswordKit").glob("*.swift")
        )
        joined = re.sub(r'"\s*\n\s*\+\s*"', "", sources)
        messages = re.findall(r'(?:invalid\(\s*|return )"([A-Z][^"]*[.])"', joined)
        self.assertGreater(len(messages), 20)
        for message in messages:
            key = _numbers_as_specifiers(message)
            with self.subTest(message=message):
                self.assertIn(key, catalog)


def _units(localization: dict) -> dict:
    """A translation's text, or its plural forms by category."""
    if "stringUnit" in localization:
        return {"": localization["stringUnit"]}
    return {form: value["stringUnit"] for form, value in localization["variations"]["plural"].items()}


def _numbers_as_specifiers(message: str) -> str:
    """Swift interpolations, which are all whole numbers in these messages, as %lld."""
    out, index = "", 0
    while (start := message.find("\\(", index)) >= 0:
        depth, end = 0, start + 1
        for end in range(start + 1, len(message)):
            depth += {"(": 1, ")": -1}.get(message[end], 0)
            if depth == 0:
                break
        out += message[index:start] + "%lld"
        index = end + 1
    return out + message[index:]


if __name__ == "__main__":
    unittest.main()
