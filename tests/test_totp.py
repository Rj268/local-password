"""One-time codes match RFC 6238 and the Android implementation's vectors."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import totp

VECTORS_PATH = Path(__file__).resolve().parents[1] / "android" / "vault" / "src" / "test" / "resources" / "totp_vectors.json"


class TotpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))

    def test_codes_match_the_shared_vectors(self) -> None:
        for case in self.vectors["codes"]:
            with self.subTest(setup=case["setup"], time=case["time"]):
                self.assertEqual(
                    totp.totp_code(totp.parse_totp(case["setup"]), case["time"]),
                    (case["code"], case["seconds_left"]),
                )

    def test_stored_form_is_normalized(self) -> None:
        for case in self.vectors["stored"]:
            with self.subTest(text=case["input"]):
                self.assertEqual(totp.clean_totp(case["input"]), case["stored"])

    def test_unusable_setup_keys_are_rejected(self) -> None:
        for text in self.vectors["rejected"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    totp.parse_totp(text)
                with self.assertRaises(ValueError):
                    totp.clean_totp(text)

    def test_entry_without_a_usable_key_has_no_code(self) -> None:
        self.assertIsNone(totp.entry_totp({}))
        self.assertIsNone(totp.entry_totp({"totp": ""}))
        self.assertIsNone(totp.entry_totp({"totp": 12}))
        self.assertIsNone(totp.entry_totp({"totp": "GEZDGNBV"}))
        self.assertIsNotNone(totp.entry_totp({"totp": "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"}))

    def test_codes_are_grouped_for_reading(self) -> None:
        self.assertEqual(totp.grouped_code("123456"), "123 456")
        self.assertEqual(totp.grouped_code("12345678"), "1234 5678")


if __name__ == "__main__":
    unittest.main()
