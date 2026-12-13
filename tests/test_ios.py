"""The iPhone app's files that are not Swift: data copies and the Xcode project settings."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ios/LocalPasswordKit"
APP = ROOT / "ios/App"
PROJECT = (APP / "LocalPassword.xcodeproj/project.pbxproj").read_text(encoding="utf-8")


class IosTests(unittest.TestCase):
    def test_word_list_copy_matches_the_root(self) -> None:
        for name in ("eff_large_wordlist.txt", "eff_large_wordlist.LICENSE.txt"):
            with self.subTest(name=name):
                self.assertEqual((ROOT / name).read_bytes(),
                                 (KIT / "Sources/LocalPasswordKit/Resources" / name).read_bytes())

    def test_no_third_party_packages(self) -> None:
        self.assertNotIn("XCRemoteSwiftPackageReference", PROJECT)
        self.assertNotIn(".package(", (KIT / "Package.swift").read_text(encoding="utf-8"))
        self.assertFalse((APP / "LocalPassword.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved").exists())

    def test_project_settings(self) -> None:
        settings = dict(re.findall(r"^\t+(\w+) = (.+);$", PROJECT, flags=re.MULTILINE))
        self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "app.localpassword")
        self.assertEqual(settings["IPHONEOS_DEPLOYMENT_TARGET"], "17.0")
        self.assertIn("Face ID", settings["INFOPLIST_KEY_NSFaceIDUsageDescription"])
        # Each object id is defined once and every reference points at a defined object.
        defined = re.findall(r"^\t\t([0-9A-F]{24}) ", PROJECT, flags=re.MULTILINE)
        self.assertEqual(len(defined), len(set(defined)))
        self.assertLessEqual(set(re.findall(r"\b[0-9A-F]{24}\b", PROJECT)), set(defined))

    def test_app_icon_is_one_opaque_1024_image(self) -> None:
        icon = APP / "LocalPassword/Assets.xcassets/AppIcon.appiconset"
        contents = json.loads((icon / "Contents.json").read_text(encoding="utf-8"))
        self.assertEqual([image["size"] for image in contents["images"]], ["1024x1024"])
        png = (icon / contents["images"][0]["filename"]).read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        width, height = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
        self.assertEqual((width, height), (1024, 1024))
        self.assertEqual(png[25], 2, "the App Store refuses icons with transparency: use RGB")


if __name__ == "__main__":
    unittest.main()
