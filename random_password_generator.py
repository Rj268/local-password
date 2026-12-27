#!/usr/bin/env python3
"""Generate cryptographically secure random passwords and passphrases.

Interactive prompts match a simple question-and-answer flow. Pass ``--length``
to generate a character password, or ``--passphrase`` for random words.
Character selection is uniform: each distinct character is equally likely, and
a long enough password includes at least one character from every selected group.

The password is printed and can be copied. It is never written to a file.
"""

from __future__ import annotations

import argparse
import math
import secrets
import shutil
import string
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

from i18n import _

MIN_PASSWORD_LENGTH = 1
MAX_PASSWORD_LENGTH = 1024
MAX_PASSWORD_COUNT = 100
MIN_WORD_COUNT = 1
MAX_WORD_COUNT = 20
DEFAULT_WORD_COUNT = 6
# An 8-character mix is about 50 bits. Six words from the EFF list are about 78.
STRONG_ENTROPY_BITS = 75
VERY_WEAK_ENTROPY_BITS = 28
WEAK_ENTROPY_BITS = 50
VERY_STRONG_ENTROPY_BITS = 100
# Characters that are easy to misread in many fonts: 0/O, 1/l/I, and a bar.
AMBIGUOUS_CHARACTERS = "0Ool1I|"
# Metacharacters that change meaning when pasted into a shell unquoted.
SHELL_SENSITIVE_CHARACTERS = "!\"#$&'()*;<>?\\`|[]~{}"
PASSPHRASE_SEPARATORS = (" ", "-", "_", ".")
MAX_EXCLUDE_LENGTH = 200


def app_root() -> Path:
    """Directory that holds this program and the wordlist.

    A frozen Windows build unpacks those files into a temporary folder.
    """
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled)
    return Path(__file__).resolve().parent


WORDLIST_PATH = app_root() / "eff_large_wordlist.txt"
# Names, places, everyday words and known passwords, the most common first. The sources are
# in common_words.LICENSE.txt; tools/make_common_words.py makes the file.
COMMON_WORDS_PATH = app_root() / "common_words.txt"
_WORDLIST: tuple[str, ...] | None = None


def without_ambiguous(character_list: str) -> str:
    """Drop characters that are easy to confuse when a password is read or typed."""
    skip = set(AMBIGUOUS_CHARACTERS)
    return "".join(char for char in character_list if char not in skip)


def clean_exclude_characters(value: str) -> str:
    """Normalize a user exclusion list. Each distinct character is kept once."""
    if "\n" in value or "\r" in value:
        raise ValueError(_("Characters to exclude must be on one line."))
    if len(value) > MAX_EXCLUDE_LENGTH:
        raise ValueError(
            _("Characters to exclude must be {count} characters or fewer.").format(count=MAX_EXCLUDE_LENGTH)
        )
    return unique_characters(value)


def without_characters(character_list: str, exclude: str) -> str:
    """Drop every character listed in ``exclude`` from the pool."""
    skip = set(exclude)
    return "".join(char for char in character_list if char not in skip)


def prepare_character_list(
    character_list: str,
    *,
    exclude_ambiguous: bool = False,
    exclude: str = "",
) -> str:
    """Return the distinct characters that will actually be used."""
    pool = unique_characters(character_list)
    if exclude_ambiguous:
        pool = without_ambiguous(pool)
    if exclude:
        pool = without_characters(pool, clean_exclude_characters(exclude))
    if pool:
        return pool
    if (exclude_ambiguous or exclude) and unique_characters(character_list):
        raise ValueError(_("Those exclusions left no characters to use."))
    raise ValueError(_("Choose at least one character type."))


def password_entropy_bits(length: int, pool_size: int) -> float:
    """Estimate the search space as length * log2(pool size).

    The attacker is assumed to know the length and the alphabet. Guaranteeing
    one character from each group trims this number slightly.
    """
    if length <= 0 or pool_size <= 1:
        return 0.0
    return length * math.log2(pool_size)


def special_characters(*, all_special: bool = False) -> str:
    """Return punctuation. The default set is safe to paste into a shell unquoted."""
    if all_special:
        return string.punctuation
    skip = set(SHELL_SENSITIVE_CHARACTERS)
    return "".join(char for char in string.punctuation if char not in skip)


def load_wordlist() -> tuple[str, ...]:
    """Load the EFF large passphrase wordlist. The file itself is unmodified."""
    global _WORDLIST
    if _WORDLIST is not None:
        return _WORDLIST
    try:
        text = WORDLIST_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(_("Could not read the passphrase word list: {problem}").format(problem=exc)) from exc
    words = [line.split()[-1] for line in text.splitlines() if line.split()]
    if len(words) < 1000:
        raise ValueError(_("The passphrase word list is missing or too small."))
    _WORDLIST = tuple(words)
    return _WORDLIST


def passphrase_entropy_bits(word_count: int, wordlist_size: int) -> float:
    """Entropy of a passphrase drawn with replacement from a word list.

    ``generate_passphrase`` uses different words, which is under 0.04 bits less
    for the EFF list at any allowed word count.
    """
    if word_count <= 0 or wordlist_size <= 1:
        return 0.0
    return word_count * math.log2(wordlist_size)


