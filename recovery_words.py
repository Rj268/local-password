"""Recovery words entries: a wallet seed phrase or another app's recovery words. No I/O.

The words are stored in the entry's password field, one space between words,
and the entry carries "kind": "recovery_words". Older versions keep that field
untouched as an extra and show the entry as a password. Android reads the same
field (RecoveryWords.kt). These entries are never offered for browser fill or
autofill, never sent to the breach check, and never counted as weak or reused.
"""

from __future__ import annotations

import re

from i18n import _

KIND_KEY = "kind"
RECOVERY_WORDS = "recovery_words"
MAX_WORDS = 48
MAX_WORDS_LENGTH = 1000
# "1." or "12)" on its own, or glued to the word that follows ("1.abandon").
_NUMBERING = re.compile(r"^[0-9]{1,2}[.):]")


def is_recovery_words(item) -> bool:
    """True for an entry saved as recovery words."""
    return item.extras.get(KIND_KEY) == RECOVERY_WORDS


def holds_password(item) -> bool:
    """True for an entry with a password: not recovery words, not a login with only a passkey or a code."""
    return bool(item.password) and not is_recovery_words(item)


def password_entries(items: list) -> list:
    """Entries that hold a password, leaving out recovery words and logins with no password."""
    return [item for item in items if holds_password(item)]


def clean_words(text: str) -> str:
    """The stored form: the words in order, one space apart.

    Line breaks, tabs and repeated spaces become one space, a trailing comma or
    semicolon is dropped, and list numbering such as "1." or "12)" is removed.
    A bare number stays, because some recovery codes are numbers. Letter case
    is kept. Raises ValueError when nothing is left or the list is too long.
    """
    words = []
    for token in text.split():
        token = _NUMBERING.sub("", token).rstrip(",;")
        if token:
            words.append(token)
    if not words:
        raise ValueError(_("Enter the recovery words to save."))
    joined = " ".join(words)
    if len(words) > MAX_WORDS or len(joined) > MAX_WORDS_LENGTH:
        raise ValueError(
            _("That is more than {count} words. Save each set of recovery words as its own entry.").format(
                count=MAX_WORDS
            )
        )
    return joined


def word_list(stored: str) -> list[str]:
    """The saved words, in order."""
    return stored.split()


def numbered(stored: str) -> list[str]:
    """Each word with its position, as "1. word"."""
    return [f"{index}. {word}" for index, word in enumerate(word_list(stored), start=1)]
