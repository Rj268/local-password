"""One entry-name rule on desktop and Android: letter case does not make a new name."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import password_app as app
from vault_model import SavedPassword, distinct_names, name_key

ROOT = Path(__file__).resolve().parents[1]
VECTORS = json.loads((ROOT / "android/vault/src/test/resources/name_vectors.json").read_text(encoding="utf-8"))


class NameRuleVectorTests(unittest.TestCase):
    """The same cases NameRuleTest.kt checks on Android."""

    def test_same_and_different_names(self) -> None:
        for left, right in VECTORS["same"]:
            with self.subTest(left=left, right=right):
                self.assertEqual(name_key(left), name_key(right))
        for left, right in VECTORS["different"]:
            with self.subTest(left=left, right=right):
                self.assertNotEqual(name_key(left), name_key(right))

    def test_clashing_names_are_renamed_the_same_way(self) -> None:
        case = VECTORS["distinct"]
        renamed = distinct_names([SavedPassword(name, "p") for name in case["names"]])
        self.assertEqual([item.name for item in renamed], case["expect"])
        backwards = distinct_names([SavedPassword(name, "p") for name in reversed(case["names"])])
        self.assertEqual([item.name for item in backwards], list(reversed(case["expect"])))

    def test_merge_matches_names_ignoring_case(self) -> None:
        case = VECTORS["merge"]
        merged, splits = app.merge_entries(
            [SavedPassword(n, p) for n, p in case["local"]], [SavedPassword(n, p) for n, p in case["incoming"]]
        )
        self.assertEqual([[item.name, item.password] for item in merged], case["expect"])
        self.assertEqual(splits, case["splits"])

    def test_csv_import_keeps_names_apart_ignoring_case(self) -> None:
        items = app.parse_password_csv(VECTORS["csv"]["text"])
        self.assertEqual([item.name for item in items], VECTORS["csv"]["expect"])

    def test_reading_a_vault_renames_case_only_clashes(self) -> None:
        items = app._decode_saved(VECTORS["decode"]["plaintext"].encode("utf-8"))
        self.assertEqual([[item.name, item.password] for item in items], VECTORS["decode"]["expect"])


class NameRuleTests(unittest.TestCase):
    def test_every_way_of_adding_refuses_or_renames_a_case_clash(self) -> None:
        existing = [SavedPassword("Gmail", "a"), SavedPassword("Bank", "b")]
        with self.assertRaises(ValueError):
            app.remember_named(existing, "GMAIL", ["new"])
        with self.assertRaises(ValueError):
            app.upsert_entry(existing, SavedPassword("gmail", "new"))
        with self.assertRaises(ValueError):
            app.rename_entry(existing, existing[1], "GMAIL")
        copied = app.duplicate_entry([SavedPassword("Gmail", "a"), SavedPassword("gmail (copy)", "x")], SavedPassword("Gmail", "a"))
        self.assertEqual(copied[0].name, "Gmail (copy 2)")
        restored = app.restore_removed_entry(existing, SavedPassword("GMAIL", "old"))
        self.assertEqual(restored[0].name, "GMAIL (restored)")

    def test_renaming_only_the_case_of_an_entry_is_allowed(self) -> None:
        existing = [SavedPassword("gmail", "a")]
        self.assertEqual(app.rename_entry(existing, existing[0], "Gmail")[0].name, "Gmail")

    def test_replacing_by_name_updates_the_case_insensitive_match(self) -> None:
        existing = [SavedPassword("Gmail", "old"), SavedPassword("Bank", "b")]
        updated = app.remember_named(existing, "GMAIL", ["new"], replace_existing=True)
        self.assertEqual([(item.name, item.password) for item in updated], [("Gmail", "new"), ("Bank", "b")])

    def test_a_name_without_clashes_is_untouched(self) -> None:
        items = [SavedPassword("A", "1"), SavedPassword("B", "2")]
        self.assertEqual(distinct_names(items), items)


if __name__ == "__main__":
    unittest.main()
