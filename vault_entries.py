"""Changes to saved entries, and how the Vault page lists and labels them.

Pure functions over a list of SavedPassword; nothing here reads or writes the vault file.
password_app re-exports these names for older callers.
"""

from __future__ import annotations

import re
import webbrowser
from dataclasses import replace

from i18n import _, ngettext
from passkeys import DELETED_KEY, PASSKEYS_KEY, is_passkey_only
from recovery_words import KIND_KEY
from totp import TOTP_KEY
from vault_model import (
    SavedPassword,
    _password_line,
    active_saved_entries,
    clean_name,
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
) -> list[SavedPassword]:
    """Order Saved rows by name, last used, or last changed.

    Name order is plain A to Z. The Needs attention filter finds logins to review.
    """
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
    return sorted(items, key=lambda item: (item.name.casefold(), item.name))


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


def _month_names() -> tuple[str, ...]:
    return (
        _("Jan"), _("Feb"), _("Mar"), _("Apr"), _("May"), _("Jun"),
        _("Jul"), _("Aug"), _("Sep"), _("Oct"), _("Nov"), _("Dec"),
    )


def display_date(stamp: str) -> str:
    """A stored timestamp as a short readable date, such as Nov 1, 2026, or empty when missing."""
    day = stamp_date(stamp)
    try:
        year, month, date_of_month = (int(part) for part in day.split("-"))
        month_name = _month_names()[month - 1]
    except (ValueError, IndexError):
        return day
    return _("{month} {day}, {year}").format(month=month_name, day=date_of_month, year=year)


def vault_summary_text(
    count: int,
    *,
    archived_only: bool = False,
    archived: int = 0,
    weak: int = 0,
    reuse: int = 0,
    stale: int = 0,
    breached: int = 0,
) -> str:
    """One line under the Vault heading: how many logins, then what needs a look."""
    if archived_only:
        return ngettext("{count} archived login.", "{count} archived logins.", count).format(count=count)
    text = ngettext("{count} login", "{count} logins", count).format(count=count)
    if archived:
        text = _("{logins}, plus {archived} archived").format(logins=text, archived=archived)
    issues = []
    if breached:
        issues.append(ngettext("{count} found in a breach", "{count} found in breaches", breached).format(count=breached))
    if weak:
        issues.append(ngettext("{count} potentially weak", "{count} potentially weak", weak).format(count=weak))
    if reuse:
        issues.append(ngettext("{count} reuse group", "{count} reuse groups", reuse).format(count=reuse))
    if stale:
        issues.append(ngettext("{count} older", "{count} older", stale).format(count=stale))
    if not issues:
        return _("{logins}. Password health: nothing to review.").format(logins=text)
    return _("{logins}. Password health: {issues}.").format(logins=text, issues=", ".join(issues))


def last_used_label(item: SavedPassword) -> str:
    """Short Saved-row / Dashboard line for when the entry was last copied."""
    day = display_date(item.last_used)
    if day:
        return _("Last used {day}").format(day=day)
    return _("Not used yet")


def entry_dates_label(item: SavedPassword) -> str:
    """Short Saved-row / Dashboard line for created and last-changed dates."""
    bits: list[str] = []
    created = display_date(item.created)
    changed = display_date(item.modified)
    if created:
        bits.append(_("Created {created}").format(created=created))
    if changed:
        bits.append(_("Changed {changed}").format(changed=changed))
    return "\n".join(bits)


def passkey_title(passkey: dict) -> str:
    """The account and website of one saved passkey, for its row in a login's details."""
    account = passkey.get("user_name") or passkey.get("user_display_name") or _("no account name")
    return _("{account} on {site}").format(account=account, site=passkey["rp_id"])


def passkey_dates(passkey: dict) -> str:
    """When one saved passkey was created and last used."""
    bits: list[str] = []
    created = display_date(passkey.get("created", ""))
    used = display_date(passkey.get("last_used", ""))
    if created:
        bits.append(_("Created {created}").format(created=created))
    bits.append(_("Last used {used}").format(used=used) if used else _("Not used yet"))
    return "\n".join(bits)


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
    """Copy a saved entry under a new name. History, last-used and passkeys stay on the original.

    A passkey belongs to one account, so the copy has none; a login with only
    passkeys has nothing left to copy.
    """
    if not any(entry.name == item.name for entry in existing):
        raise ValueError(_("That login is gone."))
    if is_passkey_only(item):
        raise ValueError(_("This login has only a passkey, so there is no password to copy."))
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
        extras={key: value for key, value in item.extras.items() if key not in (PASSKEYS_KEY, DELETED_KEY)},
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
        raise ValueError(_("That login is gone."))
    label = clean_name(new_name)
    if label == item.name:
        return list(existing)
    if any(name_key(label) == name_key(name) for name in taken if name != item.name):
        raise ValueError(_("Another login already uses that name."))
    stamp = when or utc_now()
    renamed = replace(item, name=label, modified=stamp)
    return [renamed] + [entry for entry in existing if entry.name != item.name]


def remove_entry(existing: list[SavedPassword], item: SavedPassword) -> list[SavedPassword]:
    """Drop one saved entry by name."""
    if all(entry.name != item.name for entry in existing):
        raise ValueError(_("That login is gone."))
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


# What an Edit window shows. Passkeys, history and the rest stay as they are saved.
_EDITED_FIELDS = ("name", "username", "url", "notes", "category", "favorite", "archived")
_EDITED_EXTRAS = (TOTP_KEY, KIND_KEY)


def edit_entry(
    existing: list[SavedPassword],
    opened: SavedPassword,
    edited: SavedPassword,
) -> list[SavedPassword]:
    """Save what the user changed in an Edit window that showed [opened].

    A website can save a passkey or a password for the login while the window is open,
    so only the changed fields are written, to the login as it is now.
    """
    current = next((entry for entry in existing if entry.name == opened.name), None)
    if current is None:
        raise ValueError(_("That login is gone."))
    extras = dict(current.extras)
    for key in _EDITED_EXTRAS:
        if edited.extras.get(key) != opened.extras.get(key):
            extras.pop(key, None)
            if key in edited.extras:
                extras[key] = edited.extras[key]
    fields = {
        name: getattr(edited, name) for name in _EDITED_FIELDS if getattr(edited, name) != getattr(opened, name)
    }
    changed = replace(current, extras=extras, **fields)
    if edited.password != opened.password:
        changed = with_changed_password(changed, edited.password)
    return upsert_entry(existing, changed, previous_name=current.name)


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
