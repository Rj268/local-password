from __future__ import annotations

import dataclasses
import gc
import json
import random
import string
import unittest
from pathlib import Path

import random_password_generator as generator
import vault_health
from vault_model import SavedPassword

CORPUS_PATH = Path(__file__).resolve().parents[1] / "android" / "vault" / "src" / "test" / "resources" / "strength_corpus.json"
CORPUS = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))


class StrengthCorpusTests(unittest.TestCase):
    def test_limits_match_the_corpus(self) -> None:
        self.assertEqual(CORPUS["pattern_weak_bits"], vault_health.PATTERN_WEAK_BITS)
        self.assertEqual(CORPUS["strong_bits"], generator.STRONG_ENTROPY_BITS)

    def test_known_weak_passwords_are_flagged(self) -> None:
        for case in CORPUS["weak"]:
            with self.subTest(password=case["password"]):
                self.assertTrue(vault_health.entry_is_weak(case["password"]))
                self.assertAlmostEqual(vault_health.entry_strength_bits(case["password"]), case["bits"], places=9)

    def test_audit_examples_are_no_longer_strong(self) -> None:
        for password in ("P@ssw0rd2024!", "a" * 40, "Summer2026!Summer2026!"):
            with self.subTest(password=password):
                self.assertGreaterEqual(generator.password_strength_bits(password), generator.STRONG_ENTROPY_BITS)
                self.assertLess(vault_health.entry_strength_bits(password), generator.WEAK_ENTROPY_BITS)

    def test_strong_examples_and_known_misses_are_not_flagged(self) -> None:
        for case in CORPUS["strong"] + CORPUS["known_misses"]:
            with self.subTest(password=case["password"]):
                self.assertFalse(vault_health.entry_is_weak(case["password"]))
                self.assertAlmostEqual(vault_health.entry_strength_bits(case["password"]), case["bits"], places=9)

    def test_random_passwords_the_generator_calls_strong_stay_strong(self) -> None:
        rng = random.Random(20261130)
        full = string.ascii_letters + string.digits + string.punctuation
        alnum = string.ascii_letters + string.digits
        for pool, length in ((full, 12), (alnum, 13)):
            for _ in range(1500):
                password = "".join(rng.choice(pool) for _ in range(length))
                if generator.password_strength_bits(password) < generator.STRONG_ENTROPY_BITS:
                    continue
                self.assertFalse(vault_health.entry_is_weak(password), password)

    def test_default_passphrases_stay_strong(self) -> None:
        rng = random.Random(7)
        words = sorted(generator.wordlist_vocabulary())
        for separator in generator.PASSPHRASE_SEPARATORS:
            for _ in range(200):
                phrase = separator.join(rng.choice(words) for _ in range(generator.DEFAULT_WORD_COUNT))
                self.assertFalse(vault_health.entry_is_weak(phrase), phrase)

    def test_warning_says_when_a_pattern_was_found(self) -> None:
        pattern = vault_health.strength_warning_for(SavedPassword("Mail", "P@ssw0rd2024!"))
        self.assertEqual(pattern, "Very weak password (about 25 bits): it follows a common password or pattern.")
        short = vault_health.strength_warning_for(SavedPassword("Mail", "kV7#pQ2!"))
        self.assertEqual(short, "Fair password (about 52 bits).")
        self.assertEqual(vault_health.strength_warning_for(SavedPassword("Mail", "kV7#pQ2!xR9m")), "")

    def test_cached_results_go_with_their_entries(self) -> None:
        item = SavedPassword("Mail", "Summer2026!Summer2026!")
        self.assertTrue(vault_health.saved_entry_is_weak(item))
        self.assertIn(id(item), vault_health._strength_by_entry)
        cached = vault_health._strength_by_entry[id(item)][1]
        self.assertNotIn(item.password, repr(cached))
        replaced = dataclasses.replace(item, password="kV7#pQ2!xR9m")
        self.assertFalse(vault_health.saved_entry_is_weak(replaced))
        key = id(item)
        del item
        gc.collect()
        self.assertNotIn(key, vault_health._strength_by_entry)

    def test_health_summary_counts_pattern_weak_entries(self) -> None:
        items = [SavedPassword("Mail", "Summer2026!Summer2026!"), SavedPassword("Bank", "kV7#pQ2!xR9m")]
        self.assertEqual(vault_health.weak_password_names(items), ["Mail"])


if __name__ == "__main__":
    unittest.main()
