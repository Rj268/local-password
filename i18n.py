"""Translation lookup for the desktop app. The English text is the message id.

Translations are read from locale/<language>/LC_MESSAGES/local-password.mo next to
this file, chosen by LANGUAGE, LC_ALL, LC_MESSAGES or LANG. With none installed the
English text is shown. Setting LOCAL_PASSWORD_PSEUDO_LOCALE=1 shows every
translatable string accented, bracketed and about 30% longer, so untranslated
text and clipped layouts stand out.
"""

from __future__ import annotations

import gettext as _gettext
import os
import re
from pathlib import Path

DOMAIN = "local-password"
LOCALE_DIR = Path(__file__).resolve().parent / "locale"
PSEUDO_LOCALE_ENV = "LOCAL_PASSWORD_PSEUDO_LOCALE"
PSEUDO_START = "[!! "
PSEUDO_END = " !!]"

_ACCENTED = str.maketrans(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "áƀçđéƒğĥíĵķĺɱñóƥʠŕšŧúʋŵẋýžÁƁÇĐÉƑĞĤÍĴĶĹṀÑÓƤɊŔŠŦÚṼŴẊÝŽ",
)
# Replacement fields and escaped braces must survive for str.format.
_FIELDS = re.compile(r"(\{\{|\}\}|\{[^{}]*\})")

_translation = _gettext.translation(DOMAIN, localedir=str(LOCALE_DIR), fallback=True)
_pseudo = os.environ.get(PSEUDO_LOCALE_ENV, "") not in ("", "0")


def pseudo(text: str) -> str:
    """Accent and pad text the way the pseudo-locale shows it."""
    parts = _FIELDS.split(text)
    body = "".join(part if index % 2 else part.translate(_ACCENTED) for index, part in enumerate(parts))
    padding = "~" * max(1, len(text) * 3 // 10)
    return f"{PSEUDO_START}{body} {padding}{PSEUDO_END}"


def _(message: str) -> str:
    text = _translation.gettext(message)
    return pseudo(text) if _pseudo else text


def ngettext(singular: str, plural: str, count: int) -> str:
    text = _translation.ngettext(singular, plural, count)
    return pseudo(text) if _pseudo else text
