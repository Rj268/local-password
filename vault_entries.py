"""Changes to saved entries, and how the Vault page lists and labels them.

Pure functions over a list of SavedPassword; nothing here reads or writes the vault file.
password_app re-exports these names for older callers.
"""

from __future__ import annotations

import re
import webbrowser
from dataclasses import replace

from i18n import _
from vault_health import HealthIndex
from vault_model import (
    SavedPassword,
    _password_line,
    active_saved_entries,
    clean_category,
    clean_name,
    clean_notes,
    clean_url,
    clean_username,
    name_key,
    stamp_date,
    utc_now,
    with_changed_password,
)
from vault_store import _unique_entry_name, upsert_entry

SAVED_SORT_NAME = "name"
SAVED_SORT_RECENT = "recent"
SAVED_SORT_CHANGED = "changed"
SAVED_SORT_MODES = (SAVED_SORT_NAME, SAVED_SORT_RECENT, SAVED_SORT_CHANGED)
DEFAULT_CATEGORIES = (
    _("Personal"),
    _("Work"),
    _("Banking"),
    _("Social Media"),
    _("Shopping"),
    _("Entertainment"),
    _("Other"),
)


def entry_matches(item: SavedPassword, query: str) -> bool:
    """True when the search text hits name, username, URL, notes, or category."""
    needle = query.strip().casefold()
    if not needle:
        return True
    haystacks = (
        item.name,
        item.username,
        item.url,
        item.notes,
        item.category,
    )
    return any(needle in value.casefold() for value in haystacks if value)


def sorted_saved_entries(
    items: list[SavedPassword],
    mode: str,
    *,
    all_items: list[SavedPassword] | None = None,
    breach_counts: dict[str, int] | None = None,
    health: HealthIndex | None = None,
) -> list[SavedPassword]:
    """Order Saved rows by name, last used, or last changed.

    Name order puts entries needing attention first, judged against `all_items`
    (or `health`, when the caller already built one for that list).
    """
    pool = all_items if all_items is not None else items
    sort_mode = mode if mode in SAVED_SORT_MODES else SAVED_SORT_NAME
    if sort_mode == SAVED_SORT_RECENT:
        used = [item for item in items if item.last_used]
        unused = [item for item in items if not item.last_used]
        used.sort(key=lambda item: (item.last_used, item.name.casefold()), reverse=True)
        unused.sort(key=lambda item: item.name.casefold())
        return used + unused
    if sort_mode == SAVED_SORT_CHANGED:
        stamped = [item for item in items if item.modified]
        plain = [item for item in items if not item.modified]
        stamped.sort(key=lambda item: (item.modified, item.name.casefold()), reverse=True)
        plain.sort(key=lambda item: item.name.casefold())
        return stamped + plain
    if health is None:
        health = HealthIndex(pool, breach_counts=breach_counts)
    return sorted(
        items,
        key=lambda item: (
            not health.needs_attention(item),
            not item.favorite,
            item.name.casefold(),
        ),
    )


def touch_last_used(
    existing: list[SavedPassword],
    item: SavedPassword,
    *,
    when: str | None = None,
) -> list[SavedPassword]:
    """Stamp last_used without changing the password or modified time."""
    stamp = when or utc_now()
    updated = replace(item, last_used=stamp)
    return [updated if entry.name == item.name else entry for entry in existing]


def last_used_label(item: SavedPassword) -> str:
    """Short Saved-row / Dashboard line for when the entry was last copied."""
    day = stamp_date(item.last_used)
    if day:
        return _("Last used {day}").format(day=day)
    return _("Not used yet")


def entry_dates_label(item: SavedPassword) -> str:
    """Short Saved-row / Dashboard line for created and last-changed dates."""
    bits: list[str] = []
    created = stamp_date(item.created)
    changed = stamp_date(item.modified)
    if created:
        bits.append(_("Created {created}").format(created=created))
    if changed:
        bits.append(_("Changed {changed}").format(changed=changed))
    return " · ".join(bits)


