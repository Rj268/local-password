#!/usr/bin/env python3
"""Regenerate passphrase_policy_vectors.json and the bits in strength_corpus.json.

Both files live in android/vault/src/test/resources. The expected estimates come
from random_password_generator.py and vault_health.py, and the desktop, Android
and iPhone tests check them, so the platforms agree. When the rules or
common_words.txt change, change every implementation, rerun this, and review the
printed changes by hand.
The corpus passwords themselves are chosen by hand and are kept as they are.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import random_password_generator as generator  # noqa: E402
import vault_health  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/passphrase_policy_vectors.json"
CORPUS = ROOT / "android/vault/src/test/resources/strength_corpus.json"
CORPUS_GROUPS = ("weak", "strong", "known_misses")
ABOUT = (
    "Shared vectors for random_password_generator.py, PassphrasePolicy.kt and PassphrasePolicy.swift. "
    "Regenerate with python3 tools/make_passphrase_vectors.py when the rules change on every platform."
)
PASSPHRASES = (
    "",
    "short",
    "password",
    "Password",
    "PASSWORD",
    "password1",
    "p4ssw0rd",
    "P@ssw0rd2024!",
    "Tr0ub4dor&3",
    "letmein!",
    "iloveyou2024",
    "hunter22",
    "qwertyuiop123",
    "1234567890",
    "abcdefghijkl",
    "zyxwvuts",
    "aaaaaaaaaaaaaaaaaaaa",
    "Summer2026!Summer2026!",
    "monkeymonkeymonkey",
    "dragon1987dragon",
    "correct battery staple",
    "correct-battery-staple",
    "correct battery staple tiger",
    "correct horse battery staple",
    "CorrectHorseBatteryStaple",
    "zebra-quartz-mango-violin-cactus",
    "xK9#mQ2$",
    "xK9#mQ2$vL",
    "qmzvbtrkwp",
    "qmzvbtrkwpxy",
    "MyDogRex2015!",
    "asdfghjkl;'",
    "!@#$%^&*()",
    "1qaz2wsx3edc",
    "contraseña-café-sol",
    "абвгдежзий кот",
    "🔒🔒🔒 secret words here",
    "naïve résumé déjà vu",
    "word " * 60,
    "a1b2c3d4e5f6g7h8",
    "Localpassword2026",
    # Back-to-back repeats longer than the 24-character pattern window.
    " ".join(["chariot"] * 20),
    "password " * 8,
    "iloveyou" * 6,
    "Summer2026!" * 5,
    "ab" * 128,
    "a" * 300,
    "🔒key" * 20,
    "deputize sake sake walrus",
    "correct horse battery staple " * 3,
    "zebra-quartz-mango-violin-cactus zebra-quartz-mango-violin-cactus",
    "frequent spring king theater",
    "deputize sake walrus quarry",
    # Names, places and everyday words, alone or with a year.
    "Christopher1985",
    "California2023",
    "Jonathan&Rebecca",
    "Manchester2024!",
    "Butterfly2023",
    "Government1985",
    "TomAna1985!",
    "JonathanRebeccaManchesterCalifornia1985",
    "J0n@th4n&R3becca",
    "my dog is called rex",
    "purple tiger orange summer",
    # Accents, composed and decomposed, in lower and upper case.
    "Contraseña2024",
    "Sebastián2023",
    "Sebastia\u0301n2023",
    "ÁNGELES&JOSÉ",
    "mørk Ærø 1985",
    # The longest words the list has, and one letter more.
    "Christopherson",
    "Westminsterabbey",
)


def build() -> dict:
    words = generator.wordlist_vocabulary()
    return {
        "about": ABOUT,
        "min_length": generator.PASSPHRASE_MIN_LENGTH,
        "min_bits": generator.PASSPHRASE_MIN_BITS,
        "max_pattern_length": generator.MAX_PATTERN_LENGTH,
        "max_estimate_length": generator.MAX_ESTIMATE_LENGTH,
        "max_word_length": generator.MAX_WORD_LENGTH,
        "accented_letters": generator.ACCENTED_LETTERS,
        "plain_letters": generator.PLAIN_LETTERS,
        "keyboard_rows": list(generator.KEYBOARD_ROWS),
        "common_passwords": sorted(generator.COMMON_PASSWORDS),
        "common_words": len(generator.common_word_lines()),
        "cases": [
            {
                "passphrase": passphrase,
                "bits": generator.estimate_guess_bits(passphrase, words),
                "accepted": generator.passphrase_problem(passphrase, words) is None,
            }
            for passphrase in PASSPHRASES
        ],
    }


def render(vectors: dict) -> str:
    return json.dumps(vectors, ensure_ascii=False, indent=2) + "\n"


def refreshed_corpus(corpus: dict) -> dict:
    fresh = dict(corpus)
    for group in CORPUS_GROUPS:
        fresh[group] = [
            {**case, "bits": vault_health.entry_strength_bits(case["password"])} for case in corpus[group]
        ]
    return fresh


def main() -> int:
    previous = {}
    if OUT.exists():
        previous = {case["passphrase"]: case for case in json.loads(OUT.read_text(encoding="utf-8"))["cases"]}
    vectors = build()
    for case in vectors["cases"]:
        old = previous.get(case["passphrase"])
        if old is None or abs(old["bits"] - case["bits"]) > 1e-9 or old["accepted"] != case["accepted"]:
            before = "new" if old is None else f"{old['bits']:.2f} accepted={old['accepted']}"
            print(f"{case['passphrase'][:48]!r}: {before} -> {case['bits']:.2f} accepted={case['accepted']}")
    OUT.write_text(render(vectors), encoding="utf-8")
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    fresh = refreshed_corpus(corpus)
    for group in CORPUS_GROUPS:
        for old, case in zip(corpus[group], fresh[group]):
            if abs(old["bits"] - case["bits"]) > 1e-9:
                print(f"corpus {group} {case['password'][:40]!r}: {old['bits']:.2f} -> {case['bits']:.2f}")
    CORPUS.write_text(render(fresh), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
