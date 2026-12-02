"""Data written by the previous release (tests/fixtures/upgrade, made by tools/upgrade_check.py) opens in this one."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import password_app as app
from vault_model import SavedPassword

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "upgrade"
MANIFEST = json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))


class UpgradeFromPreviousReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        shutil.copytree(FIXTURE / "local-password", self.data / "local-password")
        for path in (self.data / "local-password").iterdir():
            path.chmod(0o600)
        patcher = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.data), "LOCALAPPDATA": str(self.data)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertEqual(app.vault_path(), self.data / "local-password" / "saved.vault")

    def assert_entries(self, items: list[SavedPassword]) -> None:
        self.assertEqual(len(items), len(MANIFEST["entries"]))
        for item, raw in zip(items, MANIFEST["entries"]):
            with self.subTest(entry=raw["name"]):
                self.assertEqual(item.name, raw["name"])
                self.assertEqual(item.password, raw["password"])
                self.assertEqual(item.username, raw.get("username", ""))
                self.assertEqual(item.url, raw.get("url", ""))
                self.assertEqual(item.notes, raw.get("notes", ""))
                self.assertEqual(item.category, raw.get("category", ""))
                self.assertEqual(item.favorite, raw.get("favorite", False))
                self.assertEqual(item.archived, raw.get("archived", False))
                self.assertEqual((item.created, item.modified), (raw["created"], raw["modified"]))
                self.assertEqual(item.last_used, raw.get("last_used", ""))
                self.assertEqual([(h.password, h.replaced_at) for h in item.history],
                                 [(h["password"], h["replaced_at"]) for h in raw.get("history", [])])
                self.assertEqual(item.extras, raw.get("extras", {}))

    def assert_preferences(self) -> None:
        loaded = app.load_preferences()
        for key, value in MANIFEST["preferences"].items():
            self.assertEqual(getattr(loaded, key), value, key)
        self.assertNotEqual(loaded, app.Preferences())

    def test_fixture_comes_from_an_earlier_release(self) -> None:
        self.assertNotEqual(MANIFEST["written_by"], "")
        self.assertTrue(app.vault_path().read_bytes().startswith(b"LPV2"))

    def test_vault_opens_with_passphrase_and_recovery_key(self) -> None:
        for secret in (MANIFEST["passphrase"], MANIFEST["recovery_key"]):
            with self.subTest(secret="recovery key" if secret == MANIFEST["recovery_key"] else "passphrase"):
                _material, items = app.open_vault(secret)
                self.assert_entries(items)

    def test_settings_carry_over(self) -> None:
        self.assert_preferences()
        self.assertEqual(app.load_appearance_mode(), MANIFEST["appearance"])
        self.assertTrue(app.load_onboarding_done())

    def test_saving_after_upgrade_keeps_both_secrets_and_every_field(self) -> None:
        material, items = app.open_vault(MANIFEST["passphrase"])
        added = SavedPassword(name="Added after upgrade", password="new password")
        app.write_vault(material, [*items, added])
        app.store_preferences(app.load_preferences())
        for secret in (MANIFEST["passphrase"], MANIFEST["recovery_key"]):
            _material, reopened = app.open_vault(secret)
            self.assert_entries(reopened[:-1])
            self.assertEqual(reopened[-1].name, added.name)
        self.assert_preferences()
        self.assertTrue(app.vault_path().read_bytes().startswith(b"LPV2"))


if __name__ == "__main__":
    unittest.main()