def require_word_count(word_count: int) -> int:
    if isinstance(word_count, bool) or not isinstance(word_count, int):
        raise ValueError(_("Word count must be an integer."))
    if word_count < MIN_WORD_COUNT or word_count > MAX_WORD_COUNT:
        raise ValueError(
            _("Word count must be between {low} and {high}.").format(low=MIN_WORD_COUNT, high=MAX_WORD_COUNT)
        )
    return word_count


def require_separator(separator: str) -> str:
    if separator not in PASSPHRASE_SEPARATORS:
        raise ValueError(_("Choose a word separator: space, hyphen, underscore, or period."))
    return separator


def generate_passphrase(
    word_count: int,
    *,
    wordlist: tuple[str, ...] | None = None,
    separator: str = " ",
    capitalize: bool = False,
) -> str:
    """Build a passphrase of ``word_count`` different words with a fixed separator.

    From four to six EFF words, a draw the vault check would reject (a run of
    common words) is drawn again, so a suggestion is always accepted as a vault
    passphrase. That costs well under 0.01 bits against ``passphrase_entropy_bits``.
    Seven or more words skip the check, which is slow on long text: even the seven
    most common EFF words score about 64 bits.
    """
    word_count = require_word_count(word_count)
    separator = require_separator(separator)
    words = load_wordlist() if wordlist is None else wordlist
    if not words:
        raise ValueError(_("The passphrase word list is empty."))
    distinct = len(set(words))
    bits = passphrase_entropy_bits(word_count, len(words))
    check = PASSPHRASE_MIN_BITS <= bits < PASSPHRASE_CHECK_BELOW_BITS
    for _attempt in range(PASSPHRASE_DRAW_ATTEMPTS):
        passphrase = _draw_passphrase(words, word_count, distinct, separator, capitalize)
        if not check or passphrase_problem(passphrase) is None:
            return passphrase
    return passphrase


def _draw_passphrase(
    words: tuple[str, ...], word_count: int, distinct: int, separator: str, capitalize: bool
) -> str:
    chosen: list[str] = []
    while len(chosen) < word_count:
        word = secrets.choice(words)
        if word not in chosen or distinct < word_count:
            chosen.append(word)
    if capitalize:
        chosen = [word[:1].upper() + word[1:] if word else word for word in chosen]
    return separator.join(chosen)


def unique_characters(character_list: str) -> str:
    """Return each distinct character once, in first-seen order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for char in character_list:
        if char not in seen:
            seen.add(char)
            ordered.append(char)
    return "".join(ordered)


def character_groups(character_list: str) -> list[str]:
    """Split a character pool into digit, letter case, punctuation, and other groups."""
    pool = set(unique_characters(character_list))
    groups = [
        "".join(char for char in string.digits if char in pool),
        "".join(char for char in string.ascii_lowercase if char in pool),
        "".join(char for char in string.ascii_uppercase if char in pool),
        "".join(char for char in string.punctuation if char in pool),
    ]
    known = set("".join(groups))
    extra = "".join(char for char in unique_characters(character_list) if char not in known)
    if extra:
        groups.append(extra)
    return [group for group in groups if group]


def _secure_shuffle(items: list[str]) -> None:
    for index in range(len(items) - 1, 0, -1):
        swap_with = secrets.randbelow(index + 1)
        items[index], items[swap_with] = items[swap_with], items[index]


def require_password_length(length: int) -> int:
    if isinstance(length, bool) or not isinstance(length, int):
        raise ValueError(_("Password length must be an integer."))
    if length < MIN_PASSWORD_LENGTH or length > MAX_PASSWORD_LENGTH:
        raise ValueError(
            _("Password length must be between {low} and {high}.").format(low=MIN_PASSWORD_LENGTH, high=MAX_PASSWORD_LENGTH)
        )
    return length


def generate_password(length: int, character_list: str) -> str:
    """Build a password of ``length`` from ``character_list`` using ``secrets``."""
    length = require_password_length(length)
    pool = unique_characters(character_list)
    if not pool:
        raise ValueError(_("Choose at least one character type."))

    groups = character_groups(pool)
    characters: list[str] = []
    if length >= len(groups):
        characters.extend(secrets.choice(group) for group in groups)
    characters.extend(secrets.choice(pool) for _ in range(length - len(characters)))
    _secure_shuffle(characters)
    return "".join(characters)


def estimated_pool_size(password: str) -> int:
    """Guess the alphabet size from the character classes present in a password."""
    size = 0
    if any(char.islower() for char in password):
        size += len(string.ascii_lowercase)
    if any(char.isupper() for char in password):
        size += len(string.ascii_uppercase)
    if any(char.isdigit() for char in password):
        size += len(string.digits)
    if any(char in string.punctuation for char in password):
        size += len(string.punctuation)
    extras = {
        char
        for char in password
        if not (char.islower() or char.isupper() or char.isdigit() or char in string.punctuation)
    }
    return size + len(extras)


def password_strength_bits(
    password: str,
    pool_size: int | None = None,
    entropy_bits: float | None = None,
) -> float:
    if entropy_bits is not None:
        return entropy_bits
    size = estimated_pool_size(password) if pool_size is None else pool_size
    return password_entropy_bits(len(password), size)


def is_strong_password(
    password: str,
    pool_size: int | None = None,
    *,
    entropy_bits: float | None = None,
) -> bool:
    """A strong password has about 75 bits of entropy or more."""
    return password_strength_bits(password, pool_size, entropy_bits) >= STRONG_ENTROPY_BITS


def strength_tier(entropy_bits: float) -> str:
    """Label search-space size. This is an estimate, not a guarantee."""
    if entropy_bits < VERY_WEAK_ENTROPY_BITS:
        return "Very weak"
    if entropy_bits < WEAK_ENTROPY_BITS:
        return "Weak"
    if entropy_bits < STRONG_ENTROPY_BITS:
        return "Fair"
    if entropy_bits < VERY_STRONG_ENTROPY_BITS:
        return "Strong"
    return "Very strong"


def describe_passwords(
    passwords: list[str],
    pool_size: int | None = None,
    *,
    entropy_bits: float | None = None,
) -> str:
    """Summarize strength and the approximate size of the search space."""
    exact_bits = password_strength_bits(passwords[0], pool_size, entropy_bits)
    bits = round(exact_bits)
    tier = strength_tier(exact_bits)
    if len(passwords) == 1:
        return _("{tier} password; about {bits} bits").format(tier=_tier_text(tier), bits=bits)
    return "\n".join((
        _("About {bits} bits of entropy each.").format(bits=bits),
        _("{count} {tier} passwords.").format(count=len(passwords), tier=_tier_text(tier).lower()),
    ))


def _tier_text(tier: str) -> str:
    """The tier in the reader's language. strength_tier stays English: the app styles by it."""
    return {
        "Very weak": _("Very weak"),
        "Weak": _("Weak"),
        "Fair": _("Fair"),
        "Strong": _("Strong"),
        "Very strong": _("Very strong"),
    }.get(tier, tier)


