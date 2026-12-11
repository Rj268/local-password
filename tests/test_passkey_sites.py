"""The passkey site check: the same cases PasskeySitesTest.kt checks on Android."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import passkey_sites

ROOT = Path(__file__).resolve().parent.parent
VECTORS = json.loads((ROOT / "android/vault/src/test/resources/passkey_site_vectors.json").read_text(encoding="utf-8"))
RULES = passkey_sites.parse_rules((ROOT / "public_suffixes.txt").read_text(encoding="utf-8"))


class SiteCheckTests(unittest.TestCase):
    def test_the_list_is_loaded(self):
        self.assertGreater(len(RULES.plain), 5000)
        self.assertIn("co.uk", RULES.plain)
        self.assertIn("ck", RULES.wildcard)
        self.assertIn("www.ck", RULES.exception)

    def test_the_list_is_ascii_and_the_android_copy_matches(self):
        text = (ROOT / "public_suffixes.txt").read_text(encoding="utf-8")
        self.assertTrue(text.isascii())
        self.assertEqual(text, (ROOT / "android/app/src/main/assets/public_suffixes.txt").read_text(encoding="utf-8"))
        self.assertEqual((ROOT / "public_suffixes.LICENSE.txt").read_bytes(),
                         (ROOT / "android/app/src/main/assets/public_suffixes.LICENSE.txt").read_bytes())
        self.assertIn("Mozilla Public License Version 2.0", (ROOT / "public_suffixes.LICENSE.txt").read_text(encoding="utf-8"))

    def test_public_suffixes(self):
        for case in VECTORS["public_suffix"]:
            self.assertEqual(case["suffix"], passkey_sites.public_suffix(case["host"], RULES), case["note"])

    def test_which_site_may_use_which_passkey(self):
        self.assertGreaterEqual(len(VECTORS["allowed"]), 30)
        for case in VECTORS["allowed"]:
            self.assertEqual(case["allowed"], passkey_sites.rp_id_allowed(case["rp_id"], case["origin"], RULES),
                             f"{case['origin']} {case['note']}")

    def test_default_rp_ids(self):
        for case in VECTORS["default_rp_id"]:
            self.assertEqual(case["rp_id"], passkey_sites.default_rp_id(case["origin"]), case["origin"])

    def test_no_network_code(self):
        source = (ROOT / "passkey_sites.py").read_text(encoding="utf-8")
        for word in ("socket", "urllib", "requests", "open("):
            self.assertNotIn(word, source)


if __name__ == "__main__":
    unittest.main()
