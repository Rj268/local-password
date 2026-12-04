"""Saved entry records and the timestamps stored on them. No I/O."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

MAX_NAME_LENGTH = 80


@dataclass(frozen=True)
class PasswordRevision:
    """One previous password kept after a replace or edit."""

    password: str
    replaced_at: str = ""


@dataclass(frozen=True)
class SavedPassword:
    name: str
    password: str
    username: str = ""
    url: str = ""
    notes: str = ""
    category: str = ""
    favorite: bool = False
    archived: bool = False
    created: str = ""
    modified: str = ""
    last_used: str = ""
    history: tuple[PasswordRevision, ...] = ()
    extras: dict[str, object] = field(default_factory=dict)


def utc_now() -> str:
    """UTC timestamp for created/modified fields."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def stamp_date(stamp: str) -> str:
    """Return YYYY-MM-DD from an ISO timestamp, or empty when missing."""
    text = stamp.strip()
    if len(text) < 10:
        return ""
    return text[:10]


def active_saved_entries(items: list[SavedPassword]) -> list[SavedPassword]:
    """Entries that are not archived."""
    return [item for item in items if not item.archived]


def name_key(name: str) -> str:
    """Two entry names are the same name when their keys match.

    Letter case is ignored, and so is whether accents are typed composed or
    decomposed. The key is the composed (NFC) name upper-cased, then
    lower-cased, which Android computes the same way, so `Gmail`, `GMAIL` and
    `gmail` or `STRASSE` and `straße` are one name on both.
    """
    return unicodedata.normalize("NFC", name).upper().lower()


def numbered_name(name: str, keys: set[str] | dict[str, int]) -> str:
    """name (2), name (3), ... the first whose key is not in keys; cut to fit MAX_NAME_LENGTH."""
    number = 2
    while True:
        suffix = f" ({number})"
        base = name[: MAX_NAME_LENGTH - len(suffix)].rstrip() if len(name) + len(suffix) > MAX_NAME_LENGTH else name
        candidate = f"{base}{suffix}"
        if name_key(candidate) not in keys:
            return candidate
        number += 1


def distinct_names(items: list[SavedPassword]) -> list[SavedPassword]:
    """Rename entries whose names are the same apart from letter case.

    In each such group the name that sorts first (by code point) stays, and the
    others become "name (2)" and so on, so every device picks the same renames
    whatever order it holds the entries in. Order and timestamps are kept.
    """
    groups: dict[str, list[int]] = {}
    for index, item in enumerate(items):
        groups.setdefault(name_key(item.name), []).append(index)
    if all(len(members) == 1 for members in groups.values()):
        return list(items)
    keys = set(groups)
    result = list(items)
    for key in sorted(groups):
        members = sorted(groups[key], key=lambda index: items[index].name)
        for index in members[1:]:
            fresh = numbered_name(items[index].name, keys)
            keys.add(name_key(fresh))
            result[index] = replace(items[index], name=fresh)
    return result
