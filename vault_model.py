"""Saved entry records, the timestamps stored on them, and the checks on each field. No I/O."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from i18n import _
from sign_in import needs_no_password

MAX_NAME_LENGTH = 80
MAX_USERNAME_LENGTH = 200
MAX_URL_LENGTH = 500
MAX_NOTES_LENGTH = 2000
MAX_CATEGORY_LENGTH = 40
KNOWN_ENTRY_KEYS = frozenset(
    {
        "name",
        "password",
        "username",
        "url",
        "notes",
        "category",
        "favorite",
        "archived",
        "created",
        "modified",
        "history",
        "last_used",
    }
)
MAX_PASSWORD_HISTORY = 5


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


# The clean_ functions are for what the user types and imports. A login read from a vault
# passes any_length=True: one field over a limit must not keep the whole vault closed.


def clean_username(value: str, *, any_length: bool = False) -> str:
    text = value.strip()
    if len(text) > MAX_USERNAME_LENGTH and not any_length:
        raise ValueError(_("The username must be {MAX_USERNAME_LENGTH} characters or fewer.").format(MAX_USERNAME_LENGTH=MAX_USERNAME_LENGTH))
    return text


def clean_url(value: str, *, any_length: bool = False) -> str:
    text = value.strip()
    if len(text) > MAX_URL_LENGTH and not any_length:
        raise ValueError(_("The URL must be {MAX_URL_LENGTH} characters or fewer.").format(MAX_URL_LENGTH=MAX_URL_LENGTH))
    return text


def clean_notes(value: str, *, any_length: bool = False) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_NOTES_LENGTH and not any_length:
        raise ValueError(_("Notes must be {MAX_NOTES_LENGTH} characters or fewer.").format(MAX_NOTES_LENGTH=MAX_NOTES_LENGTH))
    return text


def clean_category(value: str, *, any_length: bool = False) -> str:
    text = " ".join(value.strip().split())
    if len(text) > MAX_CATEGORY_LENGTH and not any_length:
        raise ValueError(_("The category must be {MAX_CATEGORY_LENGTH} characters or fewer.").format(MAX_CATEGORY_LENGTH=MAX_CATEGORY_LENGTH))
    return text


def _history_after_change(
    old_password: str,
    history: tuple[PasswordRevision, ...],
    *,
    replaced_at: str | None = None,
) -> tuple[PasswordRevision, ...]:
    """Push the old password onto history, newest first, capped."""
    secret = _password_line(old_password)
    when = replaced_at or utc_now()
    revisions: list[PasswordRevision] = [PasswordRevision(secret, when)]
    for item in history:
        try:
            previous = _password_line(item.password)
        except ValueError:
            continue
        if previous == secret:
            continue
        if any(previous == kept.password for kept in revisions):
            continue
        revisions.append(PasswordRevision(previous, item.replaced_at))
        if len(revisions) >= MAX_PASSWORD_HISTORY:
            break
    return tuple(revisions[:MAX_PASSWORD_HISTORY])


def with_changed_password(item: SavedPassword, new_password: str) -> SavedPassword:
    """Swap the password and keep the old one in history.

    The new password may be empty only when the login has a passkey or a website
    code; an empty old password is not added to history.
    """
    secret = stored_password(replace(item, password=new_password))
    if secret == item.password:
        return item
    history = _history_after_change(item.password, item.history) if item.password else item.history
    return replace(
        item,
        password=secret,
        modified=utc_now(),
        history=history,
    )


def clean_name(name: str, *, any_length: bool = False) -> str:
    """Collapse a purpose label to one short line."""
    if "\n" in name or "\r" in name:
        raise ValueError(_("The name must be a single line."))
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValueError(_("Name this password so you can recognize it later."))
    if len(cleaned) > MAX_NAME_LENGTH and not any_length:
        raise ValueError(_("The name must be {MAX_NAME_LENGTH} characters or fewer.").format(MAX_NAME_LENGTH=MAX_NAME_LENGTH))
    return cleaned


def _password_line(password: str) -> str:
    if not password or "\n" in password or "\r" in password:
        raise ValueError(_("A password must be a single line."))
    return password


def stored_password(item: SavedPassword) -> str:
    """The password as saved: empty only for a login that has a passkey or a website code instead."""
    if not item.password and needs_no_password(item.extras):
        return ""
    return _password_line(item.password)