def can_be_strong(length: int, character_list: str) -> bool:
    pool = unique_characters(character_list)
    return password_entropy_bits(length, len(pool)) >= STRONG_ENTROPY_BITS


def strong_line_message() -> str:
    return _(
        "These options stay under {bits} bits. Add length or more character types to reach a strong password."
    ).format(bits=STRONG_ENTROPY_BITS)


# Vault passphrases protect a file that can be attacked offline, so new ones
# must clear a pattern-aware estimate rather than length alone. The same rules
# are implemented in PassphrasePolicy.kt and PassphrasePolicy.swift and checked against
# shared vectors in android/vault/src/test/resources/passphrase_policy_vectors.json.
PASSPHRASE_MIN_LENGTH = 8
PASSPHRASE_MIN_BITS = 50
# Rejected draws are about 1 in 600 at four words, so 100 tries never run out in practice.
PASSPHRASE_DRAW_ATTEMPTS = 100
PASSPHRASE_CHECK_BELOW_BITS = 80
PASSPHRASE_STRONG_BITS = 65
PASSPHRASE_VERY_STRONG_BITS = 80
MAX_PATTERN_LENGTH = 24
MAX_WORD_LENGTH = 14
MAX_ESTIMATE_LENGTH = 256
COMMON_PASSWORDS = frozenset((
    "000000", "00000000", "1111", "111111", "11111111", "112233", "121212", "123123",
    "123321", "1234", "12345", "123456", "1234567", "12345678", "123456789", "1234567890",
    "123qwe", "159753", "1q2w3e", "1q2w3e4r", "1q2w3e4r5t", "1qaz2wsx", "654321", "666666",
    "696969", "88888888", "987654321", "a123456", "aa123456", "abc123", "abc12345", "abcd1234",
    "abcdef", "admin", "admin123", "administrator", "america", "amanda", "andrew", "angel",
    "apple", "april", "arsenal", "asd123", "asdfgh", "asdfghjkl", "ashley", "august",
    "autumn", "baby", "babygirl", "barcelona", "baseball", "basketball", "batman", "blessed",
    "buddy", "buster", "changeme", "charlie", "cheese", "chelsea", "chocolate", "coffee",
    "computer", "cookie", "corvette", "cowboy", "daniel", "december", "default", "dragon",
    "facebook", "family", "february", "ferrari", "flower", "football", "forever", "freedom",
    "friday", "friends", "george", "ginger", "google", "guest", "harley", "heaven",
    "hello", "hello123", "hockey", "hunter", "iloveu", "iloveyou", "internet", "january",
    "jennifer", "jessica", "jesus", "jordan", "joshua", "july", "june", "killer",
    "letmein", "letmein1", "linux", "liverpool", "localpassword", "login", "london", "love",
    "loveme", "lovely", "lover", "madrid", "maggie", "march", "master", "matthew",
    "michael", "microsoft", "monday", "money", "monkey", "mustang", "mypassword", "newyork",
    "nicole", "november", "october", "paris", "pass", "pass123", "passpass", "password",
    "password1", "password123", "pepper", "pokemon", "princess", "qazwsx", "qweasd", "qwer1234",
    "qwerty", "qwerty1", "qwerty123", "qwertyuiop", "ranger", "robert", "root", "samsung",
    "secret", "secret123", "september", "shadow", "soccer", "spiderman", "spring", "starwars",
    "summer", "sunday", "sunshine", "superman", "temp", "temp123", "test", "test123",
    "testing", "thomas", "tigger", "trustno1", "twitter", "vault", "welcome", "welcome1",
    "whatever", "windows", "winter", "zaq12wsx", "zxcvbnm",
))
_LEET_TABLES = (
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"},
    {"0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"},
)
# Letters with an accent, and the plain letter a word list has instead.
ACCENTED_LETTERS = "àáâãäåçèéêëìíîïñòóôõöøùúûüýÿÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖØÙÚÛÜÝ"
PLAIN_LETTERS = "aaaaaaceeeeiiiinoooooouuuuyyaaaaaaceeeeiiiinoooooouuuuy"
KEYBOARD_ROWS = ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm", "!@#$%^&*()")
_ASCII_LOWER = "abcdefghijklmnopqrstuvwxyz"
_ASCII_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_ASCII_DIGITS = "0123456789"
_WORD_VOCABULARY: frozenset[str] | None = None
_COMMON_WORD_LINES: dict[str, int] | None = None