def recently_used_entries(items: list[SavedPassword], limit: int = 5) -> list[SavedPassword]:
    """Top entries for the Dashboard: last used first, else last changed."""
    items = active_saved_entries(items)
    if limit <= 0:
        return []
    used = [item for item in items if item.last_used]
    if used:
        used.sort(key=lambda item: (item.last_used, item.name.casefold()), reverse=True)
        return used[:limit]
    stamped = [item for item in items if item.modified]
    plain = [item for item in items if not item.modified]
    stamped.sort(key=lambda item: (item.modified, item.name.casefold()), reverse=True)
    plain.sort(key=lambda item: item.name.casefold())
    return (stamped + plain)[:limit]


def set_entry_favorite(
    existing: list[SavedPassword],
    item: SavedPassword,
    favorite: bool,
) -> list[SavedPassword]:
    """Mark or clear Favorite without changing the password or timestamps."""
    updated = replace(item, favorite=bool(favorite))
    return [updated if entry.name == item.name else entry for entry in existing]


def toggle_entry_favorite(
    existing: list[SavedPassword],
    item: SavedPassword,
) -> list[SavedPassword]:
    """Flip Favorite on one entry without changing the password or timestamps."""
    return set_entry_favorite(existing, item, not item.favorite)


def set_entry_archived(
    existing: list[SavedPassword],
    item: SavedPassword,
    archived: bool,
) -> list[SavedPassword]:
    """Archive or unarchive without changing the password or timestamps."""
    updated = replace(item, archived=bool(archived))
    return [updated if entry.name == item.name else entry for entry in existing]


def toggle_entry_archived(
    existing: list[SavedPassword],
    item: SavedPassword,
) -> list[SavedPassword]:
    """Flip Archive on one entry without changing the password or timestamps."""
    return set_entry_archived(existing, item, not item.archived)


def duplicate_entry(
    existing: list[SavedPassword],
    item: SavedPassword,
    *,
    when: str | None = None,
) -> list[SavedPassword]:
    """Copy a saved entry under a new name. History and last-used stay on the original."""
    if not any(entry.name == item.name for entry in existing):
        raise ValueError(_("That saved password is gone."))
    taken = {name_key(entry.name): index for index, entry in enumerate(existing)}
    stamp = when or utc_now()
    label = _unique_entry_name(item.name, taken, " (copy)")
    fresh = SavedPassword(
        label,
        item.password,
        username=item.username,
        url=item.url,
        notes=item.notes,
        category=item.category,
        favorite=item.favorite,
        archived=False,
        created=stamp,
        modified=stamp,
        last_used="",
        history=(),
        extras=dict(item.extras),
    )
    return [fresh] + list(existing)


def rename_entry(
    existing: list[SavedPassword],
    item: SavedPassword,
    new_name: str,
    *,
    when: str | None = None,
) -> list[SavedPassword]:
    """Rename one saved entry. Refuses a name already used by another row."""
    taken = {entry.name for entry in existing}
    if item.name not in taken:
        raise ValueError(_("That saved password is gone."))
    label = clean_name(new_name)
    if label == item.name:
        return list(existing)
    if any(name_key(label) == name_key(name) for name in taken if name != item.name):
        raise ValueError(_("Another saved password already uses that name."))
    stamp = when or utc_now()
    renamed = replace(item, name=label, modified=stamp)
    return [renamed] + [entry for entry in existing if entry.name != item.name]


def set_entry_category(
    existing: list[SavedPassword],
    item: SavedPassword,
    category: str,
    *,
    when: str | None = None,
) -> list[SavedPassword]:
    """Set or clear category on one entry without opening Edit."""
    if all(entry.name != item.name for entry in existing):
        raise ValueError(_("That saved password is gone."))
    label = clean_category(category)
    if label == item.category:
        return list(existing)
    stamp = when or utc_now()
    updated = replace(item, category=label, modified=stamp)
    return [updated if entry.name == item.name else entry for entry in existing]


def set_entry_username(
    existing: list[SavedPassword],
    item: SavedPassword,
    username: str,
    *,
    when: str | None = None,
) -> list[SavedPassword]:
    """Set or clear username on one entry without opening Edit."""
    if all(entry.name != item.name for entry in existing):
        raise ValueError(_("That saved password is gone."))
    label = clean_username(username)
    if label == item.username:
        return list(existing)
    stamp = when or utc_now()
    updated = replace(item, username=label, modified=stamp)
    return [updated if entry.name == item.name else entry for entry in existing]


