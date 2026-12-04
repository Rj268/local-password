"""Password generation for the window: checked options, one or many results, and their strength.

No GTK. password_app re-exports these names for older callers.
"""

from __future__ import annotations

import math
import string
from dataclasses import dataclass

import random_password_generator as generator
from i18n import _

METER_CAP_BITS = 256


@dataclass(frozen=True)
class Generated:
    text: str
    label: str
    bits_label: str
    fraction: float
    note: str


def _flag(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(_("{name} must be true or false.").format(name=name))
    return value


def _count(count: object) -> int:
    if isinstance(count, bool) or not isinstance(count, int):
        raise ValueError(_("Count must be an integer."))
    if count < 1 or count > generator.MAX_PASSWORD_COUNT:
        raise ValueError(_("Count must be between 1 and {MAX_PASSWORD_COUNT}.").format(MAX_PASSWORD_COUNT=generator.MAX_PASSWORD_COUNT))
    return count


def character_pool(
    *,
    digits: bool = False,
    uppercase: bool = False,
    lowercase: bool = False,
    symbols: bool = False,
    exclude_ambiguous: bool = False,
    exclude: str = "",
    letters: bool | None = None,
) -> str:
    """Build the alphabet. Symbols include quotes, backticks, and backslashes.

    ``letters=True`` turns on both uppercase and lowercase for older callers.
    """
    digits = _flag(digits, _("Digits"))
    symbols = _flag(symbols, _("Symbols"))
    exclude_ambiguous = _flag(exclude_ambiguous, _("Exclude ambiguous"))
    exclude = generator.clean_exclude_characters(exclude)
    if letters is not None:
        letters = _flag(letters, _("Letters"))
        uppercase = letters
        lowercase = letters
    else:
        uppercase = _flag(uppercase, _("Uppercase"))
        lowercase = _flag(lowercase, _("Lowercase"))
    if not (digits or uppercase or lowercase or symbols):
        raise ValueError(_("Choose at least one character type."))
    parts: list[str] = []
    if digits:
        parts.append(string.digits)
    if uppercase:
        parts.append(string.ascii_uppercase)
    if lowercase:
        parts.append(string.ascii_lowercase)
    if symbols:
        parts.append(generator.special_characters(all_special=True))
    return generator.prepare_character_list(
        "".join(parts),
        exclude_ambiguous=exclude_ambiguous,
        exclude=exclude,
    )


def generate(
    *,
    mode: str,
    length: int,
    words: int,
    count: int,
    digits: bool = True,
    uppercase: bool = True,
    lowercase: bool = True,
    symbols: bool = True,
    exclude_ambiguous: bool = False,
    exclude: str = "",
    letters: bool | None = None,
    separator: str = " ",
    capitalize: bool = False,
) -> Generated:
    """Generate passwords in memory. This function does not write a file."""
    count = _count(count)
    if mode == "passphrase":
        word_count = generator.require_word_count(words)
        wordlist = generator.load_wordlist()
        separator = generator.require_separator(separator)
        capitalize = _flag(capitalize, _("Capitalize"))
        passwords = [
            generator.generate_passphrase(
                word_count,
                wordlist=wordlist,
                separator=separator,
                capitalize=capitalize,
            )
            for _ in range(count)
        ]
        exact = generator.passphrase_entropy_bits(word_count, len(wordlist))
        note = (
            _("Word passphrases are easier to type than random characters of similar strength. "
            "Capital letters and a fixed separator do not add search-space bits.")
        )
        if exact < generator.STRONG_ENTROPY_BITS:
            note = (
                _(
                    "These options stay under {STRONG_ENTROPY_BITS} bits. Add words to reach "
                    "a strong passphrase."
                ).format(STRONG_ENTROPY_BITS=generator.STRONG_ENTROPY_BITS)
            )
    elif mode == "characters":
        exclude = generator.clean_exclude_characters(exclude)
        pool = character_pool(
            digits=digits,
            uppercase=uppercase,
            lowercase=lowercase,
            symbols=symbols,
            exclude_ambiguous=exclude_ambiguous,
            exclude=exclude,
            letters=letters,
        )
        length = generator.require_password_length(length)
        passwords = [generator.generate_password(length, pool) for _ in range(count)]
        exact = generator.password_entropy_bits(length, len(generator.unique_characters(pool)))
        note = "" if generator.can_be_strong(length, pool) else generator.strong_line_message()
        extras: list[str] = []
        if exclude_ambiguous:
            extras.append(_("ambiguous characters (0, O, o, 1, l, I, |)"))
        if exclude:
            extras.append(_("extra characters ({exclude})").format(exclude=exclude))
        if extras and note == "":
            note = _("Left out {items}.").format(items=_(" and ").join(extras))
    else:
        raise ValueError(_("Mode must be characters or passphrase."))

    bits = round(exact)
    return Generated(
        text="\n".join(passwords),
        label=generator.strength_tier(exact),
        bits_label=(_("about {bits} bits") if count == 1 else _("about {bits} bits each")).format(bits=bits),
        fraction=min(exact / METER_CAP_BITS, 1.0),
        note=note,
    )


def strong_replacement_password() -> str:
    """One strong character password for replacing a saved entry."""
    pool = character_pool(digits=True, uppercase=True, lowercase=True, symbols=True)
    unique = generator.unique_characters(pool)
    length = max(
        16,
        math.ceil(generator.STRONG_ENTROPY_BITS / math.log2(len(unique))),
    )
    length = min(length, generator.MAX_PASSWORD_LENGTH)
    return generator.generate_password(length, pool)