_ASCII_LOWER_TABLE = str.maketrans(_ASCII_UPPER, _ASCII_LOWER)
_LEET_TRANSLATIONS = tuple(str.maketrans(table) for table in _LEET_TABLES)
_ACCENT_TABLE = str.maketrans(ACCENTED_LETTERS, PLAIN_LETTERS)


def _ascii_lower(text: str) -> str:
    return text.translate(_ASCII_LOWER_TABLE)


def wordlist_vocabulary() -> frozenset[str]:
    """EFF words as a set for the strength estimate. Empty if the list is unavailable."""
    global _WORD_VOCABULARY
    if _WORD_VOCABULARY is None:
        try:
            _WORD_VOCABULARY = frozenset(load_wordlist())
        except ValueError:
            return frozenset()
    return _WORD_VOCABULARY


def common_word_lines() -> dict[str, int]:
    """The line each word has in common_words.txt, the most common first. Empty if the list is unavailable."""
    global _COMMON_WORD_LINES
    if _COMMON_WORD_LINES is None:
        try:
            words = COMMON_WORDS_PATH.read_text(encoding="ascii").split()
        except (OSError, ValueError):
            return {}
        _COMMON_WORD_LINES = {word: line for line, word in enumerate(words, start=1)}
    return _COMMON_WORD_LINES


def guess_pool_size(password: str) -> int:
    """ASCII classes present plus each distinct other character, as an attacker's alphabet."""
    size = 0
    if any(char in _ASCII_LOWER for char in password):
        size += 26
    if any(char in _ASCII_UPPER for char in password):
        size += 26
    if any(char in _ASCII_DIGITS for char in password):
        size += 10
    if any(char in string.punctuation for char in password):
        size += len(string.punctuation)
    known = _ASCII_LOWER + _ASCII_UPPER + _ASCII_DIGITS + string.punctuation
    return size + len({char for char in password if char not in known})


def _case_bits(token: str) -> float:
    upper = sum(1 for char in token if char in _ASCII_UPPER)
    lower = sum(1 for char in token if char in _ASCII_LOWER)
    if upper == 0:
        return 0.0
    if lower == 0 or (upper == 1 and token[0] in _ASCII_UPPER):
        return 1.0
    return float(min(upper, lower)) + 1.0


def _dictionary_cost(token: str, words: frozenset[str]) -> float | None:
    if not 3 <= len(token) <= MAX_WORD_LENGTH:
        return None
    lowered = _ascii_lower(token)
    plain = lowered.translate(_ACCENT_TABLE)
    if not plain.isascii():
        return None
    lines = common_word_lines()
    best: float | None = None
    for translation in (None,) + _LEET_TRANSLATIONS:
        candidate = plain if translation is None else plain.translate(translation)
        if translation is not None and candidate == plain:
            continue
        # How many guesses reach the word: the size of its list, or its line in the ranked one.
        guesses = []
        if candidate in COMMON_PASSWORDS:
            guesses.append(len(COMMON_PASSWORDS))
        if candidate in lines:
            guesses.append(max(lines[candidate], len(COMMON_PASSWORDS)))
        if len(words) > 1 and candidate in words:
            guesses.append(len(words))
        if guesses:
            changed = sum(1 for left, right in zip(lowered, candidate) if left != right)
            cost = math.log2(min(guesses)) + _case_bits(token) + changed
            if best is None or cost < best:
                best = cost
    return best


def _sequence_cost(token: str) -> float | None:
    if len(token) < 3:
        return None
    for alphabet in (_ASCII_LOWER, _ASCII_UPPER, _ASCII_DIGITS):
        if all(char in alphabet for char in token):
            step = ord(token[1]) - ord(token[0])
            if step not in (1, -1):
                return None
            if any(ord(token[k + 1]) - ord(token[k]) != step for k in range(len(token) - 1)):
                return None
            descending = 1.0 if step == -1 else 0.0
            return math.log2(len(alphabet)) + math.log2(len(token)) + descending
    return None


def _keyboard_cost(token: str) -> float | None:
    if len(token) < 4:
        return None
    lowered = _ascii_lower(token)
    for row in KEYBOARD_ROWS:
        if lowered in row or lowered in row[::-1]:
            return math.log2(len(KEYBOARD_ROWS) * 2 * 10) + math.log2(len(token)) + _case_bits(token)
    return None


def _year_cost(token: str) -> float | None:
    if len(token) == 4 and all(char in _ASCII_DIGITS for char in token) and 1900 <= int(token) <= 2099:
        return math.log2(200)
    return None


def _repeat_cost(token: str, text: str, start: int, char_bits: float) -> float | None:
    if len(token) < 3:
        return None
    if all(char == token[0] for char in token):
        return char_bits + math.log2(len(token))
    if start > 0 and text.find(token, 0, start) != -1:
        return math.log2(start) + math.log2(len(token))
    return None