def set_entry_url(
    existing: list[SavedPassword],
    item: SavedPassword,
    url: str,
    *,
    when: str | None = None,
) -> list[SavedPassword]:
    """Set or clear website URL on one entry without opening Edit."""
    if all(entry.name != item.name for entry in existing):
        raise ValueError(_("That saved password is gone."))
    label = clean_url(url)
    if label == item.url:
        return list(existing)
    stamp = when or utc_now()
    updated = replace(item, url=label, modified=stamp)
    return [updated if entry.name == item.name else entry for entry in existing]


def set_entry_notes(
    existing: list[SavedPassword],
    item: SavedPassword,
    notes: str,
    *,
    when: str | None = None,
) -> list[SavedPassword]:
    """Set or clear notes on one entry without opening Edit."""
    if all(entry.name != item.name for entry in existing):
        raise ValueError(_("That saved password is gone."))
    label = clean_notes(notes)
    if label == item.notes:
        return list(existing)
    stamp = when or utc_now()
    updated = replace(item, notes=label, modified=stamp)
    return [updated if entry.name == item.name else entry for entry in existing]


def remove_entry(existing: list[SavedPassword], item: SavedPassword) -> list[SavedPassword]:
    """Drop one saved entry by name."""
    if all(entry.name != item.name for entry in existing):
        raise ValueError(_("That saved password is gone."))
    return [entry for entry in existing if entry.name != item.name]


def restore_removed_entry(
    existing: list[SavedPassword],
    item: SavedPassword,
) -> list[SavedPassword]:
    """Put a removed entry back. If the name is taken, keep a unique restored name."""
    taken = {name_key(entry.name): index for index, entry in enumerate(existing)}
    if name_key(item.name) in taken:
        label = _unique_entry_name(item.name, taken, " (restored)")
        item = replace(item, name=label)
    return [item] + list(existing)


def browseable_url(url: str) -> str | None:
    """Return an http(s) URL to open, or None when the value is empty or unsafe."""
    text = url.strip()
    if not text:
        return None
    lowered = text.casefold()
    if lowered.startswith("https://") or lowered.startswith("http://"):
        return text
    # Reject other schemes (javascript:, file:, data:). Allow host:port.
    if re.match(r"^[a-z][a-z0-9+.-]*:(?!\d)", lowered):
        return None
    return "https://" + text


def login_copy_text(item: SavedPassword) -> str:
    """Username and password joined with a tab for one clipboard paste, or empty."""
    user = item.username.strip()
    if not user:
        return ""
    return f"{user}\t{item.password}"


def optional_copy_fields(item: SavedPassword) -> list[tuple[str, str]]:
    """Copy URL and Copy notes labels with values when those fields are set."""
    fields: list[tuple[str, str]] = []
    url = item.url.strip()
    if url:
        fields.append((_("Copy URL"), url))
    notes = item.notes.strip()
    if notes:
        fields.append((_("Copy notes"), item.notes))
    return fields


def open_entry_url(url: str) -> bool:
    """Open a saved entry URL in the default browser."""
    target = browseable_url(url)
    if target is None:
        return False
    return bool(webbrowser.open(target))


def replace_entry_password(
    existing: list[SavedPassword],
    item: SavedPassword,
    new_password: str,
) -> list[SavedPassword]:
    """Keep the entry fields, swap the password, and remember the previous one."""
    return upsert_entry(existing, with_changed_password(item, new_password), previous_name=item.name)


def restore_entry_password(
    existing: list[SavedPassword],
    item: SavedPassword,
    index: int,
) -> list[SavedPassword]:
    """Put a previous password back and keep the current one in history."""
    if index < 0 or index >= len(item.history):
        raise ValueError(_("That previous password is gone."))
    revision = item.history[index]
    secret = _password_line(revision.password)
    if secret == item.password:
        raise ValueError(_("That is already the current password."))
    stamped = with_changed_password(item, secret)
    # Drop the restored revision from history so it is not listed twice.
    trimmed = tuple(
        entry
        for entry in stamped.history
        if entry.password != secret
    )
    stamped = replace(stamped, history=trimmed)
    return upsert_entry(existing, stamped, previous_name=item.name)


def category_choices(existing: list[SavedPassword] | None = None) -> list[str]:
    """Default categories plus any custom labels already in the vault."""
    labels = list(DEFAULT_CATEGORIES)
    if existing:
        for item in existing:
            if item.category and item.category not in labels:
                labels.append(item.category)
    return labels
