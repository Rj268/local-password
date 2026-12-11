"""Stored passkeys: the shared rules match Android, and passkey-only logins are saved and synced safely."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import browser_native
import folder_sync as sync
import passkeys
import vault_store
from vault_health import HealthIndex, password_health_summary, stale_password_names, weak_password_names
from vault_model import SavedPassword

RESOURCES = Path(__file__).resolve().parents[1] / "android" / "vault" / "src" / "test" / "resources"
VECTORS = json.loads((RESOURCES / "passkey_format_vectors.json").read_text(encoding="utf-8"))
NETWORK_MODULES = ("socket", "ssl", "http", "urllib", "requests", "asyncio")


def synthetic_key(credential: str = "Y3JlZC0x") -> dict:
    return {
        "credential_id": credential,
        "rp_id": "forum.example",
        "algorithm": -7,
        "private_key": "c3ludGhldGljLWtleQ",
        "user_handle": "dXNlci0x",
        "created": "2026-12-01T10:00:00Z",
    }


def passkey_only(name: str = "Forum") -> SavedPassword:
    return SavedPassword(name, "", url="https://forum.example", extras={"passkeys": [synthetic_key()]})


class SharedVectorTests(unittest.TestCase):
    """The same cases PasskeysTest.kt checks on Android."""

    def test_which_passkeys_are_valid(self) -> None:
        self.assertGreaterEqual(len(VECTORS["valid"]), 15)
        for case in VECTORS["valid"]:
            with self.subTest(case["why"]):
                self.assertEqual(passkeys.is_valid(case["passkey"]), case["valid"])

    def test_listing_passkeys(self) -> None:
        for case in VECTORS["lists"]:
            with self.subTest(case["why"]):
                found = [passkey["credential_id"] for passkey in passkeys.passkeys_of(case["extras"])]
                self.assertEqual(found, case["credential_ids"])

    def test_passkey_only_entries(self) -> None:
        for case in VECTORS["passkey_only"]:
            with self.subTest(case["why"]):
                self.assertEqual(passkeys.entry_is_passkey_only(case["entry"]), case["passkey_only"])

    def test_merging(self) -> None:
        for case in VECTORS["merge"]:
            with self.subTest(case["why"]):
                self.assertEqual(passkeys.merge_extras(case["versions"]), case["expect"])

    def test_deleting(self) -> None:
        for case in VECTORS["delete"]:
            with self.subTest(case["why"]):
                self.assertEqual(
                    passkeys.without_passkey(case["extras"], case["credential_id"], case["now"]), case["expect"]
                )


class VaultVersionTests(unittest.TestCase):
    def test_a_vault_without_passkey_only_logins_keeps_version_2(self) -> None:
        both = SavedPassword("Forum", "secret", extras={"passkeys": [synthetic_key()]})
        written = json.loads(vault_store._encode_saved([both]))
        self.assertEqual(written["version"], 2)
        self.assertEqual(written["entries"][0]["passkeys"], [synthetic_key()])

    def test_a_passkey_only_login_is_saved_as_version_3_and_read_back(self) -> None:
        raw = vault_store._encode_saved([SavedPassword("Email", "secret"), passkey_only()])
        written = json.loads(raw)
        self.assertEqual(written["version"], 3)
        self.assertEqual(written["entries"][1]["password"], "")
        items = vault_store._decode_saved(raw)
        self.assertEqual([(item.name, item.password) for item in items], [("Email", "secret"), ("Forum", "")])
        self.assertTrue(passkeys.is_passkey_only(items[1]))

    def test_an_empty_password_without_a_passkey_is_still_refused(self) -> None:
        with self.assertRaises(ValueError):
            vault_store._encode_saved([SavedPassword("Forum", "")])
        with self.assertRaises(ValueError):
            vault_store._encode_saved([SavedPassword("Forum", "", extras={"passkeys": [{"credential_id": "x"}]})])

    def test_a_newer_version_asks_to_update(self) -> None:
        with self.assertRaisesRegex(ValueError, "newer version"):
            vault_store._decode_saved(b'{"version": 4, "entries": []}')

    def test_a_sync_copy_is_version_2_only_with_a_passkey_only_login(self) -> None:
        plain = sync.DeviceCopy("e" * 16, "2026-12-01T00:00:00Z",
                                {"Email": ({"name": "Email", "password": "x"}, "2026-12-01T00:00:00Z")}, {})
        self.assertEqual(json.loads(sync.encode_copy(plain))["version"], 1)
        entry = vault_store._entry_to_json(passkey_only())
        with_key = sync.DeviceCopy("e" * 16, "2026-12-01T00:00:00Z", {"Forum": (entry, "2026-12-01T00:00:00Z")}, {})
        raw = sync.encode_copy(with_key)
        self.assertEqual(json.loads(raw)["version"], 2)
        self.assertEqual(sync.decode_copy(raw).entries["Forum"][0], entry)

    def test_import_merge_keeps_the_passkeys_of_both_copies(self) -> None:
        here = SavedPassword("Forum", "secret", extras={"passkeys": [synthetic_key("YQ")]})
        there = SavedPassword("Forum", "secret", extras={"passkeys": [synthetic_key("Yg")]})
        merged, _renamed = vault_store.merge_entries([here], [there])
        self.assertEqual([p["credential_id"] for p in passkeys.passkeys_of(merged[0].extras)], ["YQ", "Yg"])


class LeftOutOfPasswordFeaturesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.items = [passkey_only(), passkey_only("Shop"), SavedPassword("Mail", "abc")]

    def test_checks_skip_passkey_only_logins(self) -> None:
        index = HealthIndex(self.items)
        self.assertEqual(index.reused_with(self.items[0]), [])
        self.assertFalse(index.needs_attention(self.items[0]))
        self.assertNotIn("Forum", weak_password_names(self.items))
        self.assertNotIn("Forum", stale_password_names(self.items, days=1))
        self.assertIsNotNone(password_health_summary(self.items))

    def test_browser_fill_skips_passkey_only_logins(self) -> None:
        self.assertFalse(browser_native.matches(self.items[0], "https://forum.example"))
        with_password = SavedPassword("Forum", "pw", url="https://forum.example", extras={"passkeys": [synthetic_key()]})
        self.assertTrue(browser_native.matches(with_password, "https://forum.example"))


class OfflineTests(unittest.TestCase):
    def test_the_passkey_module_does_not_use_the_network(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "passkeys.py").read_text(encoding="utf-8")
        for module in NETWORK_MODULES:
            self.assertNotRegex(source, rf"(?m)^\s*(import|from)\s+{module}\b")


if __name__ == "__main__":
    unittest.main()
