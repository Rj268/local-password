"""Store-ready browser extension packages and the store listing texts."""

from __future__ import annotations

import importlib.util
import json
import re
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAY = ROOT / "android/fastlane/metadata/android"
LISTING = ROOT / "extensions/store/listing"


def load_builder():
    spec = importlib.util.spec_from_file_location("extension_build", ROOT / "extensions/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def is_24_bit_rgb(data: bytes) -> bool:
    """Play and the Chrome Web Store want 24-bit PNGs without alpha for these images."""
    return data[24] == 8 and data[25] == 2


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


class ExtensionPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.build = load_builder()
        cls.directory = tempfile.TemporaryDirectory()
        cls.output = Path(cls.directory.name)
        cls.build.build(cls.output)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.directory.cleanup()

    def store_zip(self, browser: str) -> zipfile.ZipFile:
        return zipfile.ZipFile(self.output / "store" / f"local-password-{browser}-{self.build.VERSION}.zip")

    def test_store_zips_hold_exactly_the_listed_files(self) -> None:
        expected = {
            "manifest.json", "LICENSE", "background.js", "popup.html", "popup.css", "popup.js",
            "passkeys-page.js", "passkeys-relay.js",
            "_locales/en/messages.json", "_locales/es/messages.json",
            "icons/icon-16.png", "icons/icon-32.png", "icons/icon-48.png", "icons/icon-128.png",
        }
        for browser in self.build.BROWSERS:
            with self.subTest(browser=browser), self.store_zip(browser) as archive:
                self.assertEqual(set(archive.namelist()), expected)
                self.assertEqual(archive.read("background.js"), (ROOT / "extensions/shared/background.js").read_bytes())

    def test_the_same_sources_give_byte_identical_zips(self) -> None:
        with tempfile.TemporaryDirectory() as again:
            self.build.build(Path(again))
            for browser in self.build.BROWSERS:
                name = f"store/local-password-{browser}-{self.build.VERSION}.zip"
                self.assertEqual((self.output / name).read_bytes(), (Path(again) / name).read_bytes())

    def test_manifests_keep_the_same_narrow_permissions_and_firefox_id(self) -> None:
        for browser in self.build.BROWSERS:
            with self.subTest(browser=browser), self.store_zip(browser) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(manifest["manifest_version"], 3)
                self.assertEqual(manifest["version"], self.build.VERSION)
                self.assertEqual(manifest["permissions"], ["activeTab", "scripting", "nativeMessaging"])
                self.assertNotIn("host_permissions", manifest)
                # Access to all sites is only optional, asked for when the user turns on passkeys.
                self.assertEqual(manifest["optional_host_permissions"], ["https://*/*", "http://localhost/*"])
                self.assertNotIn("content_scripts", manifest)
                self.assertEqual(manifest["default_locale"], "en")
        with self.store_zip("firefox") as archive:
            gecko = json.loads(archive.read("manifest.json"))["browser_specific_settings"]["gecko"]
        self.assertEqual(gecko["id"], "browser@localpassword.app")
        self.assertEqual(gecko["data_collection_permissions"], {"required": ["none"]})
        # data_collection_permissions needs Firefox 140 on desktop.
        self.assertEqual(gecko["strict_min_version"], "140.0")

    def test_icons_have_their_declared_sizes(self) -> None:
        with self.store_zip("chromium") as archive:
            manifest = json.loads(archive.read("manifest.json"))
            declared = {**manifest["icons"], **manifest["action"]["default_icon"]}
            for size, name in declared.items():
                self.assertEqual(png_size(archive.read(name)), (int(size), int(size)))

    def test_every_manifest_message_exists_in_every_locale_within_store_limits(self) -> None:
        with self.store_zip("chromium") as archive:
            manifest = archive.read("manifest.json").decode()
            keys = set(re.findall(r"__MSG_(\w+)__", manifest))
            self.assertEqual(keys, {"extName", "extDescription"})
            for locale in self.build.LOCALES:
                messages = json.loads(archive.read(f"_locales/{locale}/messages.json"))
                with self.subTest(locale=locale):
                    self.assertLessEqual(keys, set(messages))
                    self.assertLessEqual(len(messages["extName"]["message"]), 45)
                    self.assertLessEqual(len(messages["extDescription"]["message"]), 132)

    def test_no_remote_code_or_network_requests(self) -> None:
        with self.store_zip("chromium") as archive:
            for name in ("background.js", "popup.js", "popup.html", "passkeys-page.js", "passkeys-relay.js"):
                source = archive.read(name).decode()
                with self.subTest(name=name):
                    self.assertNotRegex(source, r"\beval\(|new Function|fetch\(|XMLHttpRequest|WebSocket|importScripts")
                    self.assertNotRegex(source, r"<script[^>]+src=[\"']https?:")

    def test_development_zip_matches_the_store_zip_apart_from_the_chromium_key(self) -> None:
        for browser in self.build.BROWSERS:
            development = self.output / f"local-password-{browser}-development.zip"
            store = self.output / "store" / f"local-password-{browser}-{self.build.VERSION}.zip"
            self.assertTrue((self.output / browser / "manifest.json").is_file())
            if browser != "chromium":
                self.assertEqual(development.read_bytes(), store.read_bytes())
                continue
            # Only the development build carries the public key that fixes its ID.
            with zipfile.ZipFile(development) as left, zipfile.ZipFile(store) as right:
                self.assertEqual(left.namelist(), right.namelist())
                for name in left.namelist():
                    if name != "manifest.json":
                        self.assertEqual(left.read(name), right.read(name), name)
                manifest = json.loads(left.read("manifest.json"))
                self.assertEqual(manifest.pop("key"), self.build.DEVELOPMENT_KEY)
                self.assertEqual(manifest, json.loads(right.read("manifest.json")))


    def test_safari_folder_has_the_same_files_and_permissions_without_store_settings(self) -> None:
        folder = self.output / self.build.SAFARI
        names = {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()}
        with self.store_zip("firefox") as archive:
            self.assertEqual(names, set(archive.namelist()))
            for name in names - {"manifest.json"}:
                self.assertEqual((folder / name).read_bytes(), archive.read(name), name)
            firefox = json.loads(archive.read("manifest.json"))
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        firefox.pop("browser_specific_settings")
        self.assertEqual(manifest, firefox)
        self.assertFalse(list(self.output.glob("**/*safari*.zip")))


class ListingTextTests(unittest.TestCase):
    def test_play_listing_fits_play_limits_in_each_language(self) -> None:
        locales = sorted(path.name for path in PLAY.iterdir() if path.is_dir())
        self.assertEqual(locales, ["en-US", "es-419"])
        for locale in locales:
            with self.subTest(locale=locale):
                self.assertLessEqual(len(text(PLAY / locale / "title.txt")), 30)
                self.assertLessEqual(len(text(PLAY / locale / "short_description.txt")), 80)
                self.assertLessEqual(len(text(PLAY / locale / "full_description.txt")), 4000)
                for changelog in (PLAY / locale).glob("changelogs/*.txt"):
                    self.assertLessEqual(len(text(changelog)), 500)
        self.assertEqual(png_size((PLAY / "en-US/images/icon.png").read_bytes()), (512, 512))

    def test_extension_descriptions_fit_both_stores(self) -> None:
        self.assertEqual(sorted(path.name for path in LISTING.iterdir()), ["en", "es"])
        for locale in ("en", "es"):
            with self.subTest(locale=locale):
                self.assertLessEqual(len(text(LISTING / locale / "description.txt")), 16000)

    def test_app_store_texts_fit_app_store_limits(self) -> None:
        doc = text(ROOT / "docs/STORE_LISTINGS.md")
        section = doc.split("## App Store (iPhone)", 1)[1].split("\n## ", 1)[0]
        limits = {"Subtitle": 30, "Promotional text": 170, "Keywords": 100}
        for row in section.splitlines():
            cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
            label = re.sub(r"\s*\(\d+\)$", "", cells[0])
            if label in limits and len(cells) == 3:
                for language, value in zip(("en", "es"), cells[1:]):
                    with self.subTest(field=label, language=language):
                        self.assertLessEqual(len(value), limits[label])
                        self.assertNotIn(" ,", value)
        descriptions = re.findall(r"### App Store description \((English|Spanish)\)\n\n```\n(.*?)```", section, re.S)
        self.assertEqual([language for language, _ in descriptions], ["English", "Spanish"])
        for language, body in descriptions:
            with self.subTest(description=language):
                self.assertLessEqual(len(body.strip()), 4000)
                self.assertNotRegex(body.lower(), r"\baudited\b|military.grade|unhackable|auditad[ao]")
        news = re.findall(r"### What's New in ([\d.]+) \((English|Spanish)\)\n.*?```\n(.*?)```", section, re.S)
        version = re.search(r'^APP_VERSION = "([^"]+)"$', text(ROOT / "password_app.py"), re.M)[1]
        self.assertEqual([(number, language) for number, language, _ in news], [(version, "English"), (version, "Spanish")])
        for _, language, body in news:
            with self.subTest(whats_new=language):
                self.assertLessEqual(len(body.strip()), 4000)
                self.assertNotIn("Android", body)  # App Review Guideline 2.3.10.

    def test_spanish_listings_say_the_apps_are_in_spanish(self) -> None:
        self.assertIn("está en español e inglés", text(PLAY / "es-419/full_description.txt"))
        self.assertNotIn("interfaz de la extensión y de la app de escritorio está en inglés", text(LISTING / "es/description.txt"))

    def test_listings_make_no_audit_or_cloud_claims_the_project_cannot_back(self) -> None:
        texts = [path for path in [*PLAY.rglob("*.txt"), *LISTING.rglob("*.txt")]]
        for path in texts:
            body = text(path).lower()
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertNotRegex(body, r"\baudited\b|military.grade|unhackable|zero.knowledge cloud|auditad[ao]")


class StoreImageTests(unittest.TestCase):
    def test_feature_graphic_for_each_play_language(self) -> None:
        for locale in ("en-US", "es-419"):
            data = (PLAY / locale / "images/featureGraphic.png").read_bytes()
            with self.subTest(locale=locale):
                self.assertEqual(png_size(data), (1024, 500))
                self.assertTrue(is_24_bit_rgb(data))

    def test_play_screenshots_meet_play_size_and_aspect_rules(self) -> None:
        # The sizes store-screenshots.yml takes them at; every language has the same set.
        sizes = {
            "phoneScreenshots": (1080, 1920),
            "sevenInchScreenshots": (1200, 1920),
            "tenInchScreenshots": (1600, 2560),
        }
        for locale in ("en-US", "es-419"):
            for folder, size in sizes.items():
                shots = sorted((PLAY / locale / "images" / folder).glob("*.png"))
                with self.subTest(locale=locale, folder=folder):
                    self.assertEqual([p.name for p in shots], [f"{n}.png" for n in range(1, 7)])
                for path in shots:
                    data = path.read_bytes()
                    short, long = sorted(png_size(data))
                    with self.subTest(path=f"{locale}/{folder}/{path.name}"):
                        self.assertEqual(png_size(data), size)
                        self.assertGreaterEqual(short, 320)
                        self.assertLessEqual(long, 3840)
                        self.assertLessEqual(long, 2 * short)
                        self.assertTrue(is_24_bit_rgb(data))

    def test_extension_screenshots_fit_the_chrome_web_store(self) -> None:
        shots = sorted((ROOT / "extensions/store/screenshots").glob("*.png"))
        self.assertGreaterEqual(len(shots), 1)
        self.assertLessEqual(len(shots), 5)
        for path in shots:
            data = path.read_bytes()
            with self.subTest(path=path.name):
                self.assertEqual(png_size(data), (1280, 800))
                self.assertTrue(is_24_bit_rgb(data))


if __name__ == "__main__":
    unittest.main()