def _pattern_cost(token: str, text: str, start: int, words: frozenset[str], char_bits: float) -> float | None:
    best: float | None = None
    for cost in (
        _dictionary_cost(token, words),
        _sequence_cost(token),
        _keyboard_cost(token),
        _year_cost(token),
        _repeat_cost(token, text, start, char_bits),
    ):
        if cost is not None and (best is None or cost < best):
            best = cost
    return best


def estimate_guess_bits(password: str, words: frozenset[str] | None = None) -> float:
    """Pattern-aware strength estimate in bits for a human-chosen secret.

    Finds the cheapest way to build the text from common passwords, names, places,
    everyday words and EFF words (with capitals, accents and l33t substitutions),
    keyboard runs, alphabet or digit sequences, years, and repeats, charging every
    other character as a random pick from the alphabet in use. An estimate, not a
    guarantee.
    """
    text = unicodedata.normalize("NFC", password)[:MAX_ESTIMATE_LENGTH]
    if not text:
        return 0.0
    vocabulary = wordlist_vocabulary() if words is None else words
    pool = guess_pool_size(text)
    char_bits = math.log2(pool) if pool > 1 else 0.0
    separator_bits = min(char_bits, math.log2(len(PASSPHRASE_SEPARATORS)))
    best = [0.0] + [math.inf] * len(text)
    # runs[unit]: how many characters in a row, ending here, equal the one ``unit`` before.
    runs = [0] * (len(text) // 2 + 1)
    for end in range(1, len(text) + 1):
        step = separator_bits if text[end - 1] in PASSPHRASE_SEPARATORS else char_bits
        best[end] = best[end - 1] + step
        for start in range(max(0, end - MAX_PATTERN_LENGTH), end - 2):
            cost = _pattern_cost(text[start:end], text, start, vocabulary, char_bits)
            if cost is not None and best[start] + cost < best[end]:
                best[end] = best[start] + cost
        # Back-to-back copies of a unit cost the first copy plus log2(copies), at any length.
        for unit in range(1, min(end - 1, len(runs) - 1) + 1):
            runs[unit] = runs[unit] + 1 if text[end - 1] == text[end - 1 - unit] else 0
            copies = (runs[unit] + unit) // unit
            if copies >= 2:
                cost = best[end - (copies - 1) * unit] + math.log2(copies)
                if cost < best[end]:
                    best[end] = cost
    return best[len(text)]


def passphrase_problem(passphrase: str, words: frozenset[str] | None = None) -> str | None:
    """Why a new vault passphrase is not acceptable, or None when it is."""
    if len(passphrase) < PASSPHRASE_MIN_LENGTH:
        return f"Use at least {PASSPHRASE_MIN_LENGTH} characters for the passphrase."
    if _ascii_lower(passphrase.strip()) in COMMON_PASSWORDS:
        return "That passphrase is on lists of common passwords. Choose something else."
    bits = estimate_guess_bits(passphrase, words)
    if bits < PASSPHRASE_MIN_BITS:
        return (
            f"That passphrase is too easy to guess (about {round(bits)} bits; "
            f"{PASSPHRASE_MIN_BITS} needed). Try four or more random words."
        )
    return None


def passphrase_strength_label(passphrase: str, words: frozenset[str] | None = None) -> str:
    """Short live feedback for a passphrase being chosen."""
    if not passphrase:
        return ""
    bits = estimate_guess_bits(passphrase, words)
    if len(passphrase) < PASSPHRASE_MIN_LENGTH or bits < PASSPHRASE_MIN_BITS:
        tier = "Too weak"
    elif bits < PASSPHRASE_STRONG_BITS:
        tier = "Acceptable"
    elif bits < PASSPHRASE_VERY_STRONG_BITS:
        tier = "Strong"
    else:
        tier = "Very strong"
    return f"{tier}: about {round(bits)} bits (estimate)."


def _copy_with_pyperclip(password: str) -> bool:
    try:
        import pyperclip
    except ImportError:
        return False
    try:
        pyperclip.copy(password)
    except pyperclip.PyperclipException as exc:
        print(_("Error copying password to clipboard: {problem}").format(problem=exc), file=sys.stderr)
        return False
    return True


def _windows_open_clipboard(user32, attempts: int = 12) -> bool:
    """Retry OpenClipboard — GTK often holds it briefly on Windows."""
    for attempt in range(attempts):
        if user32.OpenClipboard(None):
            return True
        if attempt + 1 < attempts:
            time.sleep(0.02)
    return False


WINDOWS_CF_UNICODETEXT = 13
WINDOWS_GMEM_MOVEABLE = 0x0002
# Registered formats that keep a copy out of Win+V history and cloud clipboard sync.
WINDOWS_CLIPBOARD_EXCLUSION_FORMATS = (
    "ExcludeClipboardContentFromMonitorProcessing",
    "CanIncludeInClipboardHistory",
    "CanUploadToCloudClipboard",
)
_WINDOWS_CLIPBOARD_API: tuple | None = None


def configure_windows_clipboard_api(ctypes_module, user32, kernel32) -> None:
    """Declare Win32 signatures so 64-bit handles and pointers are not truncated to int."""
    handle = ctypes_module.c_void_p
    win_bool = ctypes_module.c_int
    uint = ctypes_module.c_uint
    for library, name, restype, argtypes in (
        (user32, "OpenClipboard", win_bool, [handle]),
        (user32, "CloseClipboard", win_bool, []),
        (user32, "EmptyClipboard", win_bool, []),
        (user32, "SetClipboardData", handle, [uint, handle]),
        (user32, "GetClipboardData", handle, [uint]),
        (user32, "RegisterClipboardFormatW", uint, [ctypes_module.c_wchar_p]),
        (kernel32, "GlobalAlloc", handle, [uint, ctypes_module.c_size_t]),
        (kernel32, "GlobalLock", handle, [handle]),
        (kernel32, "GlobalUnlock", win_bool, [handle]),
        (kernel32, "GlobalFree", handle, [handle]),
    ):
        function = getattr(library, name)
        function.restype = restype
        function.argtypes = argtypes


def _windows_clipboard_api() -> tuple:
    global _WINDOWS_CLIPBOARD_API
    if _WINDOWS_CLIPBOARD_API is None:
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        configure_windows_clipboard_api(ctypes, user32, kernel32)
        _WINDOWS_CLIPBOARD_API = (ctypes, user32, kernel32)
    return _WINDOWS_CLIPBOARD_API


def _windows_set_clipboard_bytes(ctypes_module, user32, kernel32, format_id: int, data: bytes) -> bool:
    """Hand one block of global memory to the open clipboard. Frees it on failure."""
    handle = kernel32.GlobalAlloc(WINDOWS_GMEM_MOVEABLE, len(data))
    if not handle:
        return False
    try:
        locked = kernel32.GlobalLock(handle)
        if not locked:
            return False
        try:
            ctypes_module.memmove(locked, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(format_id, handle):
            return False
        handle = None
        return True
    finally:
        if handle:
            kernel32.GlobalFree(handle)


def copy_with_windows_api(password: str, ctypes_module, user32, kernel32) -> bool:
    """Copy text with the given Win32 libraries and opt it out of clipboard history and sync."""
    data = password.encode("utf-16-le") + b"\0\0"
    if not _windows_open_clipboard(user32):
        return False
    try:
        if not user32.EmptyClipboard():
            return False
        if not _windows_set_clipboard_bytes(
            ctypes_module, user32, kernel32, WINDOWS_CF_UNICODETEXT, data
        ):
            return False
        for name in WINDOWS_CLIPBOARD_EXCLUSION_FORMATS:
            format_id = user32.RegisterClipboardFormatW(name)
            if format_id:
                # A DWORD 0 means "no" for the Can* formats; any data works for Exclude*.
                _windows_set_clipboard_bytes(
                    ctypes_module, user32, kernel32, format_id, b"\0\0\0\0"
                )
        return True
    finally:
        user32.CloseClipboard()


def copy_with_windows(password: str) -> bool:
    """Copy with the Windows clipboard. The password is not a command argument."""
    if sys.platform != "win32":
        return False
    ctypes_module, user32, kernel32 = _windows_clipboard_api()
    return copy_with_windows_api(password, ctypes_module, user32, kernel32)


def read_windows_clipboard_text_api(ctypes_module, user32, kernel32) -> str | None:
    if not _windows_open_clipboard(user32):
        return None
    try:
        handle = user32.GetClipboardData(WINDOWS_CF_UNICODETEXT)
        if not handle:
            return None
        locked = kernel32.GlobalLock(handle)
        if not locked:
            return None
        try:
            return ctypes_module.wstring_at(locked)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def read_windows_clipboard_text() -> str | None:
    """Read Unicode text from the Windows clipboard, or None."""
    if sys.platform != "win32":
        return None
    ctypes_module, user32, kernel32 = _windows_clipboard_api()
    return read_windows_clipboard_text_api(ctypes_module, user32, kernel32)


def clear_windows_clipboard() -> bool:
    """Empty the Windows clipboard. Best-effort."""
    if sys.platform != "win32":
        return False
    _ctypes_module, user32, _kernel32 = _windows_clipboard_api()
    if not _windows_open_clipboard(user32):
        return False
    try:
        return bool(user32.EmptyClipboard())
    finally:
        user32.CloseClipboard()


def _copy_with_xclip(password: str) -> bool:
    """Hand the password to xclip on standard input so it stays in memory."""
    if shutil.which("xclip") is None:
        return False
    try:
        subprocess.run(
            ["xclip", "-selection", "clipboard", "-in"],
            input=password.encode("utf-8"),
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def copy_to_clipboard(password: str) -> bool:
    """Place the password on the clipboard. Nothing is written to disk."""
    # Win32 first: only that path keeps the password out of clipboard history.
    if copy_with_windows(password) or _copy_with_pyperclip(password) or _copy_with_xclip(password):
        print(_("Password copied."), file=sys.stderr)
        return True
    print(_("Could not copy to the clipboard."), file=sys.stderr)
    return False


def _read_line(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:
        print()
        raise SystemExit(1) from None


def ask_yes_no(prompt: str) -> bool:
    while True:
        answer = _read_line(prompt).strip().lower()
        # English answers always work; a translation can add its own words for yes and no.
        if answer in {"y", "yes", _("y"), _("yes")}:
            return True
        if answer in {"n", "no", _("n"), _("no")}:
            return False
        print(_("Please answer yes or no."))


def get_valid_integer_input(
    prompt: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    while True:
        raw_value = _read_line(prompt)
        try:
            value = int(raw_value.strip())
        except ValueError:
            print(_("Please enter a valid integer."))
            continue
        if minimum is not None and value < minimum:
            print(_("Please enter a number of at least {minimum}.").format(minimum=minimum))
            continue
        if maximum is not None and value > maximum:
            print(_("Please enter a number no greater than {maximum}.").format(maximum=maximum))
            continue
        return value


def choose_character_types() -> str | None:
    print(_("Choose the character types to include in your password:"))
    print(_("1. Digits (0-9)"))
    print(_("2. Letters (both uppercase and lowercase)"))
    print(_("3. Special characters (shell-safe, such as @%+=)"))
    print(_("4. Finish"))

    selected: set[int] = set()
    included = {
        1: (_("Added digits."), _("Digits are already included.")),
        2: (_("Added letters."), _("Letters are already included.")),
        3: (_("Added special characters."), _("Special characters are already included.")),
    }
    while True:
        choice = get_valid_integer_input(_("Pick a number (1-4): "))
        if choice in included:
            added, already = included[choice]
            if choice in selected:
                print(already)
                continue
            selected.add(choice)
            print(added)
        elif choice == 4:
            if not selected:
                print(_("You have chosen to exit."))
                return None
            return _pool_from_choices(selected)
        else:
            print(_("Invalid option. Please pick a number between 1 and 4."))


def _pool_from_choices(selected: set[int]) -> str:
    parts: list[str] = []
    if 1 in selected:
        parts.append(string.digits)
    if 2 in selected:
        parts.append(string.ascii_letters)
    if 3 in selected:
        parts.append(special_characters())
    return "".join(parts)


def _warn_if_cannot_be_strong(length: int, character_list: str) -> None:
    if can_be_strong(length, character_list):
        return
    print(strong_line_message())


def offer_copy(password: str) -> None:
    """Copy is the only way out. Declining leaves the password on screen only."""
    if not ask_yes_no(_("Copy the password to the clipboard? (yes/no): ")):
        print(_("Password was not copied."))
        return
    copy_to_clipboard(password)


def run_interactive_passphrase() -> None:
    word_count = get_valid_integer_input(
        _("How many words ({low}-{high}, 6 is a readable default): ").format(low=MIN_WORD_COUNT, high=MAX_WORD_COUNT),
        minimum=MIN_WORD_COUNT,
        maximum=MAX_WORD_COUNT,
    )
    try:
        wordlist = load_wordlist()
        passphrase = generate_passphrase(word_count, wordlist=wordlist)
    except ValueError as exc:
        print(_("Error: {problem}").format(problem=exc))
        return
    print(_("Generated Passphrase:"), passphrase)
    offer_copy(passphrase)
    bits = passphrase_entropy_bits(word_count, len(wordlist))
    print(describe_passwords([passphrase], entropy_bits=bits))


def run_interactive() -> None:
    print(_("Welcome to the Password Generator"))
    print(_("Follow the prompts to create a secure password."))
    print(_("The password is shown here and can be copied. It is not written to a file."))
    print(
        _(
            "A strong password has about {bits} bits of entropy or more. "
            "Sixteen random characters, or six random words, reaches that."
        ).format(bits=STRONG_ENTROPY_BITS)
    )
    if ask_yes_no(_("Generate a word passphrase? (yes/no): ")):
        run_interactive_passphrase()
        return

    length = get_valid_integer_input(
        _("Enter password length (e.g., 16): "),
        minimum=MIN_PASSWORD_LENGTH,
        maximum=MAX_PASSWORD_LENGTH,
    )
    character_list = choose_character_types()
    if character_list is None:
        return

    exclude_ambiguous = False
    if any(char in AMBIGUOUS_CHARACTERS for char in character_list):
        exclude_ambiguous = ask_yes_no(
            _("Exclude ambiguous characters (0, O, o, 1, l, I, |)? (yes/no): ")
        )
    try:
        character_list = prepare_character_list(
            character_list,
            exclude_ambiguous=exclude_ambiguous,
        )
    except ValueError as exc:
        print(_("Error: {problem}").format(problem=exc))
        return

    _warn_if_cannot_be_strong(length, character_list)
    password = generate_password(length, character_list)
    print(_("Generated Password:"), password)
    offer_copy(password)
    print(describe_passwords([password], len(character_list)))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=_("Generate a cryptographically secure random password."),
        epilog=_(
            "With no options, the generator asks questions interactively. "
            "The password is printed and can be copied. It is not written to a file."
        ),
    )
    parser.add_argument(
        "-l",
        "--length",
        type=int,
        help=_("Password length ({low}-{high})").format(low=MIN_PASSWORD_LENGTH, high=MAX_PASSWORD_LENGTH),
    )
    parser.add_argument("-d", "--digits", action="store_true", help=_("Include digits 0-9"))
    parser.add_argument(
        "-a",
        "--letters",
        action="store_true",
        help=_("Include uppercase and lowercase letters"),
    )
    parser.add_argument(
        "-s",
        "--special",
        action="store_true",
        help=_("Include shell-safe special characters such as @%%+="),
    )
    parser.add_argument(
        "--all-special",
        action="store_true",
        help=_("Include every punctuation character, including quotes, backticks, and backslashes"),
    )
    parser.add_argument(
        "--passphrase",
        action="store_true",
        help=_("Generate {count} random words instead of a character password").format(count=DEFAULT_WORD_COUNT),
    )
    parser.add_argument(
        "-w",
        "--words",
        type=int,
        default=None,
        help=_("Passphrase length in words ({low}-{high})").format(low=MIN_WORD_COUNT, high=MAX_WORD_COUNT),
    )
    parser.add_argument(
        "--no-ambiguous",
        action="store_true",
        help=_("Leave out easily confused characters ({characters})").format(characters=AMBIGUOUS_CHARACTERS),
    )
    parser.add_argument(
        "--exclude",
        default="",
        help=_("Extra characters to leave out of the password alphabet"),
    )
    parser.add_argument(
        "-n",
        "--count",
        type=int,
        default=None,
        help=_("How many passwords to generate (1-{high})").format(high=MAX_PASSWORD_COUNT),
    )
    parser.add_argument(
        "-c",
        "--copy",
        action="store_true",
        help=_("Copy the password to the clipboard"),
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help=_("Print only the password"),
    )
    return parser


def _noninteractive_pool(args: argparse.Namespace) -> str:
    class_chosen = args.digits or args.letters or args.special
    if not class_chosen:
        return string.digits + string.ascii_letters + special_characters(all_special=args.all_special)
    parts: list[str] = []
    if args.digits:
        parts.append(string.digits)
    if args.letters:
        parts.append(string.ascii_letters)
    if args.special or args.all_special:
        parts.append(special_characters(all_special=args.all_special))
    return "".join(parts)


def _passphrase_requested(args: argparse.Namespace) -> bool:
    return args.passphrase or args.words is not None


def _reject_mixed_passphrase_options(args: argparse.Namespace) -> None:
    character_options = any(
        (
            args.length is not None,
            args.digits,
            args.letters,
            args.special,
            args.all_special,
            args.no_ambiguous,
            bool(args.exclude),
        )
    )
    if _passphrase_requested(args) and character_options:
        print(
            _("Error: a passphrase is made of words. Leave off --length and the character-type options."),
            file=sys.stderr,
        )
        raise SystemExit(2)


def _password_count(args: argparse.Namespace) -> int:
    count = 1 if args.count is None else args.count
    if isinstance(count, bool) or not isinstance(count, int):
        raise ValueError(_("Password count must be an integer."))
    if count < 1 or count > MAX_PASSWORD_COUNT:
        raise ValueError(_("Password count must be between 1 and {high}.").format(high=MAX_PASSWORD_COUNT))
    return count


def _passwords_as_text(passwords: list[str]) -> str:
    if len(passwords) == 1:
        return passwords[0]
    return "\n".join(passwords)


def _generate_values(args: argparse.Namespace) -> tuple[list[str], str]:
    """Return the generated secrets and the strength report for them."""
    count = _password_count(args)
    if _passphrase_requested(args):
        word_count = DEFAULT_WORD_COUNT if args.words is None else require_word_count(args.words)
        wordlist = load_wordlist()
        values = [generate_passphrase(word_count, wordlist=wordlist) for _ in range(count)]
        bits = passphrase_entropy_bits(word_count, len(wordlist))
        return values, describe_passwords(values, entropy_bits=bits)

    require_password_length(args.length)
    character_list = prepare_character_list(
        _noninteractive_pool(args),
        exclude_ambiguous=args.no_ambiguous,
        exclude=args.exclude,
    )
    values = [generate_password(args.length, character_list) for _ in range(count)]
    return values, describe_passwords(values, len(character_list))


def run_noninteractive(args: argparse.Namespace) -> None:
    _reject_mixed_passphrase_options(args)
    if args.length is None and not _passphrase_requested(args):
        print("Error: --length is required when other options are set.", file=sys.stderr)
        raise SystemExit(2)

    explicit_types = args.digits or args.letters or args.special
    try:
        values, report = _generate_values(args)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    print(_passwords_as_text(values))
    sys.stdout.flush()
    if not args.quiet:
        if not _passphrase_requested(args) and not explicit_types:
            print(
                "Password uses digits, letters, and special characters.",
                file=sys.stderr,
            )
        if args.all_special:
            print(
                "Special characters include quotes, backticks, and backslashes.",
                file=sys.stderr,
            )
        if args.no_ambiguous:
            print(
                f"Ambiguous characters left out: {AMBIGUOUS_CHARACTERS}.",
                file=sys.stderr,
            )
        if args.exclude:
            print(
                f"Extra characters left out: {clean_exclude_characters(args.exclude)}.",
                file=sys.stderr,
            )
        if not _passphrase_requested(args) and not can_be_strong(args.length, prepare_character_list(
            _noninteractive_pool(args),
            exclude_ambiguous=args.no_ambiguous,
            exclude=args.exclude,
        )):
            print(strong_line_message(), file=sys.stderr)
        print(report, file=sys.stderr)

    if args.copy and not copy_to_clipboard(_passwords_as_text(values)):
        raise SystemExit(1)


def main(argv: list[str] | None = None) -> None:
    args = _build_parser().parse_args(argv)
    interactive = not any(
        (
            args.length is not None,
            args.digits,
            args.letters,
            args.special,
            args.all_special,
            args.passphrase,
            args.words is not None,
            args.no_ambiguous,
            bool(args.exclude),
            args.count is not None,
            args.copy,
            args.quiet,
        )
    )
    if interactive:
        run_interactive()
        return
    run_noninteractive(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
        raise SystemExit(130) from None
