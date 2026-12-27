"""Setting up website codes: the shared cases match Android and iPhone, and code-only logins are saved safely."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

import folder_sync as sync
import sign_in
import vault_store
import website_codes as codes
from vault_health import HealthIndex, password_health_summary
from vault_model import SavedPassword, with_changed_password

ROOT = Path(__file__).resolve().parents[1]
VECTORS_PATH = ROOT / "android/vault/src/test/resources/code_vectors.json"
VECTORS = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
KEY = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
OTHER = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
NOW = "2026-12-24T10:00:00Z"


def code_only(name: str = "Forum", key: str = KEY) -> SavedPassword:
    return SavedPassword(name, "", extras={"totp": key})


def item(row: dict) -> SavedPassword:
    return SavedPassword(row["name"], "secret", username=row.get("username", ""), url=row.get("url", ""),
                         archived=row.get("archived", False), extras=row.get("extras", {}))


class SharedVectorTests(unittest.TestCase):
    """The same cases WebsiteCodesTest.kt and WebsiteCodesTests.swift check."""

    def test_the_vectors_are_what_the_tool_makes(self) -> None:
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import make_code_vectors
        finally:
            sys.path.pop(0)
        self.assertEqual(json.loads(json.dumps(make_code_vectors.build())), VECTORS)

    def test_reading_codes(self) -> None:
        self.assertGreaterEqual(len(VECTORS["read"]), 30)
        for case in VECTORS["read"]:
            with self.subTest(case["why"]):
                expect = case["expect"]
                if "error" in expect:
                    with self.assertRaises(ValueError) as caught:
                        codes.read_setup(case["text"])
                    self.assertEqual(str(caught.exception), expect["error"])
                    continue
                found = codes.read_setup(case["text"])
                if "setup" in expect:
                    self.assertEqual(found, codes.CodeSetup(**expect["setup"]))
                else:
                    self.assertIsInstance(found, codes.Export)
                    self.assertEqual([vars(s) for s in found.setups], expect["export"]["setups"])
                    self.assertEqual((found.skipped, found.batch_id, found.index, found.size),
                                     tuple(expect["export"][k] for k in ("skipped", "batch_id", "index", "size")))

    def test_choosing_a_login(self) -> None:
        for case in VECTORS["match"]:
            with self.subTest(case["why"]):
                items = [item(row) for row in case["items"]]
                setup = codes.CodeSetup(KEY, case["issuer"], case["account"])
                best = codes.suggested(items, setup)
                self.assertEqual(best.name if best else None, case["suggested"])
                self.assertEqual([entry.name for entry in codes.logins_for(items, setup)], case["order"])
                self.assertEqual(codes.new_login_name(items, setup), case["new_name"])

    def test_placing_many(self) -> None:
        for case in VECTORS["place"]:
            with self.subTest(case["why"]):
                items = [item(row) for row in case["items"]]
                placed = codes.place_all(items, [codes.CodeSetup(**row) for row in case["setups"]])
                self.assertEqual([{"stored": p.setup.stored, "name": p.name, "is_new": p.is_new, "already": p.already}
                                  for p in placed], case["expect"])
                saved = {entry.name: entry for entry in codes.with_placed(items, placed, NOW)}
                for place in placed:
                    self.assertEqual(saved[place.name].extras["totp"], place.setup.stored)
                self.assertEqual(len(saved), len(items) + sum(p.is_new for p in placed))

    def test_file_levels(self) -> None:
        for case in VECTORS["level"]:
            with self.subTest(case["why"]):
                self.assertEqual(sign_in.file_level(case["entries"]), case["level"])


class SavingTests(unittest.TestCase):
    def test_a_code_goes_into_the_chosen_login_first(self) -> None:
        items = [SavedPassword("Bank", "a"), SavedPassword("GitHub", "b", username="alex", notes="n")]
        changed, name = codes.with_code(items, codes.CodeSetup(KEY, "GitHub", "alex"), "GitHub", NOW)
        self.assertEqual((name, [entry.name for entry in changed]), ("GitHub", ["GitHub", "Bank"]))
        self.assertEqual((changed[0].password, changed[0].notes, changed[0].modified, changed[0].extras["totp"]),
                         ("b", "n", NOW, KEY))

    def test_a_new_login_needs_no_password(self) -> None:
        changed, name = codes.with_code([], codes.CodeSetup(KEY, "GitHub", "alex"), now=NOW)
        self.assertEqual((name, changed[0].username, changed[0].password), ("GitHub", "alex", ""))
        self.assertTrue(sign_in.is_code_only(changed[0]))

    def test_a_missing_login_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            codes.with_code([], codes.CodeSetup(KEY), "Gone")

    def test_a_link_with_very_long_names_still_fits(self) -> None:
        link = codes.make_link(b"0123456789" * 6, "é" * 80, "é" * 200)
        self.assertLessEqual(len(link), 500)
        codes.parse_totp(link)

    def test_the_codes_list(self) -> None:
        items = [code_only("b"), SavedPassword("a", "x", extras={"totp": KEY}), SavedPassword("c", "x"),
                 SavedPassword("d", "x", archived=True, extras={"totp": KEY}), SavedPassword("e", "x", extras={"totp": "bad"})]
        self.assertEqual([entry.name for entry in codes.code_logins(items)], ["a", "b"])
        self.assertEqual([entry.name for entry in codes.code_logins(items, "b")], ["b"])

    def test_split_exports_are_put_together_in_order(self) -> None:
        parts = [codes.Export((codes.CodeSetup(KEY, str(i)),), 0, 5, i, 3) for i in range(3)]
        collector = codes.ExportCollector()
        for part in (parts[2], parts[0], parts[0]):
            collector.add(part)
        self.assertEqual((collector.complete, collector.missing), (False, 1))
        collector.add(parts[1])
        self.assertTrue(collector.complete)
        self.assertEqual([setup.issuer for setup in collector.setups], ["0", "1", "2"])
        collector.add(codes.Export((codes.CodeSetup(KEY, "new"),), 1, 6, 0, 1))
        self.assertEqual(([setup.issuer for setup in collector.setups], collector.skipped, collector.complete), (["new"], 1, True))


class CodeOnlyLoginTests(unittest.TestCase):
    def test_the_vault_version_rises_only_when_needed(self) -> None:
        with_password = SavedPassword("Forum", "secret", extras={"totp": KEY})
        self.assertEqual(json.loads(vault_store._encode_saved([with_password]))["version"], 2)
        raw = vault_store._encode_saved([with_password, code_only("Shop")])
        self.assertEqual(json.loads(raw)["version"], 4)
        self.assertEqual([(entry.name, entry.password) for entry in vault_store._decode_saved(raw)],
                         [("Forum", "secret"), ("Shop", "")])

    def test_an_unreadable_code_never_makes_the_vault_damaged(self) -> None:
        raw = b'{"version": 4, "entries": [{"name": "A", "password": "", "totp": "from a later version"}], "meta": {}}'
        self.assertEqual(vault_store._decode_saved(raw)[0].name, "A")

    def test_the_sync_version_rises_only_when_needed(self) -> None:
        def version(entry: SavedPassword) -> int:
            copy = sync.DeviceCopy("e" * 16, NOW, {entry.name: sync.StampedEntry(vault_store._entry_to_json(entry), NOW)}, {})
            raw = sync.encode_copy(copy)
            self.assertEqual(sync.decode_copy(raw).entries[entry.name].entry["name"], entry.name)
            return json.loads(raw)["version"]

        self.assertEqual(version(SavedPassword("Forum", "secret", extras={"totp": KEY})), 1)
        self.assertEqual(version(code_only()), 3)

    def test_checks_and_history_leave_the_empty_password_out(self) -> None:
        items = [code_only(), code_only("Shop"), SavedPassword("Mail", "abc")]
        index = HealthIndex(items)
        self.assertEqual(index.reused_with(items[0]), [])
        self.assertFalse(index.needs_attention(items[0]))
        self.assertIsNotNone(password_health_summary(items))
        changed = with_changed_password(items[0], "new-secret")
        self.assertEqual((changed.password, changed.history), ("new-secret", ()))

    def test_an_import_never_loses_a_different_code(self) -> None:
        same, _report = vault_store.merge_with_report([code_only()], [code_only()])
        self.assertEqual(len(same), 1)
        both, _report = vault_store.merge_with_report([code_only()], [code_only(key=OTHER)])
        self.assertEqual([(entry.name, entry.extras["totp"]) for entry in both], [("Forum", KEY), ("Forum (imported)", OTHER)])

    def test_a_csv_keeps_logins_with_only_a_code(self) -> None:
        text = vault_store.format_password_csv([code_only()])
        self.assertEqual([(entry.name, entry.password, entry.extras) for entry in vault_store.parse_password_csv(text)],
                         [("Forum", "", {"totp": KEY})])
        result = vault_store.read_password_csv("name,password,totp\nA,x,\nB,,\nC,,junk\n")
        self.assertEqual(([entry.name for entry in result.items], len(result.skipped)), (["A"], 2))


class OfflineTests(unittest.TestCase):
    def test_reading_codes_never_loads_a_network_module(self) -> None:
        script = "import sys, website_codes; print([m for m in ('socket', 'ssl', 'http', 'requests', 'asyncio') if m in sys.modules])"
        done = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), "[]")


if __name__ == "__main__":
    unittest.main()
