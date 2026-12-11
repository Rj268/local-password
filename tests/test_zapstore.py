"""zapstore.yaml stays within the keys zsp accepts and matches the Play listing."""

import re
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - only some CI jobs have PyYAML
    yaml = None

ROOT = Path(__file__).resolve().parent.parent
FASTLANE = ROOT / "android" / "fastlane" / "metadata" / "android" / "en-US"

# Keys zsp 2.x accepts in zapstore.yaml. Any other key is an error there, and
# pubkey is deprecated: ownership is proven by the C1 proof instead.
ALLOWED = {
    "repository", "release_source", "release_filter", "match",
    "prerelease_channel", "channel", "name", "summary", "description",
    "license", "website", "tags", "icon", "images", "release_notes",
    "supported_nips", "min_allowed_version", "min_allowed_version_code",
    "metadata_sources",
}


@unittest.skipUnless(yaml, "PyYAML is not installed")
class ZapstoreConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = yaml.safe_load((ROOT / "zapstore.yaml").read_text(encoding="utf-8"))

    def test_only_keys_zsp_accepts(self):
        self.assertLessEqual(set(self.config), ALLOWED)

    def test_picks_only_the_android_apk_from_stable_tags(self):
        match = re.compile(self.config["match"])
        names = ["LocalPassword-1.37.0-android.apk", "LocalPassword-1.37.0-x86_64.AppImage",
                 "local-password_1.37.0_all.deb", "LocalPassword-windows.zip",
                 "LocalPassword-1.37.0-macos15-arm64.dmg", "SHA256SUMS.txt"]
        self.assertEqual([n for n in names if match.search(n)], ["LocalPassword-1.37.0-android.apk"])
        tags = re.compile(self.config["release_filter"])
        self.assertTrue(tags.search("v1.37.0"))
        self.assertFalse(tags.search("v1.38.0-rc1"))

    def test_text_matches_the_play_listing(self):
        self.assertEqual(self.config["summary"],
                         (FASTLANE / "short_description.txt").read_text(encoding="utf-8").strip())
        self.assertEqual(self.config["description"].strip(),
                         (FASTLANE / "full_description.txt").read_text(encoding="utf-8").strip())

    def test_screenshots_are_the_play_phone_screenshots(self):
        prefix = ("https://raw.githubusercontent.com/Rj268/local-password/main/"
                  "android/fastlane/metadata/android/en-US/images/phoneScreenshots/")
        for url in self.config["images"]:
            self.assertTrue(url.startswith(prefix), url)
            self.assertTrue((FASTLANE / "images" / "phoneScreenshots" / url[len(prefix):]).is_file(), url)


if __name__ == "__main__":
    unittest.main()
