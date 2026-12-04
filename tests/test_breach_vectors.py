"""The breach-check cases BreachCheckTest.kt also checks on Android."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

import breach_check

ROOT = Path(__file__).resolve().parents[1]
VECTORS = json.loads((ROOT / "android/vault/src/test/resources/breach_vectors.json").read_text(encoding="utf-8"))


class BreachVectorTests(unittest.TestCase):
    def test_sha1(self) -> None:
        for password, digest in VECTORS["sha1"]:
            self.assertEqual(breach_check.password_sha1_hex(password), digest, password)

    def test_range_matches(self) -> None:
        body = VECTORS["range"]["body"]
        for suffix, count in VECTORS["range"]["matches"]:
            self.assertEqual(breach_check.match_hibp_range(body, suffix), count, suffix)
        bad = VECTORS["bad_count"]
        self.assertEqual(breach_check.match_hibp_range(bad["body"], bad["suffix"]), bad["count"])

    def test_prefixes(self) -> None:
        with patch.object(breach_check.urllib.request, "urlopen", side_effect=OSError("no network in tests")):
            for prefix in VECTORS["prefixes"]["invalid"]:
                with self.assertRaises(ValueError, msg=prefix):
                    breach_check.fetch_hibp_range(prefix)
            for prefix in VECTORS["prefixes"]["valid"]:
                # A valid prefix gets as far as the network.
                with self.assertRaises(OSError, msg=prefix):
                    breach_check.fetch_hibp_range(prefix)


if __name__ == "__main__":
    unittest.main()
