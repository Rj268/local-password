#!/usr/bin/env python3
"""Make common_words.txt: words people build passwords from, the most common first.

The strength estimate (estimate_guess_bits, PassphrasePolicy.kt and
PassphrasePolicy.swift) looks up names, places, everyday words and known
passwords in this list, so that "Christopher1985" does not pass for random
letters. A word costs log2 of its line number, so the order matters.

    python3 tools/make_common_words.py             # download
    python3 tools/make_common_words.py FOLDER      # packages saved earlier

It reads the two npm packages below, checks each against its fixed SHA-512,
takes the start of each of their lists, and merges them rank by rank. The
sources and their licences are in common_words.LICENSE.txt. Nothing in the
apps downloads the list: it ships with each release.

Run tools/make_passphrase_vectors.py afterwards and review what changed.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import sys
import tarfile
import unicodedata
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import random_password_generator as generator  # noqa: E402

NAME = "common_words.txt"
OUTPUTS = (
    ROOT / NAME,
    ROOT / "android/vault/src/main/resources" / NAME,
    ROOT / "ios/LocalPasswordKit/Sources/LocalPasswordKit/Resources" / NAME,
)
REGISTRY = "https://registry.npmjs.org/"
ENGLISH = (
    "zxcvbn/-/zxcvbn-4.4.2.tgz",
    "Bq0B+ixT/DMyG8kgX2xWcI5jUvCwqrMxSFam7m0lAf78nf04hv6lNCsyLYdyYTrCVMqNDY/206K7eExYCeSyUQ==",
)
SPANISH = (
    "@zxcvbn-ts/language-es-es/-/language-es-es-4.1.3.tgz",
    "i0J5lJ4cn9GeqPWhn0n0DHUVjeI31AKQEm/692qb8DQ37r/7ZxH350xZh4bVaETaxQQZCTyDUnKMf+FTqPQE4w==",
)
# Which lists are used, and how much of each. Below that, words are too rare to matter.
ENGLISH_LISTS = (
    ("passwords", 12_000), ("male_names", 983), ("female_names", 2_500), ("surnames", 5_000),
    ("english_wikipedia", 8_000), ("us_tv_and_film", 8_000),
)
SPANISH_LISTS = (("commonWords", 6_000), ("firstnames", 1_279), ("lastnames", 1_500))
MIN_WORD_LENGTH = 3
# Short words turn up inside random passwords by chance, so only the most common ones count.
LAST_LINE_FOR_LENGTH = {3: 1_000, 4: 8_000}


def package(source: tuple[str, str], folder: Path | None) -> tarfile.TarFile:
    path, digest = source
    if folder is not None:
        data = (folder / path.rsplit("/", 1)[1]).read_bytes()
    else:
        with urllib.request.urlopen(REGISTRY + path, timeout=60) as response:
            data = response.read()
    if base64.b64encode(hashlib.sha512(data).digest()).decode("ascii") != digest:
        raise SystemExit(f"{path} is not the file this tool was written for.")
    return tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")


def member(archive: tarfile.TarFile, name: str) -> str:
    found = archive.extractfile(name)
    if found is None:
        raise SystemExit(f"{name} is missing from the package.")
    return found.read().decode("utf-8")


def source_lists(folder: Path | None) -> list[list[str]]:
    with package(ENGLISH, folder) as archive:
        text = member(archive, "package/src/frequency_lists.coffee")
    english = {name: words.split(",") for name, words in re.findall(r'^  (\w+): "([^"]*)"\.split\(","\)', text, re.M)}
    lists = [english[name][:count] for name, count in ENGLISH_LISTS]
    with package(SPANISH, folder) as archive:
        lists += [json.loads(member(archive, f"package/src/{name}.json"))[:count] for name, count in SPANISH_LISTS]
    return lists


def plain(word: str) -> str:
    """Lower case without accents, the way the estimate compares words."""
    letters = unicodedata.normalize("NFD", word.lower())
    return "".join(char for char in letters if not unicodedata.combining(char))


def merged(lists: list[list[str]]) -> list[str]:
    """The first of each list, then the second of each, and so on, without repeats."""
    found: dict[str, None] = {}
    for rank in range(max(len(words) for words in lists)):
        for words in lists:
            if rank >= len(words):
                continue
            word = plain(words[rank])
            if not word.isascii() or not word.isalnum() or word in found:
                continue
            if not MIN_WORD_LENGTH <= len(word) <= generator.MAX_WORD_LENGTH:
                continue
            if len(found) >= LAST_LINE_FOR_LENGTH.get(len(word), len(found) + 1):
                continue
            found[word] = None
    return list(found)


def main(argv: list[str]) -> int:
    words = merged(source_lists(Path(argv[1]) if len(argv) > 1 else None))
    output = "\n".join(words) + "\n"
    for path in OUTPUTS:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(output, encoding="ascii", newline="\n")
    print(f"Wrote {len(words)} words, {len(output)} bytes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
