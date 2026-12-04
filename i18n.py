"""Translation lookup for the desktop app. The English text is the message id.

Translations are read from locale/<language>/LC_MESSAGES/local-password.mo next to
this file, chosen by LANGUAGE, LC_ALL, LC_MESSAGES or LANG. Apps started from the
Windows Start menu or the macOS Finder usually have none of those set, so the
system's own language setting is asked instead. With no translation installed for
the language the English text is shown. tools/compile_messages.py builds the .mo
files from po/<language>.po. Setting LOCAL_PASSWORD_PSEUDO_LOCALE=1 shows every
translatable string accented, bracketed and about 30% longer, so untranslated
text and clipped layouts stand out.
"""

from __future__ import annotations

import gettext as _gettext
import os
import re
import subprocess
import sys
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

_LANGUAGE_VARIABLES = ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")


def system_languages() -> list[str] | None:
    """The language to use when no locale variable names one, as gettext expects it ("es_ES").

    None leaves the choice to gettext, which reads the variables itself.
    """
    if any(os.environ.get(name) for name in _LANGUAGE_VARIABLES):
        return None
    name = ""
    try:
        if sys.platform == "win32":
            import ctypes

            buffer = ctypes.create_unicode_buffer(85)
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buffer, len(buffer)):  # type: ignore[attr-defined]
                name = buffer.value
        elif sys.platform == "darwin":
            name = subprocess.run(
                ["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True, timeout=2, check=False
            ).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    name = name.strip().replace("-", "_").split("@", 1)[0]
    return [name, name.split("_", 1)[0]] if re.fullmatch(r"[A-Za-z]{2,3}(_\w+)?", name) else None


_translation = _gettext.translation(
    DOMAIN, localedir=str(LOCALE_DIR), languages=system_languages(), fallback=True
)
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
