"""The Microsoft Store (MSIX) package: what it keeps outside the package, and the Store copy's behaviour.

CI installs and uninstalls the package on Windows (packaging/windows/msix/test_msix.ps1).
These checks run everywhere and keep the manifest in step with the code.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import browser_setup
import store_package
import vault_checkup
import vault_store

ROOT = Path(__file__).resolve().parents[1]
MSIX = ROOT / "packaging" / "windows" / "msix"


def publisher_id(publisher: str) -> str:
    """The 13-character publisher ID Windows puts in a package family name."""
    digest = hashlib.sha256(publisher.encode("utf-16-le")).digest()[:8]
    bits = int.from_bytes(digest, "big") << 1
    alphabet = "0123456789abcdefghjkmnpqrstvwxyz"
    return "".join(alphabet[(bits >> (5 * (12 - i))) & 31] for i in range(13))
NS = {
    "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "uap3": "http://schemas.microsoft.com/appx/manifest/uap/windows10/3",
    "desktop": "http://schemas.microsoft.com/appx/manifest/desktop/windows10",
    "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
    "v": "http://schemas.microsoft.com/appx/manifest/virtualization/windows10",
}


def manifest() -> ET.Element:
    return ET.fromstring((MSIX / "AppxManifest.xml.in").read_text(encoding="utf-8"))


class ManifestTests(unittest.TestCase):
    def test_the_vault_and_browser_fill_folders_survive_an_uninstall(self) -> None:
        excluded = {e.text for e in manifest().iterfind(".//v:ExcludedDirectory", NS)}
        # Windows keeps these folders real, outside the package.
        vault_folder = vault_store.saved_passwords_path().parent.name
        places = browser_setup.Places(
            platform="win32", home=Path("C:/Users/x"), config=Path("C:/Users/x"),
            local_app_data=Path("C:/Users/x/AppData/Local"), app_data=Path("C:/Users/x/AppData/Roaming"),
        )
        manifest_folders = {
            browser_setup.manifest_path(browser, places).relative_to(places.local_app_data).parts[0]
            for browser in browser_setup.BROWSERS
        }
        expected = {rf"$(KnownFolder:LocalAppData)\{name}" for name in {vault_folder} | manifest_folders}
        self.assertEqual(excluded, expected)

    def test_only_our_own_key_of_each_browser_stays_real(self) -> None:
        keys = {e.text for e in manifest().iterfind(".//v:ExcludedKey", NS)}
        self.assertEqual(keys, {"HKEY_CURRENT_USER\\" + browser_setup.registry_key(b) for b in browser_setup.BROWSERS})

    def test_nothing_else_leaves_the_private_storage(self) -> None:
        # Windows 10 ignores the lists and could only open all of AppData and HKCU, which the Store refused.
        root = manifest()
        text = (MSIX / "AppxManifest.xml.in").read_text(encoding="utf-8")
        self.assertNotIn("desktop6:", text)
        family = root.find(".//f:TargetDeviceFamily", NS)
        self.assertGreaterEqual(int(family.get("MinVersion").split(".")[2]), 22000)
        capabilities = {c.get("Name") for c in root.iterfind(".//rescap:Capability", NS)}
        self.assertEqual(capabilities, {"runFullTrust", "unvirtualizedResources"})

    def test_each_restricted_capability_has_an_answer_that_fits_partner_center(self) -> None:
        # Partner Center cuts these answers off at 500 characters.
        import re

        listings = (ROOT / "docs" / "STORE_LISTINGS.md").read_text(encoding="utf-8")
        answers = dict(re.findall(r"\*\*(\w+)\*\*\n\n```\n(.*?)\n```", listings, re.S))
        capabilities = {c.get("Name") for c in manifest().iterfind(".//rescap:Capability", NS)}
        for name in capabilities:
            with self.subTest(capability=name):
                self.assertIn(name, answers)
                self.assertLessEqual(len(answers[name]), 500)

    def test_the_answers_to_the_review_match_the_package(self) -> None:
        import re

        page = (ROOT / "docs" / "STORE_VIRTUALIZATION.md").read_text(encoding="utf-8")
        listings = (ROOT / "docs" / "STORE_LISTINGS.md").read_text(encoding="utf-8")
        text = (MSIX / "AppxManifest.xml.in").read_text(encoding="utf-8")
        for tag in ("ExcludedDirectory", "ExcludedKey"):
            pattern = rf"<virtualization:{tag}>[^<]+</virtualization:{tag}>"
            self.assertEqual(re.findall(pattern, page), re.findall(pattern, text))
        self.assertIn(f'MinVersion="{manifest().find(".//f:TargetDeviceFamily", NS).get("MinVersion")}"', page)
        # Partner Center's notes for certification hold 2,000 characters.
        notes = listings.split("### Additional testing information", 1)[1].split("```")[1].strip()
        self.assertLessEqual(len(notes), 2000)
        for browser in browser_setup.BROWSERS:
            self.assertIn(browser.registry, notes)
        # "No HKLM" is true of every file of the app.
        for path in ROOT.glob("*.py"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"HKEY_LOCAL_MACHINE|HKLM", path.name)

    def test_the_browser_helper_alias_matches_the_app(self) -> None:
        root = manifest()
        alias = root.find(".//desktop:ExecutionAlias", NS)
        self.assertEqual(alias.get("Alias"), store_package.BROWSER_HOST_ALIAS)
        self.assertEqual(alias.get("Alias"), browser_setup.HOST_NAMES["win32"])
        extension = root.find(".//uap3:Extension", NS)
        self.assertEqual(extension.get("Executable"), r"LocalPassword\LocalPasswordBrowser.exe")
        application = root.find(".//f:Application", NS)
        self.assertEqual(application.get("Executable"), r"LocalPassword\LocalPassword.exe")
        self.assertEqual(application.get("Id"), "LocalPassword")

    def test_images_exist_at_the_size_windows_expects(self) -> None:
        root = manifest()
        visual = root.find(".//uap:VisualElements", NS)
        wanted = {
            root.findtext("f:Properties/f:Logo", namespaces=NS): 50,
            visual.get("Square44x44Logo"): 44,
            visual.get("Square150x150Logo"): 150,
        }
        for name, size in wanted.items():
            with self.subTest(image=name):
                header = (MSIX / name.replace("\\", "/")).read_bytes()[:24]
                # A PNG starts with its signature, then the IHDR chunk holding
                # width and height as big-endian 32-bit numbers.
                self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(header[12:16], b"IHDR")
                self.assertEqual(struct.unpack(">II", header[16:24]), (size, size))

    def test_identity_tokens_and_test_identity(self) -> None:
        text = (MSIX / "AppxManifest.xml.in").read_text(encoding="utf-8")
        for token in ("@NAME@", "@DISPLAY_NAME@", "@PUBLISHER@", "@PUBLISHER_DISPLAY_NAME@", "@VERSION@"):
            self.assertIn(token, text)
        ids = json.loads((MSIX / "identity.json").read_text(encoding="utf-8"))
        self.assertTrue(ids["test"]["publisher"].startswith("CN="))
        store = ids["store"]
        # Either all the Store values are filled in from Partner Center, or none.
        filled = [bool(store[key]) for key in ("name", "publisher", "publisher_display_name", "display_name")]
        self.assertIn(filled, ([True] * 4, [False] * 4))
        if store["publisher"]:
            self.assertTrue(store["publisher"].startswith("CN="))
            # Partner Center shows the package family name, whose suffix Windows
            # derives from the publisher; a mistyped publisher would not match.
            self.assertEqual(
                store["package_family_name"],
                f"{store['name']}_{publisher_id(store['publisher'])}",
            )


class StoreCopyTests(unittest.TestCase):
    def test_gtk_loader_cache_moves_out_of_a_read_only_install(self) -> None:
        import importlib.util
        import tempfile
        from unittest import mock

        spec = importlib.util.spec_from_file_location(
            "pyi_rth_gtk_under_test", ROOT / "packaging" / "windows" / "pyi_rth_gtk.py"
        )
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        with tempfile.TemporaryDirectory() as home:
            # A cache whose folder cannot be written, like the Store's install folder.
            unwritable = Path(home) / "WindowsApps" / "loaders.cache"
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": home}):
                moved = hook._write_loader_cache(unwritable, "old", "new")
            self.assertEqual(moved, Path(home) / "LocalPasswordCache" / "gdk-pixbuf-loaders.cache")
            self.assertEqual(moved.read_text(encoding="utf-8"), "new")
            # An unchanged cache is used where it is.
            self.assertEqual(hook._write_loader_cache(unwritable, "same", "same"), unwritable)

    def setUp(self) -> None:
        store_package.running_from_store.cache_clear()
        self.addCleanup(store_package.running_from_store.cache_clear)

    def test_only_a_packaged_windows_process_counts_as_the_store_copy(self) -> None:
        with patch.object(store_package.sys, "platform", "linux"):
            self.assertFalse(store_package.running_from_store())

    def test_the_store_copy_registers_the_helper_by_its_alias(self) -> None:
        with patch.dict(os.environ, {"LOCALAPPDATA": r"C:\Users\x\AppData\Local"}), \
                patch.object(browser_setup.sys, "platform", "win32"), \
                patch.object(store_package, "running_from_store", return_value=True):
            host = browser_setup.bundled_host(frozen=True, executable=r"C:\Program Files\WindowsApps\pkg\LocalPassword\LocalPassword.exe")
        self.assertEqual(host, Path(r"C:\Users\x\AppData\Local") / "Microsoft" / "WindowsApps" / "LocalPasswordBrowser.exe")

    def test_the_store_copy_has_no_update_step(self) -> None:
        steps = vault_checkup.setup_steps(
            has_recovery_key=True, last_copy="", sync_on=False, updates_on=False, store_updates=True
        )
        self.assertNotIn(vault_checkup.STEP_UPDATES, dict(steps))
        self.assertIn(vault_checkup.STEP_UPDATES, dict(vault_checkup.setup_steps(
            has_recovery_key=True, last_copy="", sync_on=False, updates_on=False
        )))


if __name__ == "__main__":
    unittest.main()
