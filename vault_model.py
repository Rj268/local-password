"""Saved entry records and the timestamps stored on them. No I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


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
