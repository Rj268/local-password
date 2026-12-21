"""credential_exchange.py against the shared Credential Exchange cases (Android and iPhone run them too)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import credential_exchange as cx
from vault_model import SavedPassword

VECTORS = Path(__file__).resolve().parent.parent / "android/vault/src/test/resources/credential_exchange_vectors.json"


def entry_json(entry: SavedPassword) -> dict:
    return {
        "name": entry.name, "password": entry.password, "username": entry.username, "url": entry.url,
        "notes": entry.notes, "category": entry.category, "favorite": entry.favorite,
        "created": entry.created, "modified": entry.modified, "extras": entry.extras,
    }


class CredentialExchangeVectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vectors = json.loads(VECTORS.read_text(encoding="utf-8"))

    def test_imports(self) -> None:
        for case in self.vectors["imports"]:
            with self.subTest(case["name"]):
                if "error" in case:
                    with self.assertRaises(ValueError):
                        cx.read_exchange(case["input"], self.vectors["now"])
                    continue
                result = cx.read_exchange(case["input"], self.vectors["now"])
                self.assertEqual(case["items"], [entry_json(e) for e in result.items])
                self.assertEqual(case["skipped"], [[s.title, s.reason] for s in result.skipped])
                self.assertEqual(case["renamed"], [list(pair) for pair in result.renamed])
                self.assertEqual(case["not_kept"], dict(result.not_kept))

    def test_exports(self) -> None:
        for case in self.vectors["exports"]:
            with self.subTest(case["name"]):
                entries = [SavedPassword(
                    e["name"], e["password"], username=e["username"], url=e["url"], notes=e["notes"],
                    category=e["category"], favorite=e["favorite"], archived=e["archived"],
                    created=e["created"], modified=e["modified"], extras=e["extras"],
                ) for e in case["entries"]]
                account = cx._from_b64url(case["account_id"])
                self.assertEqual(case["header"], cx.export_header(entries, account, self.vectors["now"]))
                back = cx.read_exchange(json.dumps(case["header"]), self.vectors["now"])
                self.assertEqual(case["read_back"], [entry_json(e) for e in back.items])

    def test_the_vectors_are_current(self) -> None:
        """Regenerate with tools/make_credential_exchange_vectors.py after changing the rules."""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "make_cx", VECTORS.parents[5] / "tools/make_credential_exchange_vectors.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(self.vectors["imports"], module.import_cases())
        self.assertEqual(self.vectors["exports"], json.loads(json.dumps(module.export_cases())))


class CredentialExchangeLimitTests(unittest.TestCase):
    def test_too_many_items_is_refused(self) -> None:
        item = {"id": "aQ", "title": "x", "credentials": []}
        header = {"version": {"major": 1, "minor": 0}, "accounts": [{"items": [item] * (cx.MAX_ITEMS + 1)}]}
        with self.assertRaisesRegex(ValueError, "more than"):
            cx.read_exchange(json.dumps(header))

    def test_too_large_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "too large"):
            cx.read_exchange(" " * (cx.MAX_JSON_BYTES + 1))

    def test_deep_nesting_is_unreadable_not_a_crash(self) -> None:
        with self.assertRaises(ValueError):
            cx.read_exchange("[" * 100000 + "]" * 100000)


if __name__ == "__main__":
    unittest.main()
