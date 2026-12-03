#!/usr/bin/env python3
"""Local window for the password generator.

The password stays in this process until you close the window.
Copy places it on the clipboard. Save keeps it for the next time you open the app.
Send vault opens a port only while another device on the same network is pulling
the encrypted file. The passphrase is not sent.
"""

from __future__ import annotations

import base64
import csv
import errno
import hashlib
import io
import json
import math
import os
import re
import secrets
import shutil
import string
import subprocess
import sys
import threading
import tempfile
import time
import unicodedata
import webbrowser
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

import crash_log
import folder_sync
import random_password_generator as generator
import vault_sync
from browser_bridge import BridgeServer, BrowserSession
from totp import MAX_TOTP_LENGTH, TOTP_KEY, clean_totp, entry_totp, grouped_code, totp_code
from i18n import _, ngettext

# Moved names stay importable from password_app for existing callers.
from breach_check import (
    HIBP_RANGE_URL,
    HIBP_TIMEOUT_SECONDS,
    breach_warning_for,
    BreachResults,
    check_breaches,
    check_passwords_pwned,
    fetch_hibp_range,
    match_hibp_range,
    password_sha1_hex,
)
from update_check import UpdateResult, automatic_check_due, check_for_update
from vault_health import (
    STALE_PASSWORD_DAYS,
    HealthIndex,
    entry_changed_day,
    entry_is_stale,
    entry_is_weak,
    entry_needs_attention,
    entry_strength_bits,
    password_health_summary,
    reuse_warning_for,
    reused_password_groups,
    stale_password_names,
    stale_warning_for,
    strength_warning_for,
    tier_label,
    weak_password_names,
)
from vault_model import (
    MAX_NAME_LENGTH,
    PasswordRevision,
    SavedPassword,
    active_saved_entries,
    distinct_names,
    name_key,
    stamp_date,
    utc_now,
)

METER_CAP_BITS = 256
MIN_PASSPHRASE_LENGTH = generator.PASSPHRASE_MIN_LENGTH
PASSPHRASE_TIP = _("Tip: four random words, such as a passphrase from Create, pass. Five or more are stronger.")
PASSPHRASE_LOSS_WARNING = (
    _("If you lose both this passphrase and the recovery key, your saved passwords cannot be recovered.")
)
RECOVERY_WORD_COUNT = 8
# scrypt memory is 128 * N * r bytes. 2**15 is 32 MB, slow enough to resist guessing.
SCRYPT_N = 2**15
# Readers accept up to 2^18 (256 MiB) so a later release can raise SCRYPT_N without
# older installs calling the file damaged. Nothing writes more than SCRYPT_N yet.
MAX_READ_SCRYPT_N = 2**18
# Plaintext layout version this release can read in the {"version": ...} wrapper.
# It still writes the bare list of entries.
PLAINTEXT_VERSION = 2
SCRYPT_R = 8
SCRYPT_P = 1
VAULT_MAGIC = b"LPV1"
VAULT_MAGIC_V2 = b"LPV2"
WRAP_LEN = 60
MAX_VAULT_BACKUPS = 10
VAULT_BACKUP_INTERVAL_SECONDS = 24 * 60 * 60
VAULT_BACKUP_PREFIX = "saved-"
VAULT_BACKUP_SUFFIX = ".vault"
VAULT_BACKUP_STAMP_FORMAT = "%Y%m%dT%H%M%S%fZ"
VAULT_BACKUP_DAILY_TAG = "auto"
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
SAVED_SORT_NAME = "name"
SAVED_SORT_RECENT = "recent"
SAVED_SORT_CHANGED = "changed"
SAVED_SORT_MODES = (SAVED_SORT_NAME, SAVED_SORT_RECENT, SAVED_SORT_CHANGED)
SAVED_PAGE_SIZE = 100
SEARCH_DEBOUNCE_MS = 150
FOLDER_SYNC_SECONDS = 45
# "Last used" stamps from copying are saved at most this long after the copy.
LAST_USED_FLUSH_SECONDS = 300
DEFAULT_CLIPBOARD_CLEAR_SECONDS = 30
DEFAULT_AUTO_LOCK_SECONDS = 300
CLIPBOARD_CLEAR_OPTIONS = (
    (0, _("Off")),
    (15, _("15 seconds")),
    (30, _("30 seconds")),
    (60, _("1 minute")),
)
AUTO_LOCK_OPTIONS = (
    (0, _("Off")),
    (60, _("1 minute")),
    (300, _("5 minutes")),
    (900, _("15 minutes")),
)
APP_VERSION = "1.32.0"
HIBP_USER_AGENT = f"LocalPassword/{APP_VERSION}"
SUPPORT_URL = "https://github.com/Rj268/local-password/blob/main/docs/SUSTAINABILITY.md"
THEME_LIGHT = "light"
THEME_DARK = "dark"
THEME_SYSTEM = "system"
THEME_OPTIONS = (THEME_LIGHT, THEME_DARK, THEME_SYSTEM)
DEFAULT_CATEGORIES = (
    _("Personal"),
    _("Work"),
    _("Banking"),
    _("Social Media"),
    _("Shopping"),
    _("Entertainment"),
    _("Other"),
)

STYLES = """
window.app {
  background-color: #F3F8F3;
  color: #202522;
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
}
.header-bar {
  background-color: transparent;
}
.brand {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 16.5pt;
  font-weight: 700;
  color: #202522;
}
.section-title {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 21pt;
  font-weight: 700;
  color: #202522;
}
.card {
  background-color: #FFFFFF;
  background-image: none;
  border: 1px solid #E2E4DF;
  border-radius: 20px;
}
.entry-card {
  background-color: #F8F8F5;
  border: 1px solid #E2E4DF;
  border-radius: 10px;
}
.eyebrow {
  color: #08775B;
  font-size: 8.25pt;
  font-weight: 700;
  letter-spacing: 1.2px;
}
.title {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 21pt;
  font-weight: 700;
}
.lede, .hint, .footer, .caption {
  color: #5F6661;
}
.vault-status {
  font-size: 9.75pt;
  font-weight: 600;
  color: #5F6661;
}
.vault-status.unlocked {
  color: #08775B;
}
.vault-status.locked {
  color: #A15C12;
}
.stat-value {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 24pt;
  font-weight: 700;
  color: #202522;
}
.stat-label {
  color: #5F6661;
  font-size: 9.75pt;
}
.saved-name {
  font-weight: 700;
  color: #202522;
}
.recovery-key, .pairing-code {
  font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
  font-size: 12pt;
  font-weight: 700;
  color: #202522;
}
.pairing-code {
  font-size: 21pt;
}
.strength.strong, .strength.very-strong { color: #08775B; font-weight: 700; }
.strength.fair { color: #8A6A12; font-weight: 700; }
.strength.weak, .strength.very-weak { color: #A15C12; font-weight: 700; }
.bits { font-size: 10.5pt; color: #5F6661; }
.slab {
  background-color: #1A1F1D;
  border-radius: 10px;
}
.slab text {
  color: #F5F4EF;
  background-color: #1A1F1D;
  font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
  font-size: 12pt;
}
button.mode, button.chip, button.primary, button.secondary, button.nav {
  background-image: none;
  box-shadow: none;
  text-shadow: none;
  border-radius: 10px;
  border: 1px solid #E2E4DF;
  padding: 8px 14px;
  font-weight: 600;
}
button.nav {
  padding: 10px 12px;
}
button.mode.off, button.chip.off, button.secondary, button.nav.off {
  background-color: #F8F8F5;
  color: #5F6661;
  border-color: #E2E4DF;
}
button.mode.off label, button.chip.off label, button.secondary label, button.nav.off label {
  color: #5F6661;
}
button.mode.on, button.chip.on, button.primary, button.nav.on {
  background-color: #08775B;
  color: #ffffff;
  border-color: #08775B;
}
button.mode.on:hover, button.chip.on:hover, button.primary:hover, button.nav.on:hover {
  background-color: #065B46;
  border-color: #065B46;
}
button.mode.on label, button.chip.on label, button.primary label, button.nav.on label {
  color: #ffffff;
}
button.note-danger {
  color: #9C3B3B;
}
.danger { color: #9C3B3B; }
.settings-block {
  border-top: 1px solid #E2E4DF;
  padding-top: 12px;
  margin-top: 4px;
}
progressbar trough {
  min-height: 8px;
  background-color: #E2E4DF;
  border-radius: 999px;
  border: none;
}
progressbar progress {
  background-image: none;
  background-color: #08775B;
  border-radius: 999px;
  border: none;
}
progressbar.weak progress {
  background-color: #A15C12;
}
entry, spinbutton {
  border-radius: 8px;
  border-color: #E2E4DF;
  min-height: 34px;
}
window.app.dark {
  background-color: #141816;
  color: #E8EBE8;
}
window.app.dark .card {
  background-color: #1E2321;
  border-color: #2F3633;
}
window.app.dark .entry-card {
  background-color: #191E1C;
  border-color: #2F3633;
}
window.app.dark .brand,
window.app.dark .section-title,
window.app.dark .title,
window.app.dark .saved-name,
window.app.dark .recovery-key,
window.app.dark .pairing-code,
window.app.dark .stat-value,
window.app.dark .bits {
  color: #E8EBE8;
}
window.app.dark .lede,
window.app.dark .hint,
window.app.dark .footer,
window.app.dark .caption,
window.app.dark .stat-label,
window.app.dark .vault-status {
  color: #9AA39D;
}
window.app.dark .eyebrow,
window.app.dark .strength.strong,
window.app.dark .strength.very-strong,
window.app.dark .vault-status.unlocked {
  color: #5FBF9A;
}
window.app.dark .strength.fair {
  color: #D0B15A;
}
window.app.dark .strength.weak,
window.app.dark .strength.very-weak,
window.app.dark .danger,
window.app.dark button.note-danger,
window.app.dark .vault-status.locked {
  color: #E0A070;
}
window.app.dark button.mode.off,
window.app.dark button.chip.off,
window.app.dark button.secondary,
window.app.dark button.nav.off {
  background-color: #252B28;
  color: #9AA39D;
  border-color: #2F3633;
}
window.app.dark button.mode.off label,
window.app.dark button.chip.off label,
window.app.dark button.secondary label,
window.app.dark button.nav.off label {
  color: #9AA39D;
}
window.app.dark button.mode.on,
window.app.dark button.chip.on,
window.app.dark button.primary,
window.app.dark button.nav.on {
  background-color: #08775B;
  border-color: #08775B;
}
window.app.dark .settings-block {
  border-top-color: #2F3633;
}
window.app.dark entry {
  background-color: #141816;
  color: #E8EBE8;
  border-color: #2F3633;
}
window.app.dark entry selection {
  background-color: #08775B;
  color: #ffffff;
}
window.app.dark progressbar trough {
  background-color: #2F3633;
}
window.app.dark textview {
  background-color: #141816;
  color: #E8EBE8;
}
window.app.dark textview text {
  background-color: #141816;
  color: #E8EBE8;
}
window.app.dark .slab,
window.app.dark .slab text {
  background-color: #0C0F0E;
  color: #E8EBE8;
}
window.app.dark spinbutton,
window.app.dark spinbutton entry {
  background-color: #141816;
  color: #E8EBE8;
}
window.app.dark spinbutton button {
  background-image: none;
  background-color: #252B28;
  color: #E8EBE8;
  border-color: #2F3633;
}
window.app.dark spinbutton button label {
  color: #E8EBE8;
}
window.app.dark scrollbar trough {
  background-color: #1A1F1D;
}
window.app.dark scrollbar slider {
  background-color: #3A433F;
}
window.app.dark checkbutton label {
  color: #E8EBE8;
}
window.app.dark progressbar.weak progress {
  background-color: #C9843A;
}

.card-title { font-size: 15.75pt; font-weight: 600; color: #123D30; }
.health-summary { background-color: #E3F3EA; color: #245542; border-radius: 14px; padding: 14px; }
.settings-block { background-color: #F3F8F3; border: 1px solid #DDE7DF; border-radius: 16px; padding: 16px; }
.slab, .slab text { background-color: #D6F2E5; color: #124535; }
button.primary { border-radius: 22px; padding: 12px 18px; }
switch { border-radius: 20px; min-width: 46px; min-height: 26px; }
switch:checked { background-color: #08775B; background-image: none; }
scale highlight { background-color: #08775B; }
expander { color: #08775B; }
window.app.dark { background-color: #101C17; }
window.app.dark .card { background-color: #17271F; border-color: #40594C; }
window.app.dark .card-title { color: #DCEFE3; }
window.app.dark .entry-card, window.app.dark .settings-block { background-color: #1C3026; border-color: #40594C; }
window.app.dark .health-summary { background-color: #244234; color: #CDEBDD; }
window.app.dark .slab, window.app.dark .slab text { background-color: #23513F; color: #BCF7DB; }
window.app.dark button.primary { background-color: #8CE2BD; border-color: #8CE2BD; }
window.app.dark button.primary label { color: #003828; }
window.app.dark button.primary:hover { background-color: #ADF0D3; }
window.app.dark expander { color: #8CE2BD; }
window.app.dark switch:checked { background-color: #8CE2BD; }
window.app.dark scale highlight { background-color: #8CE2BD; }
window.app.dark combobox button {
  background-image: none;
  background-color: #253C30;
  border-color: #40594C;
  color: #DCEFE3;
}
window.app.dark combobox button label { color: #DCEFE3; }
button:focus, entry:focus, spinbutton:focus, switch:focus, scale:focus, checkbutton:focus,
textview:focus, expander title:focus, combobox button:focus {
  outline-color: #08775B;
  outline-style: solid;
  outline-width: 2px;
  outline-offset: 1px;
}
window.app.dark button:focus, window.app.dark entry:focus, window.app.dark spinbutton:focus,
window.app.dark switch:focus, window.app.dark scale:focus, window.app.dark checkbutton:focus,
window.app.dark textview:focus, window.app.dark expander title:focus, window.app.dark combobox button:focus {
  outline-color: #8CE2BD;
}
"""


@dataclass(frozen=True)
class Generated:
    text: str
    label: str
    bits_label: str
    fraction: float
    note: str


def chip_label(name: str, active: bool) -> str:
    state = _("On") if active else _("Off")
    return f"{name}    {state}"


def set_accessible_name(widget, name: str, description: str | None = None) -> None:
    """Name a control for screen readers when its visible text is a symbol, or missing."""
    accessible = widget.get_accessible()
    if accessible is None:
        return
    accessible.set_name(name)
    if description is not None:
        accessible.set_description(description)


def label_control(label, control) -> None:
    """Tie a visible caption to its control, so screen readers announce the caption."""
    label.set_mnemonic_widget(control)
    set_accessible_name(control, label.get_text())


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


def clean_username(value: str) -> str:
    text = value.strip()
    if len(text) > MAX_USERNAME_LENGTH:
        raise ValueError(_("The username must be {MAX_USERNAME_LENGTH} characters or fewer.").format(MAX_USERNAME_LENGTH=MAX_USERNAME_LENGTH))
    return text


def clean_url(value: str) -> str:
    text = value.strip()
    if len(text) > MAX_URL_LENGTH:
        raise ValueError(_("The URL must be {MAX_URL_LENGTH} characters or fewer.").format(MAX_URL_LENGTH=MAX_URL_LENGTH))
    return text


def clean_notes(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_NOTES_LENGTH:
        raise ValueError(_("Notes must be {MAX_NOTES_LENGTH} characters or fewer.").format(MAX_NOTES_LENGTH=MAX_NOTES_LENGTH))
    return text


def clean_category(value: str) -> str:
    text = " ".join(value.strip().split())
    if len(text) > MAX_CATEGORY_LENGTH:
        raise ValueError(_("The category must be {MAX_CATEGORY_LENGTH} characters or fewer.").format(MAX_CATEGORY_LENGTH=MAX_CATEGORY_LENGTH))
    return text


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
    """Swap the password and keep the old one in history."""
    secret = _password_line(new_password)
    if secret == item.password:
        return item
    return replace(
        item,
        password=secret,
        modified=utc_now(),
        history=_history_after_change(item.password, item.history),
    )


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


def data_directory() -> Path:
    """Per-user folder for saved passwords. Windows uses Local AppData."""
    data_home = os.environ.get("XDG_DATA_HOME")
    if data_home:
        return Path(data_home)
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local)
        return Path.home() / "AppData" / "Local"
    if sys.platform == "darwin":
        legacy = Path.home() / ".local" / "share"
        if (legacy / "local-password" / "saved.vault").is_file() or (legacy / "local-password" / "saved.txt").is_file():
            return legacy
        return Path.home() / "Library" / "Application Support"
    return Path.home() / ".local" / "share"


def saved_passwords_path() -> Path:
    """Per-user file for passwords the person chose to keep."""
    return data_directory() / "local-password" / "saved.txt"


def appearance_path() -> Path:
    """This computer's light, dark, or system theme choice. It holds no passwords."""
    return data_directory() / "local-password" / "appearance"


def onboarding_path() -> Path:
    """Marks that the short first-run tour was finished or skipped."""
    return data_directory() / "local-password" / "onboarding"


def load_onboarding_done(path: Path | None = None) -> bool:
    path = onboarding_path() if path is None else path
    if path.is_symlink() or not path.is_file():
        return False
    return path.read_text(encoding="utf-8").strip().casefold() == "done"


def store_onboarding_done(path: Path | None = None) -> None:
    path = onboarding_path() if path is None else path
    write_private_setting(path, b"done\n", _("The onboarding file is a link."))


def write_private_setting(path: Path, payload: bytes, link_problem: str) -> None:
    """Replace a small settings file in one step, private (0600) from creation.

    A crash or full disk leaves the old file or the new one, never a half-written
    one, and the folder entry is flushed so the change survives a power cut.
    """
    if path.is_symlink():
        raise ValueError(link_problem)
    directory = path.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        # Recheck before replacement, including dangling symbolic links.
        if path.is_symlink():
            raise ValueError(link_problem)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    folder_sync.fsync_directory(directory)


def system_prefers_dark() -> bool:
    """Best-effort read of the desktop or Windows app theme."""
    if sys.platform == "darwin":
        try:
            theme = subprocess.run(
                ["/usr/bin/defaults", "read", "-g", "AppleInterfaceStyle"],
                check=False, capture_output=True, text=True, timeout=1,
            )
            return theme.returncode == 0 and theme.stdout.strip().casefold() == "dark"
        except (OSError, subprocess.SubprocessError):
            return False
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
        except Exception:
            return False
    try:
        scheme = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
        if scheme.returncode == 0 and "dark" in scheme.stdout.casefold():
            return True
        theme = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
        if theme.returncode == 0 and "dark" in theme.stdout.casefold():
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def load_appearance_mode(path: Path | None = None) -> str:
    path = appearance_path() if path is None else path
    if path.is_symlink() or not path.is_file():
        return THEME_LIGHT
    text = path.read_text(encoding="utf-8").strip().casefold()
    if text in THEME_OPTIONS:
        return text
    return THEME_LIGHT


def resolve_dark_mode(mode: str | None = None) -> bool:
    chosen = load_appearance_mode() if mode is None else mode
    if chosen == THEME_DARK:
        return True
    if chosen == THEME_SYSTEM:
        return system_prefers_dark()
    return False


def store_appearance_mode(mode: str, path: Path | None = None) -> None:
    """Remember light, dark, or system on this computer. The file holds no passwords."""
    chosen = mode.casefold().strip()
    if chosen not in THEME_OPTIONS:
        raise ValueError(_("Choose light, dark, or system."))
    path = appearance_path() if path is None else path
    write_private_setting(path, f"{chosen}\n".encode(), _("The appearance file is a link."))


@dataclass(frozen=True)
class Preferences:
    """Security choices that stay on this computer. They hold no passwords."""

    clipboard_clear_seconds: int = DEFAULT_CLIPBOARD_CLEAR_SECONDS
    auto_lock_seconds: int = DEFAULT_AUTO_LOCK_SECONDS
    confirm_before_reveal: bool = False
    lock_on_open: bool = False
    check_updates_weekly: bool = False
    last_update_check: str = ""
    crash_diagnostics: bool = False


def preferences_path() -> Path:
    return data_directory() / "local-password" / "preferences"


def diagnostics_path() -> Path:
    """Opt-in crash records (crash_log.py). Holds code locations only."""
    return data_directory() / "local-password" / "diagnostics.jsonl"


def _normalize_choice(value: int, options: tuple[tuple[int, str], ...], default: int) -> int:
    allowed = {item[0] for item in options}
    return value if value in allowed else default


def _preference_flag(text: str) -> bool:
    return text.casefold() in ("1", "true", "yes", "on")


def load_preferences(path: Path | None = None) -> Preferences:
    path = preferences_path() if path is None else path
    if path.is_symlink() or not path.is_file():
        return Preferences()
    clipboard = DEFAULT_CLIPBOARD_CLEAR_SECONDS
    auto_lock = DEFAULT_AUTO_LOCK_SECONDS
    confirm_reveal = False
    lock_on_open = False
    weekly = False
    last_check = ""
    diagnostics = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, text = line.split("=", 1)
        key = key.strip()
        text = text.strip()
        if key == "confirm_before_reveal":
            confirm_reveal = _preference_flag(text)
            continue
        if key == "lock_on_open":
            lock_on_open = _preference_flag(text)
            continue
        if key == "check_updates_weekly":
            weekly = _preference_flag(text)
            continue
        if key == "crash_diagnostics":
            diagnostics = _preference_flag(text)
            continue
        if key == "last_update_check":
            try:
                last_check = date.fromisoformat(text).isoformat()
            except ValueError:
                pass
            continue
        try:
            number = int(text)
        except ValueError:
            continue
        if key == "clipboard_clear_seconds":
            clipboard = number
        elif key == "auto_lock_seconds":
            auto_lock = number
    return Preferences(
        clipboard_clear_seconds=_normalize_choice(
            clipboard, CLIPBOARD_CLEAR_OPTIONS, DEFAULT_CLIPBOARD_CLEAR_SECONDS
        ),
        auto_lock_seconds=_normalize_choice(
            auto_lock, AUTO_LOCK_OPTIONS, DEFAULT_AUTO_LOCK_SECONDS
        ),
        confirm_before_reveal=confirm_reveal,
        lock_on_open=lock_on_open,
        check_updates_weekly=weekly,
        last_update_check=last_check,
        crash_diagnostics=diagnostics,
    )


def store_preferences(prefs: Preferences, path: Path | None = None) -> None:
    """Remember clipboard, auto-lock, update, and diagnostics choices. Holds no passwords."""
    path = preferences_path() if path is None else path
    payload = (
        f"clipboard_clear_seconds={prefs.clipboard_clear_seconds}\n"
        f"auto_lock_seconds={prefs.auto_lock_seconds}\n"
        f"confirm_before_reveal={'1' if prefs.confirm_before_reveal else '0'}\n"
        f"lock_on_open={'1' if prefs.lock_on_open else '0'}\n"
        f"check_updates_weekly={'1' if prefs.check_updates_weekly else '0'}\n"
        f"last_update_check={prefs.last_update_check}\n"
        f"crash_diagnostics={'1' if prefs.crash_diagnostics else '0'}\n"
    ).encode()
    write_private_setting(path, payload, _("The preferences file is a link."))


def category_choices(existing: list[SavedPassword] | None = None) -> list[str]:
    """Default categories plus any custom labels already in the vault."""
    labels = list(DEFAULT_CATEGORIES)
    if existing:
        for item in existing:
            if item.category and item.category not in labels:
                labels.append(item.category)
    return labels


def is_vault_blob(blob: bytes) -> bool:
    return len(blob) >= 48 and blob.startswith((VAULT_MAGIC, VAULT_MAGIC_V2))


def read_vault_blob(path: Path | None = None) -> bytes:
    path = vault_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The saved password file is a symbolic link."))
    if not path.is_file():
        raise ValueError(_("There is no vault on this computer yet."))
    blob = path.read_bytes()
    if not is_vault_blob(blob):
        raise ValueError(_("The saved password file is damaged."))
    return blob


_PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _svg_section(name: str) -> bool:
    folded = name.lower()
    return "scalable" in folded or "symbolic" in folded


def scrub_icon_themes(root: Path) -> tuple[int, int]:
    """Remove SVG theme icons under root so GTK does not abort on Windows.

    The Windows SVG loader fails to open, and GTK then aborts on Adwaita's
    image-missing.svg. PNG icons stay. A one-pixel PNG fills that fallback.
    """
    if not root.is_dir():
        raise FileNotFoundError(_("Icon root is not a directory: {root}").format(root=root))
    icon_dirs: list[Path] = []
    for dirpath, _dirnames, _filenames in os.walk(root, followlinks=True):
        current = Path(dirpath)
        if current.name.lower() == "icons":
            icon_dirs.append(current)
    if not icon_dirs:
        raise FileNotFoundError(_("No icons directory under {root}").format(root=root))

    themes = 0
    removed = 0
    for icons in icon_dirs:
        for theme in icons.rglob("index.theme"):
            if not theme.is_file():
                continue
            themes += 1
            lines = theme.read_text(encoding="utf-8", errors="replace").splitlines()
            kept: list[str] = []
            skip = False
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("[") and stripped.endswith("]"):
                    skip = _svg_section(stripped[1:-1])
                if skip:
                    continue
                if stripped.lower().startswith("directories="):
                    parts = [
                        part.strip()
                        for part in stripped.split("=", 1)[1].split(",")
                        if part.strip() and not _svg_section(part)
                    ]
                    line = "Directories=" + ",".join(parts)
                kept.append(line)
            theme.write_text("\n".join(kept) + "\n", encoding="utf-8")
        for cache in list(icons.rglob("icon-theme.cache")):
            if cache.is_file() and not cache.is_symlink():
                cache.unlink()
        for status in icons.rglob("status"):
            if status.is_dir():
                (status / "image-missing.png").write_bytes(_PNG_1PX)
        for svg in list(icons.rglob("*.svg")):
            if svg.is_file() or svg.is_symlink():
                svg.unlink()
                removed += 1
    remaining = [svg for icons in icon_dirs for svg in icons.rglob("*.svg")]
    if themes == 0:
        raise FileNotFoundError(_("No index.theme under {root}").format(root=root))
    if remaining:
        raise RuntimeError(_("SVG icons remain: {value}").format(value=remaining[0]))
    return themes, removed


def repair_bundled_icons() -> None:
    """Drop bundled SVG theme icons before GTK starts. Source checkouts are left alone."""
    # A macOS bundle is signed and may run from a read-only disk image.
    # Windows' SVG-loader workaround must never modify that bundle.
    if sys.platform == "darwin":
        return
    if not getattr(sys, "frozen", False):
        return
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    roots.append(Path(sys.executable).resolve().parent)
    seen: set[Path] = set()
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        try:
            scrub_icon_themes(root)
        except (FileNotFoundError, RuntimeError, OSError):
            continue


def clean_name(name: str) -> str:
    """Collapse a purpose label to one short line."""
    if "\n" in name or "\r" in name:
        raise ValueError(_("The name must be a single line."))
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValueError(_("Name this password so you can recognize it later."))
    if len(cleaned) > MAX_NAME_LENGTH:
        raise ValueError(_("The name must be {MAX_NAME_LENGTH} characters or fewer.").format(MAX_NAME_LENGTH=MAX_NAME_LENGTH))
    return cleaned


def _password_line(password: str) -> str:
    if not password or "\n" in password or "\r" in password:
        raise ValueError(_("A saved password must be a single line."))
    return password


def _legacy_name(used: set[str]) -> str:
    name = _("Untitled")
    number = 2
    while name_key(name) in used:
        name = _("Untitled {number}").format(number=number)
        number += 1
    return name


def _record_from_line(line: str, used: set[str]) -> SavedPassword:
    try:
        parsed = json.loads(line)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict) and isinstance(parsed.get("name"), str) and isinstance(parsed.get("password"), str):
        item = SavedPassword(clean_name(parsed["name"]), _password_line(parsed["password"]))
    else:
        item = SavedPassword(_legacy_name(used), _password_line(line))
    return item


def load_saved_passwords(path: Path | None = None) -> list[SavedPassword]:
    """Read named passwords. A missing file means none are saved.

    Older files stored one password per line. Those load with the name Untitled.
    """
    path = saved_passwords_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The saved password file is a symbolic link."))
    if not path.exists():
        return []
    if not path.is_file():
        raise ValueError(_("The saved password file is not a regular file."))
    used: set[str] = set()
    saved: list[SavedPassword] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        item = _record_from_line(line, used)
        if name_key(item.name) in used:
            continue
        used.add(name_key(item.name))
        saved.append(item)
    return saved


def remember_named(
    existing: list[SavedPassword],
    name: str,
    passwords: list[str],
    *, replace_existing: bool = False,
) -> list[SavedPassword]:
    """Create entries without replacing any saved password."""
    label = clean_name(name)
    if not passwords:
        raise ValueError(_("There is no password to save."))
    names = [label] if len(passwords) == 1 else [f"{label} {i}" for i in range(1, len(passwords) + 1)]
    for entry_name in names:
        clean_name(entry_name)
    taken = {name_key(entry.name) for entry in existing}
    if not replace_existing and any(name_key(entry_name) in taken for entry_name in names):
        raise ValueError(_("A saved password already uses that name. Choose a different name, or use Edit in Vault to update it. Nothing was replaced."))
    now = utc_now()
    fresh = [SavedPassword(n, _password_line(p), created=now, modified=now) for n, p in zip(names, passwords)]
    if replace_existing:
        by_name = {name_key(entry.name): entry for entry in existing}
        fresh = [with_changed_password(by_name[name_key(item.name)], item.password)
                 if name_key(item.name) in by_name else item for item in fresh]
        changed = {name_key(item.name) for item in fresh}
        return fresh + [item for item in existing if name_key(item.name) not in changed]
    return fresh + list(existing)


def upsert_entry(existing: list[SavedPassword], item: SavedPassword, *, previous_name: str | None = None) -> list[SavedPassword]:
    """Insert or replace one vault entry. Renames drop the old name."""
    label = clean_name(item.name)
    if any(name_key(entry.name) == name_key(label) and entry.name != previous_name for entry in existing):
        raise ValueError(_("A saved password already uses that name. Choose a different name. Nothing was replaced."))
    if previous_name is not None and not any(entry.name == previous_name for entry in existing):
        raise ValueError(_("That saved password is gone."))
    now = utc_now()
    drop = {label}
    if previous_name:
        drop.add(clean_name(previous_name))
    prior = next((entry for entry in existing if entry.name in drop), None)
    stamped = replace(
        item,
        name=label,
        password=_password_line(item.password),
        username=clean_username(item.username),
        url=clean_url(item.url),
        notes=clean_notes(item.notes),
        category=clean_category(item.category),
        created=prior.created if prior and prior.created else (item.created or now),
        modified=now,
        last_used=item.last_used or (prior.last_used if prior else ""),
        history=tuple(item.history),
        extras=dict(item.extras),
    )
    kept = [entry for entry in existing if entry.name not in drop]
    return [stamped] + kept


@dataclass(frozen=True)
class VaultKey:
    key: bytes
    salt: bytes
    n: int
    r: int
    p: int
    recovery_salt: bytes = b""
    passphrase_wrap: bytes = b""
    recovery_wrap: bytes = b""


def vault_path() -> Path:
    """Encrypted file that holds saved passwords."""
    return saved_passwords_path().with_name("saved.vault")


def require_passphrase(passphrase: str) -> str:
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(
            _("Use at least {MIN_PASSPHRASE_LENGTH} characters for the passphrase.").format(MIN_PASSPHRASE_LENGTH=MIN_PASSPHRASE_LENGTH)
        )
    return passphrase


def normalize_recovery_key(recovery_key: str) -> str:
    """Ignore case and extra spaces so a written key still matches."""
    return " ".join(recovery_key.casefold().split())


def new_recovery_key() -> str:
    """Eight random words. This key is shown once and is not stored."""
    words = generator.load_wordlist()
    return " ".join(secrets.choice(words) for _ in range(RECOVERY_WORD_COUNT))


RECOVERY_CHECK_WORDS = 2


def recovery_check_positions() -> tuple[int, ...]:
    """Pick which words of the recovery key to ask back, as 0-based positions in order."""
    chosen = secrets.SystemRandom().sample(range(RECOVERY_WORD_COUNT), RECOVERY_CHECK_WORDS)
    return tuple(sorted(chosen))


def recovery_words_match(recovery_key: str, positions: tuple[int, ...], answers: list[str]) -> bool:
    """True when each answer is the recovery-key word at its position, ignoring case and spaces."""
    words = normalize_recovery_key(recovery_key).split()
    if len(answers) != len(positions):
        return False
    return all(
        0 <= position < len(words) and normalize_recovery_key(answer) == words[position]
        for position, answer in zip(positions, answers)
    )


def recovery_sheet_text(recovery_key: str, created: date | None = None) -> str:
    """The text of a printable recovery sheet. It holds the key, so keep the paper safe."""
    created = created or date.today()
    words = normalize_recovery_key(recovery_key).split()
    numbered = "\n".join(f"  {index:>2}. {word}" for index, word in enumerate(words, start=1))
    return (
        _(
            "Local Password recovery key\nCreated {value}\n\n{numbered}\n\nThis key opens "
            "your saved passwords if you forget the passphrase.\nAnyone with this "
            "sheet and your vault file can open the vault.\nKeep it somewhere safe "
            "and private. Changing the passphrase replaces this key.\n"
        ).format(value=created.isoformat(), numbered=numbered)
    )


def require_recovery_key(recovery_key: str) -> str:
    normalized = normalize_recovery_key(recovery_key)
    if len(normalized.split()) != RECOVERY_WORD_COUNT:
        raise ValueError(_("The recovery key is not complete."))
    return normalized


def passphrase_forms(secret: str) -> list[str]:
    """The byte forms of a passphrase to try at unlock, in order.

    The same accented text can arrive composed (NFC) or decomposed (NFD)
    depending on the keyboard and system. New keys use NFC. Vaults sealed
    before that used the text as typed, which was almost always one of the
    two, so trying both plus the exact input keeps them opening.
    """
    forms: list[str] = []
    for form in (unicodedata.normalize("NFC", secret), unicodedata.normalize("NFD", secret), secret):
        if form not in forms:
            forms.append(form)
    return forms


def new_vault_key(passphrase: str, recovery_key: str, *, n: int = SCRYPT_N) -> VaultKey:
    """Derive an LPV2 key. The passphrase and recovery key are not kept."""
    require_passphrase(passphrase)
    passphrase = unicodedata.normalize("NFC", passphrase)
    salt = os.urandom(16)
    normalized = require_recovery_key(recovery_key)
    recovery_salt = os.urandom(16)
    header = _v2_header(n, SCRYPT_R, SCRYPT_P, salt, recovery_salt)
    dek = os.urandom(32)
    passphrase_wrap = _wrap_dek(_derive_key(passphrase, salt, n, SCRYPT_R, SCRYPT_P), dek, header)
    recovery_wrap = _wrap_dek(
        _derive_key(normalized, recovery_salt, n, SCRYPT_R, SCRYPT_P),
        dek,
        header,
    )
    return VaultKey(dek, salt, n, SCRYPT_R, SCRYPT_P, recovery_salt, passphrase_wrap, recovery_wrap)


def _derive_key(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    if r != SCRYPT_R or p != SCRYPT_P or n < 2**14 or n > MAX_READ_SCRYPT_N or n & (n - 1):
        raise ValueError(_("The saved password file is damaged."))
    kdf = Scrypt(salt=salt, length=32, n=n, r=r, p=p)
    return kdf.derive(passphrase.encode("utf-8"))


def _entry_to_json(item: SavedPassword) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": clean_name(item.name),
        "password": _password_line(item.password),
    }
    if item.username:
        payload["username"] = clean_username(item.username)
    if item.url:
        payload["url"] = clean_url(item.url)
    if item.notes:
        payload["notes"] = clean_notes(item.notes)
    if item.category:
        payload["category"] = clean_category(item.category)
    if item.favorite:
        payload["favorite"] = True
    if item.archived:
        payload["archived"] = True
    if item.created:
        payload["created"] = item.created
    if item.modified:
        payload["modified"] = item.modified
    if item.last_used:
        payload["last_used"] = item.last_used
    if item.history:
        payload["history"] = [
            (
                {"password": revision.password, "replaced_at": revision.replaced_at}
                if revision.replaced_at
                else {"password": revision.password}
            )
            for revision in item.history
        ]
    for key, value in item.extras.items():
        if key not in KNOWN_ENTRY_KEYS:
            payload[key] = value
    return payload


def _history_from_json(value: object) -> tuple[PasswordRevision, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(_("The saved password file is damaged."))
    revisions: list[PasswordRevision] = []
    for entry in value:
        if not isinstance(entry, dict):
            raise ValueError(_("The saved password file is damaged."))
        password = entry.get("password")
        replaced_at = entry.get("replaced_at", "")
        if not isinstance(password, str):
            raise ValueError(_("The saved password file is damaged."))
        if replaced_at is None:
            replaced_at = ""
        if not isinstance(replaced_at, str):
            raise ValueError(_("The saved password file is damaged."))
        try:
            secret = _password_line(password)
        except ValueError as exc:
            raise ValueError(_("The saved password file is damaged.")) from exc
        if any(secret == kept.password for kept in revisions):
            continue
        revisions.append(PasswordRevision(secret, replaced_at.strip()))
        if len(revisions) >= MAX_PASSWORD_HISTORY:
            break
    return tuple(revisions)


def _entry_from_json(entry: dict) -> SavedPassword:
    if not isinstance(entry.get("name"), str) or not isinstance(entry.get("password"), str):
        raise ValueError(_("The saved password file is damaged."))
    username = entry.get("username", "")
    url = entry.get("url", "")
    notes = entry.get("notes", "")
    category = entry.get("category", "")
    favorite = entry.get("favorite", False)
    archived = entry.get("archived", False)
    created = entry.get("created", "")
    modified = entry.get("modified", "")
    last_used = entry.get("last_used", "")
    if username is None:
        username = ""
    if url is None:
        url = ""
    if notes is None:
        notes = ""
    if category is None:
        category = ""
    if created is None:
        created = ""
    if modified is None:
        modified = ""
    if last_used is None:
        last_used = ""
    if not isinstance(username, str) or not isinstance(url, str) or not isinstance(notes, str):
        raise ValueError(_("The saved password file is damaged."))
    if not isinstance(category, str) or not isinstance(created, str) or not isinstance(modified, str):
        raise ValueError(_("The saved password file is damaged."))
    if not isinstance(last_used, str):
        raise ValueError(_("The saved password file is damaged."))
    if not isinstance(favorite, bool) or not isinstance(archived, bool):
        raise ValueError(_("The saved password file is damaged."))
    history = _history_from_json(entry.get("history"))
    extras = {
        key: value
        for key, value in entry.items()
        if key not in KNOWN_ENTRY_KEYS
    }
    return SavedPassword(
        clean_name(entry["name"]),
        _password_line(entry["password"]),
        username=clean_username(username),
        url=clean_url(url),
        notes=clean_notes(notes),
        category=clean_category(category),
        favorite=favorite,
        archived=archived,
        created=created.strip(),
        modified=modified.strip(),
        last_used=last_used.strip(),
        history=history,
        extras=extras,
    )


def _encode_saved(items: list[SavedPassword]) -> bytes:
    payload = [_entry_to_json(item) for item in items]
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _decode_saved(raw: bytes) -> list[SavedPassword]:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(_("The saved password file is damaged.")) from exc
    if isinstance(parsed, dict):
        parsed = _entries_from_versioned(parsed)
    if not isinstance(parsed, list):
        raise ValueError(_("The saved password file is damaged."))
    saved: list[SavedPassword] = []
    used: set[str] = set()
    for entry in parsed:
        if not isinstance(entry, dict):
            raise ValueError(_("The saved password file is damaged."))
        try:
            item = _entry_from_json(entry)
        except ValueError as exc:
            raise ValueError(_("The saved password file is damaged.")) from exc
        if item.name in used:
            continue
        used.add(item.name)
        saved.append(item)
    # Names that differ only in letter case, from older versions or other apps, are renamed.
    return distinct_names(saved)


def newer_vault_message() -> str:
    return _("This vault was saved by a newer version of Local Password. Update this app to open it.")


def _entries_from_versioned(wrapper: dict) -> object:
    """The entries inside {"version": 2, "entries": [...], "meta": {...}}.

    The bare list stays what this release writes; reading the wrapper now lets a
    later release write it without older installs calling the vault damaged.
    Unknown keys are ignored, and "meta" is reserved.
    """
    version = wrapper.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < PLAINTEXT_VERSION:
        raise ValueError(_("The saved password file is damaged."))
    if version > PLAINTEXT_VERSION:
        raise ValueError(newer_vault_message())
    meta = wrapper.get("meta", {})
    if not isinstance(meta, dict):
        raise ValueError(_("The saved password file is damaged."))
    return wrapper.get("entries")


def _prefer_text(left: str, right: str) -> str:
    return left if left.strip() else right


def _merge_histories(
    left: tuple[PasswordRevision, ...],
    right: tuple[PasswordRevision, ...],
    *,
    current_password: str,
) -> tuple[PasswordRevision, ...]:
    merged: list[PasswordRevision] = []
    for revision in (*left, *right):
        try:
            secret = _password_line(revision.password)
        except ValueError:
            continue
        if secret == current_password:
            continue
        if any(secret == kept.password for kept in merged):
            continue
        merged.append(PasswordRevision(secret, revision.replaced_at))
        if len(merged) >= MAX_PASSWORD_HISTORY:
            break
    return tuple(merged)


def _merge_matching_entry(local: SavedPassword, incoming: SavedPassword) -> SavedPassword:
    """Same password: keep one row and fill empty optional fields from the other copy."""
    favorites = local.favorite or incoming.favorite
    archived = local.archived and incoming.archived
    extras = dict(local.extras)
    for key, value in incoming.extras.items():
        extras.setdefault(key, value)
    created = local.created or incoming.created
    modified = max(local.modified, incoming.modified) if local.modified and incoming.modified else (
        local.modified or incoming.modified
    )
    last_used = max(local.last_used, incoming.last_used) if local.last_used and incoming.last_used else (
        local.last_used or incoming.last_used
    )
    return SavedPassword(
        local.name,
        local.password,
        username=_prefer_text(local.username, incoming.username),
        url=_prefer_text(local.url, incoming.url),
        notes=_prefer_text(local.notes, incoming.notes),
        category=_prefer_text(local.category, incoming.category),
        favorite=favorites,
        archived=archived,
        created=created,
        modified=modified,
        last_used=last_used,
        history=_merge_histories(local.history, incoming.history, current_password=local.password),
        extras=extras,
    )


def _v2_header(n: int, r: int, p: int, passphrase_salt: bytes, recovery_salt: bytes) -> bytes:
    return (
        VAULT_MAGIC_V2
        + n.to_bytes(4, "big")
        + r.to_bytes(4, "big")
        + p.to_bytes(4, "big")
        + passphrase_salt
        + recovery_salt
    )


def _wrap_dek(kek: bytes, dek: bytes, header: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(kek).encrypt(nonce, dek, header)


def _unwrap_dek(kek: bytes, wrapped: bytes, header: bytes) -> bytes:
    if len(wrapped) != WRAP_LEN:
        raise ValueError(_("The saved password file is damaged."))
    nonce, ciphertext = wrapped[:12], wrapped[12:]
    return AESGCM(kek).decrypt(nonce, ciphertext, header)


VAULT_CHANGED_MESSAGE = (
    _("The vault was changed by another Local Password window or another app since it was "
    "opened here. Your change was not saved. The latest version is shown; make the change again.")
)


class VaultChangedError(ValueError):
    """The vault file changed on disk since this window last read or wrote it."""


_ANY_FINGERPRINT = object()
LEGACY_READ_ONLY_MESSAGE = _(
    "This vault was made by an older version and has no recovery key, so it can only be read. "
    "Lock it, unlock it again and add the recovery key it offers, then save your change."
)


def vault_fingerprint(path: Path | None = None) -> str | None:
    """SHA-256 of the vault file's bytes, or None when there is no file."""
    path = vault_path() if path is None else path
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


# msvcrt reports a held lock as EACCES (non-blocking) or EDEADLOCK (after retrying).
_LOCK_HELD_ERRNOS = frozenset(
    {errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, getattr(errno, "EDEADLOCK", errno.EDEADLK)}
)
# Some network and FUSE folders cannot lock at all; the app then runs as it did before locks.
_LOCK_UNSUPPORTED_ERRNOS = frozenset(
    {errno.ENOLCK, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EINVAL, errno.ENOSYS}
)


def _lock_stream(stream, *, blocking: bool) -> None:
    """Take an OS lock on an open file. The OS drops it if the process exits."""
    if sys.platform == "win32":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))


def _unlock_stream(stream) -> None:
    if sys.platform == "win32":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@contextmanager
def _vault_write_lock(path: Path):
    """Serialize check-and-replace of the vault file across processes."""
    with open(path.with_name(path.name + ".lock"), "a+b") as stream:
        try:
            _lock_stream(stream, blocking=True)
        except OSError as exc:
            if exc.errno not in _LOCK_UNSUPPORTED_ERRNOS:
                raise
            yield
            return
        try:
            yield
        finally:
            _unlock_stream(stream)


class InstanceLock:
    """Held while the app runs, so a second copy does not edit the same vault."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._stream = None

    def acquire(self) -> bool:
        """False only when another running copy holds the lock."""
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            stream = open(self.path, "a+b")
        except OSError:
            return True
        try:
            _lock_stream(stream, blocking=False)
        except OSError as exc:
            stream.close()
            return exc.errno not in _LOCK_HELD_ERRNOS
        self._stream = stream
        return True

    def release(self) -> None:
        if self._stream is None:
            return
        try:
            _unlock_stream(self._stream)
        except OSError:
            pass
        self._stream.close()
        self._stream = None


def instance_lock_path() -> Path:
    return vault_path().with_name(".instance.lock")


def _atomic_write_vault(path: Path, blob: bytes) -> None:
    """Commit complete encrypted bytes; failed writes leave the existing vault intact."""
    if path.is_symlink():
        raise ValueError(_("The saved password file is a symbolic link."))
    descriptor, temporary = tempfile.mkstemp(prefix=".vault-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(blob)
            stream.flush()
            os.fsync(stream.fileno())
        # Recheck before replacement, including dangling symbolic links.
        if path.is_symlink():
            raise ValueError(_("The saved password file is a symbolic link."))
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    # Without this, a power cut soon after can bring back the old vault.
    folder_sync.fsync_directory(path.parent)


def vault_backup_directory(path: Path | None = None) -> Path:
    path = vault_path() if path is None else path
    return path.parent / "backups"


def _backup_stamp(candidate: Path) -> datetime | None:
    stem = candidate.name[len(VAULT_BACKUP_PREFIX):-len(VAULT_BACKUP_SUFFIX)]
    try:
        return datetime.strptime(stem.split("-", 1)[0], VAULT_BACKUP_STAMP_FORMAT).replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None


def _is_daily_backup(candidate: Path) -> bool:
    """Daily backups are tagged "auto"; others were taken before an import, merge, or CSV import."""
    stem = candidate.name[len(VAULT_BACKUP_PREFIX):-len(VAULT_BACKUP_SUFFIX)]
    parts = stem.split("-", 1)
    return len(parts) == 1 or parts[1] == VAULT_BACKUP_DAILY_TAG


def list_vault_backups(path: Path | None = None) -> list[Path]:
    """Encrypted vault backups, newest first."""
    directory = vault_backup_directory(path)
    if directory.is_symlink() or not directory.is_dir():
        return []
    found = []
    for candidate in directory.iterdir():
        name = candidate.name
        if not (name.startswith(VAULT_BACKUP_PREFIX) and name.endswith(VAULT_BACKUP_SUFFIX)):
            continue
        if candidate.is_symlink() or not candidate.is_file() or _backup_stamp(candidate) is None:
            continue
        found.append(directory / name)
    return sorted(found, key=lambda item: item.name, reverse=True)


def backup_vault_file(
    path: Path | None = None,
    *,
    reason: str = VAULT_BACKUP_DAILY_TAG,
    now: datetime | None = None,
    keep: int = MAX_VAULT_BACKUPS,
) -> Path | None:
    """Copy the encrypted vault file into backups/ and prune the oldest copies.

    The bytes are copied unchanged, so a backup opens with the passphrase or
    recovery key that sealed it. Daily backups and backups taken before an
    import, merge, or CSV import are pruned separately, `keep` of each, so a
    busy day of merges cannot push out the daily history. Returns None when
    there is no vault file.
    """
    path = vault_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The saved password file is a symbolic link."))
    if not path.is_file():
        return None
    blob = path.read_bytes()
    directory = vault_backup_directory(path)
    if directory.is_symlink():
        raise ValueError(_("The vault backup folder is a symbolic link."))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    tag = re.sub(r"[^a-z0-9]+", "-", reason.casefold()).strip("-") or VAULT_BACKUP_DAILY_TAG
    daily = tag == VAULT_BACKUP_DAILY_TAG
    existing = [backup for backup in list_vault_backups(path) if _is_daily_backup(backup) == daily]
    if existing and existing[0].read_bytes() == blob:
        return existing[0]
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    target = directory / (
        f"{VAULT_BACKUP_PREFIX}{moment.strftime(VAULT_BACKUP_STAMP_FORMAT)}-{tag}{VAULT_BACKUP_SUFFIX}"
    )
    _atomic_write_vault(target, blob)
    same_kind = [backup for backup in list_vault_backups(path) if _is_daily_backup(backup) == daily]
    for stale in same_kind[max(1, keep):]:
        try:
            stale.unlink()
        except OSError:
            pass
    return target


def _backup_due(path: Path, now: datetime | None = None) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    backups = [backup for backup in list_vault_backups(path) if _is_daily_backup(backup)]
    if not backups:
        return True
    newest = _backup_stamp(backups[0])
    if newest is None:
        return True
    moment = now or datetime.now(timezone.utc)
    return (moment - newest).total_seconds() >= VAULT_BACKUP_INTERVAL_SECONDS


def _vault_key_section(blob: bytes) -> bytes | None:
    """The header and key wraps, identical in every file sealed with the same key material."""
    if blob.startswith(VAULT_MAGIC_V2):
        size = 48 + WRAP_LEN + WRAP_LEN
    elif blob.startswith(VAULT_MAGIC):
        size = 32
    else:
        return None
    return blob[:size] if len(blob) > size else None


def remove_vault_backups(path: Path | None = None, *, sealed_like: bytes | None = None) -> int:
    """Delete automatic backups. Used after the passphrase changes.

    With sealed_like (the bytes of a vault file), only backups sealed with that
    file's key material are deleted: the copies of this vault that its retired
    passphrase and recovery key would still open. Backups of other vaults, such
    as the one an import replaced, are kept.
    """
    section = None if sealed_like is None else _vault_key_section(sealed_like)
    if sealed_like is not None and section is None:
        return 0
    removed = 0
    for backup in list_vault_backups(path):
        if section is not None:
            try:
                with open(backup, "rb") as stream:
                    if stream.read(len(section)) != section:
                        continue
            except OSError:
                continue
        try:
            backup.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def write_vault(
    material: VaultKey,
    items: list[SavedPassword],
    path: Path | None = None,
    *,
    auto_backup: bool = True,
    expect_fingerprint: object = _ANY_FINGERPRINT,
) -> str:
    """Encrypt saved passwords as LPV2. A later read needs the passphrase or the recovery key.

    Returns the SHA-256 of the bytes written (a vault_fingerprint value), so callers
    need not read the file back.

    With auto_backup, the previous file is copied to backups/ when the newest
    backup is more than a day old. A failed backup never blocks the save.

    With expect_fingerprint (a vault_fingerprint value, or None for no file),
    raises VaultChangedError instead of writing when the file on disk differs.
    A key from an LPV1 vault, which has no recovery key, is refused: LPV1 is read only.
    """
    if material is None:
        raise ValueError(_("Saved passwords are locked. Unlock them and try again."))
    if not material.recovery_wrap:
        raise ValueError(LEGACY_READ_ONLY_MESSAGE)
    path = vault_path() if path is None else path
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    if path.is_symlink():
        raise ValueError(_("The saved password file is a symbolic link."))
    header = _v2_header(material.n, material.r, material.p, material.salt, material.recovery_salt)
    associated = header + material.passphrase_wrap + material.recovery_wrap
    body = material.passphrase_wrap + material.recovery_wrap
    nonce = os.urandom(12)
    ciphertext = AESGCM(material.key).encrypt(nonce, _encode_saved(items), associated)
    with _vault_write_lock(path):
        if expect_fingerprint is not _ANY_FINGERPRINT and vault_fingerprint(path) != expect_fingerprint:
            raise VaultChangedError(VAULT_CHANGED_MESSAGE)
        if auto_backup and _backup_due(path):
            try:
                backup_vault_file(path)
            except (OSError, ValueError):
                pass
        blob = header + body + nonce + ciphertext
        _atomic_write_vault(path, blob)
    return hashlib.sha256(blob).hexdigest()


def change_vault_credentials(
    items: list[SavedPassword],
    new_passphrase: str,
    *,
    recovery_key: str | None = None,
    path: Path | None = None,
    n: int = SCRYPT_N,
    expect_fingerprint: object = _ANY_FINGERPRINT,
) -> tuple[VaultKey, str]:
    """Seal the vault under a new passphrase and recovery key.

    The previous passphrase and recovery key stop opening the file. Automatic
    backups sealed with them are removed once the new file is written; backups
    of other vaults are kept. With expect_fingerprint, raises VaultChangedError
    and changes nothing when the file on disk differs. Returns the new key
    material and the recovery key to show once.
    """
    path = vault_path() if path is None else path
    recovery = new_recovery_key() if recovery_key is None else require_recovery_key(recovery_key)
    material = new_vault_key(new_passphrase, recovery, n=n)
    try:
        previous = path.read_bytes() if path.is_file() and not path.is_symlink() else None
    except OSError:
        previous = None
    if expect_fingerprint is not _ANY_FINGERPRINT:
        seen = None if previous is None else hashlib.sha256(previous).hexdigest()
        if seen != expect_fingerprint:
            raise VaultChangedError(VAULT_CHANGED_MESSAGE)
    write_vault(material, items, path, auto_backup=False, expect_fingerprint=expect_fingerprint)
    if previous is not None:
        remove_vault_backups(path, sealed_like=previous)
    return material, recovery


def open_vault(secret: str, path: Path | None = None) -> tuple[VaultKey, list[SavedPassword]]:
    """Unlock saved passwords. A wrong passphrase or recovery key raises ValueError."""
    path = vault_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The saved password file is a symbolic link."))
    if not path.is_file():
        raise ValueError(_("The saved password file is damaged."))
    return open_vault_bytes(secret, path.read_bytes())


def open_vault_bytes(secret: str, blob: bytes) -> tuple[VaultKey, list[SavedPassword]]:
    """Unlock a vault that is already in memory."""
    if len(secret) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(_("That passphrase or recovery key did not unlock the saved passwords."))
    if blob.startswith(VAULT_MAGIC_V2):
        return _open_vault_v2(secret, blob)
    if blob.startswith(VAULT_MAGIC):
        return _open_vault_v1(secret, blob)
    raise ValueError(_("The saved password file is damaged."))


def items_from_same_vault(blob: bytes, material: VaultKey) -> list[SavedPassword] | None:
    """Read a vault sealed with this same key. A different vault returns None."""
    try:
        raw = same_key_bytes(blob, material)
    except ValueError:
        return None
    return None if raw is None else _decode_saved(raw)


def _sealed_prefix(material: VaultKey) -> bytes:
    header = _v2_header(material.n, material.r, material.p, material.salt, material.recovery_salt)
    return header + material.passphrase_wrap + material.recovery_wrap


def seal_bytes(material: VaultKey, raw: bytes) -> bytes:
    """Seal plaintext in the same LPV2 envelope, with the same key, as saved.vault."""
    if material is None or not material.recovery_wrap:
        raise ValueError(_("Saved passwords are locked. Unlock them and try again."))
    prefix = _sealed_prefix(material)
    nonce = os.urandom(12)
    return prefix + nonce + AESGCM(material.key).encrypt(nonce, raw, prefix)


def same_key_bytes(blob: bytes, material: VaultKey) -> bytes | None:
    """Plaintext of an envelope sealed with this key; None when another key sealed it.

    Raises ValueError when the envelope is this key's but its contents do not
    verify, as with a file a sync tool has not finished copying.
    """
    if not material.recovery_wrap or not blob.startswith(VAULT_MAGIC_V2):
        return None
    prefix = _sealed_prefix(material)
    if not blob.startswith(prefix):
        return None
    if len(blob) < len(prefix) + 12 + 16:
        raise ValueError(_("The saved password file is damaged."))
    nonce = blob[len(prefix) : len(prefix) + 12]
    try:
        return AESGCM(material.key).decrypt(nonce, blob[len(prefix) + 12 :], prefix)
    except InvalidTag as exc:
        raise ValueError(_("The saved password file is damaged.")) from exc


def merge_saved(
    local: list[SavedPassword], incoming: list[SavedPassword]
) -> tuple[list[SavedPassword], int]:
    """Keep every name. A different password for the same name is stored beside it."""
    return merge_entries(local, incoming, conflict_suffix=_(" (other device)"))


@dataclass(frozen=True)
class MergeReport:
    """What a merge did: new entries, entries that matched one already saved, and renames."""

    added: int = 0
    matched: int = 0
    renamed: tuple[tuple[str, str], ...] = ()


def merge_entries(
    local: list[SavedPassword],
    incoming: list[SavedPassword],
    *,
    conflict_suffix: str = " (imported)",
) -> tuple[list[SavedPassword], int]:
    """Merge incoming entries. Same password fills empty fields; a clash gets a new name."""
    merged, report = merge_with_report(local, incoming, conflict_suffix=conflict_suffix)
    return merged, len(report.renamed)


def merge_with_report(
    local: list[SavedPassword],
    incoming: list[SavedPassword],
    *,
    conflict_suffix: str = " (imported)",
) -> tuple[list[SavedPassword], MergeReport]:
    """merge_entries, also saying which incoming names were renamed and to what."""
    merged: list[SavedPassword] = []
    taken: dict[str, int] = {}
    added = matched = 0
    renamed: list[tuple[str, str]] = []
    for item in local:
        taken[name_key(item.name)] = len(merged)
        merged.append(item)
    for item in incoming:
        slot = taken.get(name_key(item.name))
        if slot is None:
            taken[name_key(item.name)] = len(merged)
            merged.append(item)
            added += 1
            continue
        if merged[slot].password == item.password:
            merged[slot] = _merge_matching_entry(merged[slot], item)
            matched += 1
            continue
        name = _unique_entry_name(item.name, taken, conflict_suffix)
        taken[name_key(name)] = len(merged)
        merged.append(replace(item, name=name))
        added += 1
        renamed.append((item.name, name))
    return merged, MergeReport(added, matched, tuple(renamed))


def _unique_entry_name(name: str, taken: dict[str, int], suffix: str) -> str:
    """name + suffix, numbered until its name_key is not in taken (which holds name keys)."""
    room = MAX_NAME_LENGTH - len(suffix)
    base = name[:room].rstrip() if len(name) + len(suffix) > MAX_NAME_LENGTH else name
    candidate = f"{base}{suffix}"
    number = 2
    while name_key(candidate) in taken:
        if suffix.endswith(")"):
            numbered = f"{suffix[:-1]} {number})"
        else:
            numbered = f"{suffix} {number}"
        room = MAX_NAME_LENGTH - len(numbered)
        base = name[:room].rstrip()
        candidate = f"{base}{numbered}"
        number += 1
    return candidate


CSV_NAME_KEYS = ("name", "title", "account", "entry")
CSV_USERNAME_KEYS = ("username", "user", "login", "login_username", "email")
CSV_PASSWORD_KEYS = ("password", "pass", "passwd", "login_password")
CSV_URL_KEYS = ("url", "website", "web site", "login_uri", "uri", "href")
CSV_NOTES_KEYS = ("notes", "note", "comments", "extra")
CSV_CATEGORY_KEYS = ("category", "folder", "group", "grouping")
# Bitwarden login_totp, 1Password OTPAuth, KeePassXC TOTP, LastPass totp.
CSV_TOTP_KEYS = ("totp", "login_totp", "otpauth", "otp")

# Each manager's CSV export uses columns the keys above already read; tests pin those headers.
CSV_EXPORT_STEPS = (
    (_("Chrome or Edge"), _("Open password settings, then choose Export passwords.")),
    (_("Firefox"), _("Open Passwords (about:logins), open its menu, then choose Export passwords.")),
    (_("Bitwarden"), _("Choose Tools, then Export vault, with the .csv file format.")),
    ("1Password", _("Choose File, then Export, with the CSV format.")),
    ("LastPass", _("Open Advanced options, then choose Export.")),
    ("KeePassXC", _("Choose Database, then Export, then CSV file.")),
)
ONBOARDING_IMPORT_RESPONSE = 2
CSV_EXPORT_NOTE = (
    _("If a menu has moved, look for Export in that app's settings. "
    "The export file is not encrypted, so delete it after importing.")
)


def _csv_cell(row: dict[str, str], keys: tuple[str, ...]) -> str:
    lowered = {str(key).strip().casefold(): value for key, value in row.items() if key is not None}
    for key in keys:
        value = lowered.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


# Why a CSV row was not imported.
SKIP_NO_PASSWORD = "no_password"
SKIP_MULTILINE_PASSWORD = "multiline_password"
SKIP_INVALID_FIELD = "invalid_field"


@dataclass(frozen=True)
class SkippedRow:
    """A CSV row left out. row is the spreadsheet row number: the header is row 1."""

    row: int
    reason: str
    detail: str = ""


@dataclass(frozen=True)
class CsvImport:
    items: list[SavedPassword]
    skipped: tuple[SkippedRow, ...] = ()
    renamed: tuple[tuple[str, str], ...] = ()


def parse_password_csv(text: str) -> list[SavedPassword]:
    """Read common password-manager CSV exports into vault entries."""
    return read_password_csv(text).items


def read_password_csv(text: str) -> CsvImport:
    """parse_password_csv, also listing skipped rows and names repeated in the file."""
    raw = text.lstrip("\ufeff")
    if not raw.strip():
        raise ValueError(_("That CSV file is empty."))
    reader = csv.DictReader(io.StringIO(raw))
    if reader.fieldnames is None:
        raise ValueError(_("That CSV file has no header row."))
    headers = {str(name).strip().casefold() for name in reader.fieldnames if name}
    if not headers:
        raise ValueError(_("That CSV file has no header row."))
    if not any(key in headers for key in CSV_PASSWORD_KEYS):
        raise ValueError(_("That CSV file needs a password column."))
    now = utc_now()
    items: list[SavedPassword] = []
    skipped: list[SkippedRow] = []
    renamed: list[tuple[str, str]] = []
    used: set[str] = set()
    unnamed = 0
    number = 1
    for row in reader:
        # Rows with every cell empty are not rows at all, here and on Android, and
        # are not counted, so row numbers match on both.
        if row is None or not any(_row_cells(row)):
            continue
        number += 1
        password = _csv_cell(row, CSV_PASSWORD_KEYS)
        if not password:
            skipped.append(SkippedRow(number, SKIP_NO_PASSWORD))
            continue
        try:
            secret = _password_line(password)
        except ValueError:
            skipped.append(SkippedRow(number, SKIP_MULTILINE_PASSWORD))
            continue
        name = _csv_cell(row, CSV_NAME_KEYS)
        if not name:
            url = _csv_cell(row, CSV_URL_KEYS)
            unnamed += 1
            name = url if url else _("Imported {unnamed}").format(unnamed=unnamed)
        try:
            label = clean_name(name)
        except ValueError:
            unnamed += 1
            label = clean_name(_("Imported {unnamed}").format(unnamed=unnamed))
        try:
            entry = SavedPassword(
                label,
                secret,
                username=clean_username(_csv_cell(row, CSV_USERNAME_KEYS)),
                url=clean_url(_csv_cell(row, CSV_URL_KEYS)),
                notes=clean_notes(_csv_cell(row, CSV_NOTES_KEYS)),
                category=clean_category(_csv_cell(row, CSV_CATEGORY_KEYS)),
                created=now,
                modified=now,
                extras=_imported_totp(_csv_cell(row, CSV_TOTP_KEYS)),
            )
        except ValueError as exc:
            skipped.append(SkippedRow(number, SKIP_INVALID_FIELD, str(exc)))
            continue
        if name_key(label) in used:
            fresh = _unique_entry_name(label, dict.fromkeys(used, 0), " (imported)")
            renamed.append((label, fresh))
            entry = replace(entry, name=fresh)
        used.add(name_key(entry.name))
        items.append(entry)
    if not items:
        raise ValueError(_("No password rows were found in that CSV file."))
    return CsvImport(items, tuple(skipped), tuple(renamed))


def _row_cells(row: dict) -> list[str]:
    """Every cell of a DictReader row, including cells beyond the header (kept under None)."""
    cells: list[str] = []
    for value in row.values():
        if isinstance(value, list):
            cells.extend(str(cell) for cell in value)
        elif value is not None:
            cells.append(str(value))
    return cells


def skipped_row_text(skipped: SkippedRow) -> str:
    if skipped.reason == SKIP_NO_PASSWORD:
        return _("Row {row}: no password.").format(row=skipped.row)
    if skipped.reason == SKIP_MULTILINE_PASSWORD:
        return _("Row {row}: the password has a line break.").format(row=skipped.row)
    return _("Row {row}: {problem}").format(row=skipped.row, problem=skipped.detail)


def import_details(
    report: MergeReport,
    skipped: tuple[SkippedRow, ...] = (),
    renamed_in_file: tuple[tuple[str, str], ...] = (),
) -> tuple[str, list[str]]:
    """Extra sentences for an import's status, and one line per rename or skipped row."""
    sentences: list[str] = []
    if report.matched:
        sentences.append(ngettext(
            "{count} was already saved with the same password; only empty details were filled in.",
            "{count} were already saved with the same password; only empty details were filled in.",
            report.matched,
        ).format(count=report.matched))
    if skipped:
        sentences.append(ngettext(
            "{count} row was skipped. Keep the CSV file until you have checked the list below.",
            "{count} rows were skipped. Keep the CSV file until you have checked the list below.",
            len(skipped),
        ).format(count=len(skipped)))
    lines = [
        _("Renamed to avoid a clash: {old} → {new}").format(old=old, new=new)
        for old, new in (*renamed_in_file, *report.renamed)
    ]
    lines += [skipped_row_text(row) for row in skipped]
    return " ".join(sentences), lines


def _imported_totp(text: str) -> dict[str, object]:
    """Keep an imported two-factor key. One that cannot be read is kept as written, for fixing in Edit."""
    if not text:
        return {}
    try:
        return {TOTP_KEY: clean_totp(text)}
    except ValueError:
        return {TOTP_KEY: text[:MAX_TOTP_LENGTH]}


def entry_totp_text(item: SavedPassword) -> str:
    value = item.extras.get(TOTP_KEY)
    return value if isinstance(value, str) else ""


def write_private_export(path: Path, data: bytes) -> None:
    """Write an export so only this user can read it, from the first byte.

    The file is created 0600 rather than chmod-ed after writing, an existing file
    being replaced is narrowed to 0600 before anything is written, and a symlink
    at the path is refused instead of followed.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(descriptor, 0o600)
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


# A cell starting with one of these runs as a formula in Excel or LibreOffice
# (OWASP "CSV injection"), including the full-width forms.
SPREADSHEET_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\uff1d", "\uff0b", "\uff0d", "\uff20")


def spreadsheet_safe_cell(value: str) -> str:
    """Prefix a cell a spreadsheet would run as a formula with an apostrophe."""
    return "'" + value if value.startswith(SPREADSHEET_FORMULA_STARTS) else value


def format_password_csv(items: list[SavedPassword], spreadsheet_safe: bool = False) -> str:
    """Write vault entries as a portable plaintext CSV other managers can import.

    With spreadsheet_safe, cells that a spreadsheet would run as formulas start
    with an apostrophe. Some password managers keep that apostrophe on import,
    so it is meant for files that will be opened in a spreadsheet.
    """
    if not items:
        raise ValueError(_("There are no saved passwords to export."))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["name", "username", "password", "url", "notes", "category", "totp"])
    for item in items:
        row = [item.name, item.username, item.password, item.url, item.notes, item.category, entry_totp_text(item)]
        writer.writerow([spreadsheet_safe_cell(cell) for cell in row] if spreadsheet_safe else row)
    return buffer.getvalue()


IMPORT_MERGE = "merge"
IMPORT_REPLACE = "replace"
# GTK reserves negative response ids; a custom button needs a positive one.
IMPORT_REPLACE_RESPONSE = 1


def store_vault_blob(
    blob: bytes,
    path: Path | None = None,
    *,
    expect_fingerprint: object = _ANY_FINGERPRINT,
) -> Path:
    """Write a vault received from another device without changing its bytes.

    With expect_fingerprint (a vault_fingerprint value, or None for no file),
    raises VaultChangedError instead of writing when the file on disk differs.
    """
    if not blob.startswith((VAULT_MAGIC, VAULT_MAGIC_V2)):
        raise ValueError(_("The saved password file is damaged."))
    path = vault_path() if path is None else path
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError(_("The saved password file is a symbolic link."))
    with _vault_write_lock(path):
        if expect_fingerprint is not _ANY_FINGERPRINT and vault_fingerprint(path) != expect_fingerprint:
            raise VaultChangedError(VAULT_CHANGED_MESSAGE)
        _atomic_write_vault(path, blob)
    return path


def _open_vault_v1(passphrase: str, blob: bytes) -> tuple[VaultKey, list[SavedPassword]]:
    if len(blob) < 44 + 16:
        raise ValueError(_("The saved password file is damaged."))
    n = int.from_bytes(blob[4:8], "big")
    r = int.from_bytes(blob[8:12], "big")
    p = int.from_bytes(blob[12:16], "big")
    salt = blob[16:32]
    nonce = blob[32:44]
    ciphertext = blob[44:]
    header = blob[:32]
    for form in passphrase_forms(passphrase):
        try:
            key = _derive_key(form, salt, n, r, p)
            raw = AESGCM(key).decrypt(nonce, ciphertext, header)
        except InvalidTag:
            continue
        except ValueError as exc:
            raise ValueError(_("The saved password file is damaged.")) from exc
        return VaultKey(key, salt, n, r, p), _decode_saved(raw)
    raise ValueError(_("That passphrase did not unlock the saved passwords."))


def _open_vault_v2(secret: str, blob: bytes) -> tuple[VaultKey, list[SavedPassword]]:
    material, raw = open_sealed_bytes(secret, blob)
    return material, _decode_saved(raw)


def open_sealed_bytes(secret: str, blob: bytes) -> tuple[VaultKey, bytes]:
    """Unlock an LPV2 envelope and return its key material and plaintext."""
    if len(secret) < MIN_PASSPHRASE_LENGTH or not blob.startswith(VAULT_MAGIC_V2):
        raise ValueError(_("That passphrase or recovery key did not unlock the saved passwords."))
    fixed = 48 + WRAP_LEN + WRAP_LEN + 12
    if len(blob) < fixed + 16:
        raise ValueError(_("The saved password file is damaged."))
    n = int.from_bytes(blob[4:8], "big")
    r = int.from_bytes(blob[8:12], "big")
    p = int.from_bytes(blob[12:16], "big")
    passphrase_salt = blob[16:32]
    recovery_salt = blob[32:48]
    passphrase_wrap = blob[48:48 + WRAP_LEN]
    recovery_wrap = blob[48 + WRAP_LEN:48 + WRAP_LEN + WRAP_LEN]
    nonce = blob[48 + WRAP_LEN + WRAP_LEN:48 + WRAP_LEN + WRAP_LEN + 12]
    ciphertext = blob[48 + WRAP_LEN + WRAP_LEN + 12:]
    header = blob[:48]
    associated = header + passphrase_wrap + recovery_wrap
    dek = None
    for form in passphrase_forms(secret):
        dek = _unlock_dek(form, passphrase_salt, passphrase_wrap, n, r, p, header)
        if dek is not None:
            break
    if dek is None:
        dek = _unlock_dek(
            normalize_recovery_key(secret),
            recovery_salt,
            recovery_wrap,
            n,
            r,
            p,
            header,
        )
    if dek is None:
        raise ValueError(_("That passphrase or recovery key did not unlock the saved passwords."))
    try:
        raw = AESGCM(dek).decrypt(nonce, ciphertext, associated)
    except InvalidTag as exc:
        raise ValueError(_("The vault unlocked, but its contents could not be verified. Keep this file and restore an encrypted backup.")) from exc
    material = VaultKey(
        dek,
        passphrase_salt,
        n,
        r,
        p,
        recovery_salt,
        passphrase_wrap,
        recovery_wrap,
    )
    return material, raw


def _unlock_dek(
    secret: str,
    salt: bytes,
    wrapped: bytes,
    n: int,
    r: int,
    p: int,
    header: bytes,
) -> bytes | None:
    try:
        kek = _derive_key(secret, salt, n, r, p)
        return _unwrap_dek(kek, wrapped, header)
    except InvalidTag:
        return None
    except ValueError as exc:
        raise ValueError(_("The saved password file is damaged.")) from exc


def erase_saved_file(path: Path) -> None:
    """Overwrite a leftover plaintext file, then delete it."""
    if not path.exists():
        return
    if path.is_symlink() or not path.is_file():
        raise ValueError(_("The saved password file is a symbolic link."))
    size = path.stat().st_size
    flags = os.O_WRONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    try:
        os.write(descriptor, b"\0" * size)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    path.unlink()


def copy_with_xclip(text: str) -> bool:
    """Copy text by piping it to xclip. The password is not a command argument."""
    if shutil.which("xclip") is None:
        return False
    try:
        subprocess.run(
            ["xclip", "-selection", "clipboard", "-in"],
            input=text.encode("utf-8"),
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def read_xclip() -> str | None:
    """The clipboard text according to xclip, or None when xclip cannot say."""
    if shutil.which("xclip") is None:
        return None
    try:
        result = subprocess.run(
            ["xclip", "-selection", "clipboard", "-out"],
            check=False,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.decode("utf-8", "replace") if result.returncode == 0 else None


def _icon_candidates() -> list[Path]:
    here = Path(__file__).resolve().parent
    root = generator.app_root()
    return [
        root / "local-password.png",
        here / "local-password.png",
        here / "packaging" / "windows" / "local-password.png",
        root / "local-password.svg",
        here / "local-password.svg",
        here / "packaging" / "local-password.svg",
        Path("/usr/share/icons/hicolor/scalable/apps/local-password.svg"),
    ]


def install_styles(gtk, gdk) -> None:
    provider = gtk.CssProvider()
    provider.load_from_data(STYLES.encode("utf-8"))
    gtk.StyleContext.add_provider_for_screen(
        gdk.Screen.get_default(),
        provider,
        gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def set_windows_app_id() -> None:
    """Tell Windows this window is its own app, so the taskbar keeps its icon."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LocalPassword.App")
    except Exception:
        return


def show_already_running(gtk) -> None:
    dialog = gtk.MessageDialog(
        modal=True,
        message_type=gtk.MessageType.INFO,
        buttons=gtk.ButtonsType.OK,
        text=_("Local Password is already open"),
    )
    dialog.format_secondary_text(
        _("Switch to the window that is already open. A second copy could overwrite "
        "changes made in the first.")
    )
    dialog.set_title(_("Local Password"))
    dialog.run()
    dialog.destroy()


def main() -> None:
    crash_log.install(lambda: load_preferences().crash_diagnostics, diagnostics_path, APP_VERSION)
    set_windows_app_id()
    repair_bundled_icons()
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    if Gdk.Display.get_default() is None:
        print(
            _("Local Password needs a graphical session. There is no page to open."),
            file=sys.stderr,
        )
        raise SystemExit(1)

    instance = InstanceLock(instance_lock_path())
    if not instance.acquire():
        show_already_running(Gtk)
        raise SystemExit(0)

    install_styles(Gtk, Gdk)

    from gi.repository import GLib

    window = PasswordWindow(Gtk, Gdk)
    window.window.connect("destroy", Gtk.main_quit)
    window.start_browser_bridge()
    window.window.show_all()
    window.show_section(window.section)
    GLib.idle_add(window.maybe_show_onboarding)
    GLib.idle_add(window.maybe_prompt_lock_on_open)
    GLib.idle_add(window.maybe_check_for_updates)
    try:
        Gtk.main()
    finally:
        window.stop_browser_bridge()


class PasswordWindow:
    """GTK window. Constructed with the Gtk and Gdk modules so import stays light."""

    @property
    def vault_key(self) -> VaultKey | None:
        return self._vault_key

    @vault_key.setter
    def vault_key(self, material: VaultKey | None) -> None:
        # Every unlock, create, import, and re-key sets the key right after it
        # reads or writes the file, so the fingerprint is taken here.
        if material is None:
            self._browser_session.end()
        unlocking = material is not None and getattr(self, "_vault_key", None) is None
        self._vault_key = material
        self._vault_fingerprint: str | None = None
        if material is not None:
            try:
                self._vault_fingerprint = vault_fingerprint()
            except OSError:
                pass
        if unlocking:
            self._schedule_folder_sync()

    def _commit_vault(self, items: list[SavedPassword]) -> None:
        """Write the vault, refusing when another window or app changed the file first."""
        try:
            self._vault_fingerprint = write_vault(self.vault_key, items, expect_fingerprint=self._vault_fingerprint)
        except VaultChangedError:
            self._reload_changed_vault()
            raise
        # Every write starts from self.saved, so it carries the "last used" stamps.
        self._last_used_pending = False
        if not self._folder_syncing:
            self._schedule_folder_sync()

    def _reload_changed_vault(self) -> None:
        self._last_used_pending = False  # Stamps kept in memory go with the stale list.
        try:
            blob = read_vault_blob()
            latest = items_from_same_vault(blob, self.vault_key)
        except (OSError, ValueError):
            latest = None
        if latest is None:
            self._lock_saved()
            self._refresh_saved_rows()
            raise VaultChangedError(
                _("The vault was changed by another Local Password window or another app, "
                "so it was locked. Unlock it to load the latest version. Your change was not saved.")
            )
        self.saved = latest
        self._vault_fingerprint = hashlib.sha256(blob).hexdigest()
        self.revealed_names.clear()
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def __init__(self, gtk, gdk) -> None:
        self.gtk = gtk
        self.gdk = gdk
        self.mode = "characters"
        self.current = ""
        self._browser_session = BrowserSession()
        self._browser_bridge: BridgeServer | None = None
        self.folder_settings = folder_sync.load_settings()
        self.folder_outcome: folder_sync.SyncOutcome | None = None
        self._folder_syncing = False
        self._peer_cache = folder_sync.PeerCache()
        self._last_used_pending = False
        self._last_used_source = 0
        # Tests apply a sync in the same call instead of on a worker thread.
        self._folder_sync_inline = False
        self._folder_sync_source = 0
        self._folder_timer_source = 0

        self.window = gtk.Window(title=_("Local Password"))
        self.window.set_default_size(1040, 720)
        self.window.set_size_request(760, 580)
        self.window.get_style_context().add_class("app")
        for icon in _icon_candidates():
            if icon.is_file():
                try:
                    self.window.set_icon_from_file(str(icon))
                except Exception:
                    pass
                break

        root = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(20)
        root.set_margin_bottom(16)
        root.set_margin_start(20)
        root.set_margin_end(20)
        self.window.add(root)

        self.theme_mode = load_appearance_mode()
        self.dark = resolve_dark_mode(self.theme_mode)
        self.preferences = load_preferences()
        self.revealed_names: set[str] = set()
        self.breach_counts: dict[str, int] = {}
        self._breach_check_running = False
        self._import_report: object | None = None
        self._update_check_running = False
        self._latest_release: UpdateResult | None = None
        self._clipboard_generation = 0
        self._clipboard_value = ""
        self._clipboard_clear_source = 0
        self._last_activity = time.monotonic()
        self._auto_lock_source = 0
        self._search_source = 0
        self._saved_view_key: tuple | None = None
        self._saved_row_limit = SAVED_PAGE_SIZE
        self._saved_more: list[SavedPassword] = []
        self._idle_lock_source = 0
        self._onboarding_scheduled = False

        header = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        header.get_style_context().add_class("header-bar")
        top = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        brand_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=10)
        logo = self._brand_logo()
        if logo is not None:
            brand_row.pack_start(logo, False, False, 0)
        brand = gtk.Label(label=_("Local Password"), xalign=0)
        brand.get_style_context().add_class("brand")
        brand_row.pack_start(brand, False, False, 0)
        brand_row.set_hexpand(True)
        top.pack_start(brand_row, True, True, 0)

        status_box = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.vault_status = gtk.Label(label=_("No vault yet"), xalign=1)
        self.vault_status.get_style_context().add_class("vault-status")
        self.header_lock_button = gtk.Button(label=_("Unlock"))
        self.header_lock_button.get_style_context().add_class("secondary")
        self.header_lock_button.set_no_show_all(True)
        self.header_lock_button.hide()
        self.header_lock_button.connect("clicked", self.on_lock_toggle)
        self.update_available_button = gtk.Button(label=_("Update available"))
        self.update_available_button.get_style_context().add_class("secondary")
        self.update_available_button.set_tooltip_text(_("A newer release is on GitHub. Opens Settings."))
        self.update_available_button.set_no_show_all(True)
        self.update_available_button.hide()
        self.update_available_button.connect("clicked", lambda *_args: self.show_section("settings"))
        status_box.pack_start(self.update_available_button, False, False, 0)
        status_box.pack_start(self.vault_status, False, False, 0)
        status_box.pack_start(self.header_lock_button, False, False, 0)
        top.pack_start(status_box, False, False, 0)
        header.pack_start(top, False, False, 0)

        self.page_title = gtk.Label(label=_("Dashboard"), xalign=0)
        self.page_title.get_style_context().add_class("section-title")
        header.pack_start(self.page_title, False, False, 0)
        self.page_subtitle = gtk.Label(xalign=0)
        self.page_subtitle.get_style_context().add_class("hint")
        header.pack_start(self.page_subtitle, False, False, 0)
        root.pack_start(header, False, False, 0)

        nav = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=6)
        nav.set_homogeneous(True)
        self.dashboard_tab = gtk.Button(label=_("Dashboard"))
        self.create_tab = gtk.Button(label=_("Create"))
        self.saved_tab = gtk.Button(label=_("Vault"))
        self.settings_tab = gtk.Button(label=_("Settings"))
        self.dashboard_tab.set_no_show_all(True)
        for button in (
            self.create_tab,
            self.saved_tab,
            self.settings_tab,
        ):
            button.get_style_context().add_class("nav")
            nav.pack_start(button, True, True, 0)
        self.dashboard_tab.connect("clicked", lambda *_args: self.show_section("dashboard"))
        self.create_tab.connect("clicked", lambda *_args: self.show_section("generate"))
        self.saved_tab.connect("clicked", lambda *_args: self.show_section("saved"))
        self.settings_tab.connect("clicked", lambda *_args: self.show_section("settings"))
        root.pack_start(nav, False, False, 0)

        dashboard_frame, dashboard_shell = self._card()
        self.dashboard_view = dashboard_frame
        self.dashboard_view.set_vexpand(True)
        self.dashboard_view.set_no_show_all(True)
        self.dashboard_view.hide()
        root.pack_start(self.dashboard_view, True, True, 0)
        self._build_dashboard(self._scroll_page(dashboard_shell))

        columns = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=14)
        columns.set_vexpand(True)
        columns.set_homogeneous(True)
        self.create_view = columns
        root.pack_start(self.create_view, True, True, 0)

        controls_frame, controls_shell = self._card()
        columns.pack_start(controls_frame, True, True, 0)
        self._build_controls(self._scroll_page(controls_shell))

        result_frame, result = self._card()
        columns.pack_start(result_frame, True, True, 0)
        self._build_result(self._scroll_page(result))
        columns.reorder_child(result_frame, 0)

        saved_frame, saved_inner = self._card()
        self.saved_view = saved_frame
        self.saved_view.set_vexpand(True)
        self.saved_view.set_no_show_all(True)
        self.saved_view.hide()
        root.pack_start(self.saved_view, True, True, 0)

        settings_frame, settings_shell = self._card()
        self.settings_view = settings_frame
        self.settings_view.set_vexpand(True)
        self.settings_view.set_no_show_all(True)
        self.settings_view.hide()
        root.pack_start(self.settings_view, True, True, 0)
        self._build_settings(self._scroll_page(settings_shell))
        self.apply_dark()
        self._build_manager(saved_inner)
        self._track_activity(self.window)
        self._arm_auto_lock_timer()
        self.window.connect("destroy", lambda *_args: self._on_window_destroyed())
        self._arm_folder_timer()
        self._show_folder_settings()

    def set_theme_mode(self, mode: str) -> None:
        chosen = mode.casefold().strip()
        if chosen not in THEME_OPTIONS:
            return
        self.theme_mode = chosen
        self.dark = resolve_dark_mode(chosen)
        self.apply_dark()
        self._style_theme_buttons()
        try:
            store_appearance_mode(chosen)
        except OSError:
            pass

    def _style_theme_buttons(self) -> None:
        buttons = getattr(self, "theme_buttons", None)
        if not buttons:
            return
        for mode, button in buttons.items():
            style = button.get_style_context()
            if mode == self.theme_mode:
                style.add_class("on")
                style.remove_class("off")
            else:
                style.add_class("off")
                style.remove_class("on")

    def _persist_preferences(self) -> None:
        try:
            store_preferences(self.preferences)
        except OSError:
            self._sync_note(_("Could not save that setting on this computer."))

    def _on_clipboard_clear_changed(self, *_args) -> None:
        active = self.clipboard_clear_combo.get_active_id()
        if active is None:
            return
        seconds = _normalize_choice(
            int(active), CLIPBOARD_CLEAR_OPTIONS, DEFAULT_CLIPBOARD_CLEAR_SECONDS
        )
        self.preferences = replace(self.preferences, clipboard_clear_seconds=seconds)
        self._persist_preferences()

    def _on_auto_lock_changed(self, *_args) -> None:
        active = self.auto_lock_combo.get_active_id()
        if active is None:
            return
        seconds = _normalize_choice(int(active), AUTO_LOCK_OPTIONS, DEFAULT_AUTO_LOCK_SECONDS)
        self.preferences = replace(self.preferences, auto_lock_seconds=seconds)
        self._persist_preferences()
        self._note_activity()
        self._arm_auto_lock_timer()

    def _on_confirm_reveal_toggled(self, button) -> None:
        self.preferences = replace(
            self.preferences, confirm_before_reveal=bool(button.get_active())
        )
        self._persist_preferences()

    def _on_lock_on_open_toggled(self, button) -> None:
        self.preferences = replace(
            self.preferences, lock_on_open=bool(button.get_active())
        )
        self._persist_preferences()

    def _on_weekly_updates_toggled(self, button) -> None:
        self.preferences = replace(self.preferences, check_updates_weekly=bool(button.get_active()))
        self._persist_preferences()

    def on_check_for_updates(self, *_args) -> None:
        self._start_update_check(automatic=False)

    def maybe_check_for_updates(self) -> bool:
        """The weekly check, which runs only after the user turns it on."""
        if automatic_check_due(
            self.preferences.check_updates_weekly, self.preferences.last_update_check, date.today()
        ):
            self._start_update_check(automatic=True)
        return False

    def _start_update_check(self, *, automatic: bool) -> None:
        if self._update_check_running:
            return
        self._update_check_running = True
        self.check_updates_button.set_sensitive(False)
        if not automatic:
            self.update_status.set_text(_("Asking GitHub for the newest release…"))

        def worker() -> None:
            from gi.repository import GLib

            try:
                result = check_for_update(APP_VERSION)
                GLib.idle_add(self._update_check_finished, result, None, automatic)
            except ValueError as exc:
                GLib.idle_add(self._update_check_finished, None, str(exc), automatic)
            except Exception:
                GLib.idle_add(self._update_check_finished, None, _("Could not finish the update check."), automatic)

        threading.Thread(target=worker, daemon=True).start()

    def _update_check_finished(self, result: UpdateResult | None, error: str | None, automatic: bool) -> bool:
        self._update_check_running = False
        self.check_updates_button.set_sensitive(True)
        if result is None:
            if not automatic:
                self.update_status.set_text(error or _("Could not finish the update check."))
            return False
        self.preferences = replace(self.preferences, last_update_check=date.today().isoformat())
        self._persist_preferences()
        self._latest_release = result
        if result.newer:
            self.update_status.set_text(
                _("Local Password {latest} is available. This is {APP_VERSION}.").format(
                    latest=result.latest, APP_VERSION=APP_VERSION
                )
            )
            self.release_page_button.show()
            self.update_available_button.show()
        else:
            self.update_status.set_text(
                _("You have the newest release ({APP_VERSION}).").format(APP_VERSION=APP_VERSION)
            )
            self.release_page_button.hide()
            self.update_available_button.hide()
        return False

    def on_open_release_page(self, *_args) -> None:
        if self._latest_release is not None:
            webbrowser.open(self._latest_release.page_url)

    def _delete_diagnostics(self) -> bool:
        try:
            crash_log.clear(diagnostics_path())
        except OSError:
            self._sync_note(_("Could not delete the diagnostics file."))
            return False
        return True

    def _on_crash_diagnostics_toggled(self, button) -> None:
        enabled = bool(button.get_active())
        self.preferences = replace(self.preferences, crash_diagnostics=enabled)
        self._persist_preferences()
        if not enabled:
            self._delete_diagnostics()
        self._refresh_diagnostics()

    def _refresh_diagnostics(self) -> None:
        count = len(crash_log.read_records(diagnostics_path()))
        if not self.preferences.crash_diagnostics:
            text = _("Off. Nothing is recorded.")
        elif count:
            text = ngettext(
                "On. {count} error recorded on this computer.",
                "On. {count} errors recorded on this computer.",
                count,
            ).format(count=count)
        else:
            text = _("On. No errors recorded.")
        self.diagnostics_status.set_text(text)
        self.export_diagnostics_button.set_sensitive(count > 0)

    def on_export_diagnostics(self, *_args) -> None:
        gtk = self.gtk
        records = crash_log.read_records(diagnostics_path())
        if not records:
            self._refresh_diagnostics()
            return
        dialog = gtk.FileChooserDialog(
            title=_("Export diagnostics"),
            transient_for=self.window,
            action=gtk.FileChooserAction.SAVE,
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Export"), gtk.ResponseType.OK)
        dialog.set_current_name("local-password-diagnostics.json")
        dialog.set_do_overwrite_confirmation(True)
        response = dialog.run()
        target = dialog.get_filename()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not target:
            return
        try:
            Path(target).write_text(crash_log.export_text(records), encoding="utf-8")
        except OSError:
            self.diagnostics_status.set_text(_("Could not write that diagnostics file."))
            return
        self.diagnostics_status.set_text(
            ngettext(
                "Exported {count} record to {name}. Read it before you share it.",
                "Exported {count} records to {name}. Read it before you share it.",
                len(records),
            ).format(count=len(records), name=Path(target).name)
        )

    def on_lock_now(self, *_args) -> None:
        """Lock the vault immediately from Settings when it is unlocked."""
        self._note_activity()
        if self.vault_key is None:
            self._sync_note(_("The vault is already locked, or there is no vault yet."))
            return
        self._lock_saved()
        self._sync_note(_("Vault locked."))

    def _on_search_changed(self, *_args) -> None:
        from gi.repository import GLib

        self._cancel_pending_search()
        self._search_source = GLib.timeout_add(SEARCH_DEBOUNCE_MS, self._run_pending_search)

    def _run_pending_search(self) -> bool:
        self._search_source = 0
        self._refresh_saved_rows()
        return False

    def _cancel_pending_search(self) -> None:
        if self._search_source:
            from gi.repository import GLib

            GLib.source_remove(self._search_source)
            self._search_source = 0

    def on_clear_search(self, *_args) -> None:
        self.find_entry.set_text("")
        self._refresh_saved_rows()

    def _show_clear_search(self) -> None:
        self.clear_search_button.set_no_show_all(False)
        self.clear_search_button.show()

    def _hide_clear_search(self) -> None:
        self.clear_search_button.hide()
        self.clear_search_button.set_no_show_all(True)

    def maybe_show_onboarding(self) -> bool:
        if self._onboarding_scheduled or load_onboarding_done():
            return False
        self._onboarding_scheduled = True
        self._show_onboarding()
        return False

    def maybe_prompt_lock_on_open(self) -> bool:
        """When Lock on open is on, ask for the passphrase as soon as the window appears."""
        if not self.preferences.lock_on_open:
            return False
        if self.vault_key is not None or not self.locked:
            return False
        if not self._ensure_vault_key():
            self._update_lock_button()
            return False
        self.revealed_names.clear()
        self._clear_stale_lock_status()
        self._update_lock_button()
        if self.section == "dashboard":
            self._refresh_dashboard()
        else:
            self._refresh_saved_rows()
        return False

    def _show_onboarding(self) -> None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Welcome to Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        skip = dialog.add_button(_("Skip"), gtk.ResponseType.CANCEL)
        skip.get_style_context().add_class("secondary")
        import_button = dialog.add_button(_("Import passwords"), ONBOARDING_IMPORT_RESPONSE)
        import_button.get_style_context().add_class("secondary")
        start = dialog.add_button(_("Get started"), gtk.ResponseType.OK)
        start.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(10)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(18)
        title = gtk.Label(label=_("Passwords stay on this computer"), xalign=0)
        title.get_style_context().add_class("section-title")
        content.pack_start(title, False, False, 0)
        for line in (
            _("Generate a strong password or word passphrase, then save it under a name."),
            _("The first save asks for a passphrase and shows a recovery key once. Write that key down."),
            _("Saved passwords stay encrypted. Unlock with the passphrase or recovery key."),
            _("Use Create for passwords, Vault to search and manage, and Settings for backups."),
            _("Moving from another password manager? Import passwords reads its CSV export."),
        ):
            label = gtk.Label(label=line, xalign=0)
            label.set_line_wrap(True)
            label.get_style_context().add_class("hint")
            content.pack_start(label, False, False, 0)
        content.pack_start(self._csv_export_help(), False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        try:
            store_onboarding_done()
        except OSError:
            pass
        if response == ONBOARDING_IMPORT_RESPONSE:
            self.on_import_csv()

    def _note_activity(self, *_args) -> bool:
        self._last_activity = time.monotonic()
        return False

    def _track_activity(self, window) -> None:
        """Count key presses, clicks, and scrolling anywhere in this window as activity."""
        if getattr(window, "_lp_activity_controllers", None) is not None:
            return
        gtk = self.gtk
        window.connect("key-press-event", self._note_activity)
        window.connect("button-press-event", self._note_activity)
        # Capture-phase controllers see clicks and scrolls that child widgets consume.
        # GTK 3 does not keep controllers alive, so the window wrapper holds them.
        controllers = []
        try:
            press = gtk.GestureMultiPress.new(window)
            press.set_button(0)
            press.set_propagation_phase(gtk.PropagationPhase.CAPTURE)
            press.connect("pressed", self._note_activity)
            controllers.append(press)
        except (AttributeError, TypeError):
            pass
        scroll_class = getattr(gtk, "EventControllerScroll", None)
        if scroll_class is not None:
            try:
                scroll = scroll_class.new(window, gtk.EventControllerScrollFlags.BOTH_AXES)
                scroll.set_propagation_phase(gtk.PropagationPhase.CAPTURE)
                scroll.connect("scroll", self._note_activity)
                controllers.append(scroll)
            except (AttributeError, TypeError):
                pass
        window._lp_activity_controllers = controllers

    def _open_modal_windows(self) -> list:
        return [
            window
            for window in self.gtk.Window.list_toplevels()
            if window is not self.window and window.get_visible() and window.get_modal()
        ]

    def _arm_auto_lock_timer(self) -> None:
        from gi.repository import GLib

        if self._auto_lock_source:
            GLib.source_remove(self._auto_lock_source)
            self._auto_lock_source = 0
        if self.preferences.auto_lock_seconds <= 0:
            return
        self._auto_lock_source = GLib.timeout_add_seconds(15, self._check_auto_lock)

    def _check_auto_lock(self) -> bool:
        from gi.repository import GLib

        seconds = self.preferences.auto_lock_seconds
        if seconds <= 0 or self.vault_key is None:
            return True
        for window in self._open_modal_windows():
            self._track_activity(window)
        if time.monotonic() - self._last_activity < seconds or self._idle_lock_source:
            return True
        if self._finish_idle_lock():
            self._idle_lock_source = GLib.timeout_add(200, self._finish_idle_lock)
        return True

    def _finish_idle_lock(self) -> bool:
        """Lock once no dialog still depends on the unlocked vault.

        Dialogs run nested main loops, and the code after them writes with the
        vault key. Locking underneath them would lose the edit or crash, so they
        are cancelled first and the lock waits until they have returned.
        Returns True while it still has to wait.
        """
        if self.vault_key is None:
            self._idle_lock_source = 0
            return False
        blocking = [
            window
            for window in self._open_modal_windows()
            if not getattr(window, "_lp_lock_safe", False)
        ]
        if blocking:
            for window in blocking:
                if isinstance(window, self.gtk.Dialog):
                    window.response(self.gtk.ResponseType.CANCEL)
                else:
                    window.close()
            return True
        self._idle_lock_source = 0
        self._lock_saved()
        self.status.set_text(_("Saved passwords locked after sitting idle."))
        return False

    def _schedule_clipboard_clear(self, text: str) -> None:
        from gi.repository import GLib

        seconds = self.preferences.clipboard_clear_seconds
        if seconds <= 0 or not text:
            return
        self._clipboard_generation += 1
        generation = self._clipboard_generation
        self._clipboard_value = text
        if self._clipboard_clear_source:
            GLib.source_remove(self._clipboard_clear_source)
        self._clipboard_clear_source = GLib.timeout_add_seconds(
            seconds, self._clear_clipboard_if_unchanged, generation
        )

    def _on_window_destroyed(self) -> None:
        # Runs before Gtk.main_quit, while the clipboard can still be read.
        self.flush_last_used()
        self.clear_pending_clipboard()
        self._stop_folder_sync()

    def clear_pending_clipboard(self) -> None:
        """Clear a copied value now instead of when its timer fires (quit and lock).

        Only clears what this app copied and only if it is still on the clipboard,
        so text the user copied elsewhere afterwards is left alone.
        """
        if not self._clipboard_value:
            return
        if self._clipboard_clear_source:
            from gi.repository import GLib

            GLib.source_remove(self._clipboard_clear_source)
            self._clipboard_clear_source = 0
        self._clear_clipboard_if_unchanged(self._clipboard_generation)

    def _clear_clipboard_if_unchanged(self, generation: int) -> bool:
        self._clipboard_clear_source = 0
        if generation != self._clipboard_generation:
            return False
        expected = self._clipboard_value
        self._clipboard_value = ""
        if not expected:
            return False
        # Windows: GTK's clipboard is often not the system clipboard. Clear Win32 first.
        if sys.platform == "win32":
            current = generator.read_windows_clipboard_text()
            if current == expected:
                generator.clear_windows_clipboard()
        # Only clear if the copied text is still there: the user may have copied
        # something else since. GTK reads whoever owns the clipboard, this app
        # included; asking xclip while this app owns it would stall.
        try:
            clipboard = self.gtk.Clipboard.get(self.gdk.SELECTION_CLIPBOARD)
            current = clipboard.wait_for_text()
        except Exception:
            clipboard, current = None, read_xclip()
        if current != expected:
            return False
        if copy_with_xclip(""):
            return False
        if clipboard is not None:
            try:
                clipboard.set_text("", -1)
                clipboard.store()
            except Exception:
                pass
        return False

    def on_change_passphrase(self, *_args) -> None:
        """Replace the vault passphrase and show a fresh recovery key once."""
        self._note_activity()
        if not vault_path().is_file():
            self._sync_note(_("Save a password first. There is no vault to re-lock yet."))
            return
        current = self._prompt_passphrase(
            confirm=False,
            message=_("Enter the current passphrase or recovery key."),
        )
        if current is None:
            return
        try:
            blob = read_vault_blob()
            _material, items = open_vault_bytes(current, blob)
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not read the vault on this computer."))
            return
        opened_fingerprint = hashlib.sha256(blob).hexdigest()
        new_phrase = self._prompt_passphrase(
            confirm=True,
            message=_("Choose a new passphrase to lock saved passwords. It is not stored."),
        )
        if new_phrase is None:
            return
        recovery = new_recovery_key()
        if not self._confirm_recovery_key(recovery):
            self._sync_note(_("Passphrase not changed. Write down the recovery key to finish."))
            return
        try:
            material, _shown = change_vault_credentials(
                items,
                new_phrase,
                recovery_key=recovery,
                expect_fingerprint=opened_fingerprint,
            )
        except VaultChangedError:
            note = (
                _("The vault was changed by another Local Password window or another app while "
                "the new passphrase was chosen. The passphrase was not changed. Try again.")
            )
            if self.vault_key is not None:
                try:
                    self._reload_changed_vault()
                except VaultChangedError:
                    note += _(" The vault was locked; unlock it to load the latest version.")
            self._sync_note(note)
            return
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not rewrite the vault with the new passphrase."))
            return
        self.vault_key = material
        self.saved = items
        self.locked = False
        self.revealed_names.clear()
        self._update_lock_button()
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        self._sync_note(
            _("Passphrase changed. The old passphrase and recovery key no longer open this vault, "
            "and its backups sealed with them were removed. Backups of other vaults were kept.")
        )

    def on_export_vault(self, *_args) -> None:
        gtk = self.gtk
        try:
            blob = read_vault_blob()
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not read the vault on this computer."))
            return
        dialog = gtk.FileChooserDialog(
            title=_("Export vault"),
            transient_for=self.window,
            action=gtk.FileChooserAction.SAVE,
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Export"), gtk.ResponseType.OK)
        dialog.set_current_name("saved.vault")
        dialog.set_do_overwrite_confirmation(True)
        response = dialog.run()
        target = dialog.get_filename()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not target:
            return
        path = Path(target)
        try:
            write_private_export(path, blob)
        except OSError:
            self._sync_note(_("Could not write that export file."))
            return
        self._sync_note(_("Exported the encrypted vault to {name}.").format(name=path.name))

    def on_restore_backup(self, *_args) -> None:
        """Pick an automatic backup and import it through the verified import flow."""
        self._note_activity()
        folder = vault_backup_directory()
        if not list_vault_backups():
            self._sync_note(_("No automatic backups yet. One is kept each day you change the vault."))
            return
        self.on_import_vault(start_folder=folder, title=_("Restore backup"), offer_merge=False)

    def on_import_vault(
        self,
        *_args,
        start_folder: Path | None = None,
        title: str = _("Import vault"),
        offer_merge: bool = True,
    ) -> None:
        """Bring in a vault file only after it unlocks, backing up the current vault first.

        With a vault already here, Import merges by default and replacing is an
        explicit choice. Restore backup (``offer_merge=False``) replaces, since
        going back to an earlier copy is the point.
        """
        gtk = self.gtk
        self._note_activity()
        dialog = gtk.FileChooserDialog(
            title=title,
            transient_for=self.window,
            action=gtk.FileChooserAction.OPEN,
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Continue"), gtk.ResponseType.OK)
        if start_folder is not None and start_folder.is_dir():
            dialog.set_current_folder(str(start_folder))
        response = dialog.run()
        source = dialog.get_filename()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not source:
            return
        try:
            blob = Path(source).read_bytes()
        except OSError:
            self._sync_note(_("Could not read that vault file."))
            return
        if not is_vault_blob(blob):
            self._sync_note(_("That file is not a Local Password vault. Nothing was replaced."))
            return
        message = (
            _("Enter the passphrase or recovery key for the vault you are importing. "
            "Nothing on this computer changes until it unlocks.")
        )
        while True:
            secret = self._prompt_passphrase(confirm=False, message=message)
            if secret is None:
                self._sync_note(_("Import cancelled. The vault on this computer was not changed."))
                return
            try:
                material, items = open_vault_bytes(secret, blob)
            except ValueError as exc:
                message = _("{exc} Try again, or cancel to keep the current vault.").format(exc=exc)
                continue
            break
        current = vault_path()
        backup: Path | None = None
        if current.exists() and offer_merge:
            choice = self._choose_import_action(len(items))
            if choice is None:
                self._sync_note(_("Import cancelled. The vault on this computer was not changed."))
                return
            if choice == IMPORT_MERGE:
                self._merge_imported(items)
                return
        if current.exists() and not offer_merge:
            count = len(items)
            confirm = gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=gtk.MessageType.WARNING,
                buttons=gtk.ButtonsType.OK_CANCEL,
                text=_("Replace the vault on this computer?"),
            )
            confirm.format_secondary_text(
                ngettext(
                    "The chosen vault unlocked and holds {count} entry. The current "
                    "vault is copied to Backups first, so you can restore it later.",
                    "The chosen vault unlocked and holds {count} entries. The current "
                    "vault is copied to Backups first, so you can restore it later.",
                    count,
                ).format(count=count)
            )
            answer = confirm.run()
            confirm.destroy()
            if answer != gtk.ResponseType.OK:
                self._sync_note(_("Import cancelled. The vault on this computer was not changed."))
                return
        if current.exists():
            try:
                backup = backup_vault_file(current, reason="before-import")
            except (OSError, ValueError):
                self._sync_note(_("Could not back up the current vault, so nothing was replaced."))
                return
        try:
            store_vault_blob(blob)
        except (OSError, ValueError) as exc:
            self._sync_note(str(exc) if isinstance(exc, ValueError) else _("Could not import that vault."))
            return
        self._forget_folder_base()
        self.removed_entry = None
        self.undo_remove_button.hide()
        self.revealed_names.clear()
        self.breach_counts.clear()
        kept = _(" The previous vault was saved as {name}.").format(name=backup.name) if backup is not None else ""
        if not material.recovery_wrap:
            self._prepare_saved()
            self.show_section("saved")
            self._sync_note(_("Vault imported. Unlock it to add a recovery key.") + kept)
            return
        self.vault_key = material
        self.saved = items
        self.locked = False
        self.showing_saved = False
        self._update_lock_button()
        self.show_section("saved")
        self._refresh_saved_rows()
        self._sync_note(_("Vault imported and unlocked.") + kept)

    def _csv_export_help(self, expanded: bool = False):
        gtk = self.gtk
        expander = gtk.Expander(label=_("How to export from another password manager"))
        expander.set_expanded(expanded)
        body = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        body.set_margin_top(6)
        for manager, steps in CSV_EXPORT_STEPS:
            line = gtk.Label(label=f"{manager}: {steps}", xalign=0)
            line.set_line_wrap(True)
            line.set_selectable(True)
            body.pack_start(line, False, False, 0)
        note = gtk.Label(label=CSV_EXPORT_NOTE, xalign=0)
        note.set_line_wrap(True)
        note.get_style_context().add_class("hint")
        body.pack_start(note, False, False, 0)
        expander.add(body)
        return expander

    def _choose_import_action(self, incoming_count: int) -> str | None:
        """Merge is the default. Replace is an explicit button. None means cancel."""
        gtk = self.gtk
        here = len(self.saved) if self.vault_key is not None else None
        dialog = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.QUESTION,
            buttons=gtk.ButtonsType.NONE,
            text=_("Add the imported passwords to this vault?"),
        )
        summary = ngettext(
            "The chosen vault unlocked and holds {count} entry.",
            "The chosen vault unlocked and holds {count} entries.",
            incoming_count,
        ).format(count=incoming_count)
        if here is not None:
            summary += " " + ngettext(
                "This vault holds {count} entry.",
                "This vault holds {count} entries.",
                here,
            ).format(count=here)
        dialog.format_secondary_text(
            summary
            + "\n\n"
            + _("Merge keeps everything. If a name has a different password, the imported one is kept beside it.")
            + "\n\n"
            + _("Replace makes the imported file this computer's vault, with its passphrase.")
            + "\n\n"
            + _("Either way, the current vault is copied to Backups first.")
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Replace this vault"), IMPORT_REPLACE_RESPONSE)
        dialog.add_button(_("Merge"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        response = dialog.run()
        dialog.destroy()
        if response == gtk.ResponseType.OK:
            return IMPORT_MERGE
        if response == IMPORT_REPLACE_RESPONSE:
            return IMPORT_REPLACE
        return None

    def _merge_imported(self, incoming: list[SavedPassword]) -> None:
        """Merge imported entries into this computer's vault after backing it up."""
        if not self._ensure_vault_key(
            _(
                "Now enter the passphrase or recovery key for the vault on this computer, "
                "so the imported passwords can be added to it."
            )
        ):
            self._sync_note(_("Unlock this computer's vault to merge. Nothing was changed."))
            return
        merged, report = merge_with_report(self.saved, incoming, conflict_suffix=" (imported)")
        splits = len(report.renamed)
        try:
            backup = backup_vault_file(vault_path(), reason="before-import")
        except (OSError, ValueError):
            self._sync_note(_("Could not back up the current vault, so nothing was merged."))
            return
        try:
            self._commit_vault(merged)
        except VaultChangedError as exc:
            self._sync_note(_("{problem} Nothing was merged.").format(problem=exc))
            return
        except (OSError, ValueError):
            self._sync_note(_("Could not save the merged vault. The vault on this computer was not changed."))
            return
        self.saved = merged
        self.locked = False
        self.removed_entry = None
        self.undo_remove_button.hide()
        self.revealed_names.clear()
        self._update_lock_button()
        self.show_section("saved")
        self._refresh_saved_rows()
        added = report.added
        if splits:
            note = ngettext(
                "Merged {added} new entry ({splits} kept beside an existing name with a different password).",
                "Merged {added} new entries ({splits} kept beside an existing name with a different password).",
                added,
            ).format(added=added, splits=splits)
        else:
            note = ngettext(
                "Merged {added} new entry.", "Merged {added} new entries.", added
            ).format(added=added)
        extra, details = import_details(report)
        if extra:
            note += " " + extra
        if backup is not None:
            note += " " + _("The previous vault was saved as {name}.").format(name=backup.name)
        self._show_import_report(_("Import vault"), note, details)
        self._sync_note(note)

    def on_import_csv(self, *_args) -> None:
        gtk = self.gtk
        dialog = gtk.FileChooserDialog(
            title=_("Import CSV"),
            transient_for=self.window,
            action=gtk.FileChooserAction.OPEN,
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Import"), gtk.ResponseType.OK)
        filt = gtk.FileFilter()
        filt.set_name("CSV files")
        filt.add_pattern("*.csv")
        filt.add_pattern("*.txt")
        dialog.add_filter(filt)
        help_box = self._csv_export_help()
        help_box.show_all()
        dialog.set_extra_widget(help_box)
        response = dialog.run()
        source = dialog.get_filename()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not source:
            return
        try:
            text = Path(source).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = Path(source).read_text(encoding="latin-1")
            except OSError:
                self._sync_note(_("Could not read that CSV file."))
                return
        except OSError:
            self._sync_note(_("Could not read that CSV file."))
            return
        try:
            parsed = read_password_csv(text)
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        incoming = parsed.items
        if self.vault_key is None and not self._ensure_vault_key():
            self._sync_note(_("Nothing was imported. Unlock or create the vault to import a CSV."))
            return
        try:
            updated, report = merge_with_report(self.saved, incoming, conflict_suffix=" (imported)")
            splits = len(report.renamed) + len(parsed.renamed)
            self._backup_before("before-csv-import")
            self._commit_vault(updated)
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not save the imported passwords."))
            return
        self.saved = updated
        self.locked = False
        added = report.added
        self._refresh_saved_rows()
        self._refresh_dashboard()
        self.show_section("saved")
        if splits:
            note = ngettext(
                "Imported {added} new entry ({splits} renamed to avoid clashes).",
                "Imported {added} new entries ({splits} renamed to avoid clashes).",
                added,
            ).format(added=added, splits=splits)
        else:
            note = ngettext(
                "Imported {added} new entry from the CSV.", "Imported {added} new entries from the CSV.", added
            ).format(added=added)
        extra, details = import_details(report, parsed.skipped, parsed.renamed)
        if extra:
            note += " " + extra
        self._sync_note(note)
        self.manager_message.set_text(note)
        self.manager_message.show()
        self._show_import_report(_("Import passwords"), note, details)

    def _show_import_report(self, title: str, summary: str, details: list[str]):
        """List renamed entries and skipped rows. Nothing to list means no window."""
        if not details:
            return None
        gtk = self.gtk
        dialog = gtk.Dialog(title=title, transient_for=self.window, modal=False, destroy_with_parent=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Close"), gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        label = gtk.Label(label=summary, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(60)
        content.pack_start(label, False, False, 0)
        view = gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text("\n".join(details))
        set_accessible_name(view, _("Renamed entries and skipped rows"))
        scroller = gtk.ScrolledWindow()
        scroller.set_min_content_height(160)
        scroller.set_max_content_height(320)
        scroller.set_propagate_natural_height(True)
        scroller.add(view)
        content.pack_start(scroller, True, True, 0)
        dialog.connect("response", lambda widget, _response: widget.destroy())
        dialog.connect("destroy", lambda widget: self._forget_import_report(widget))
        self._close_import_report()
        self._import_report = dialog
        dialog.show_all()
        return dialog

    def _forget_import_report(self, dialog) -> None:
        if self._import_report is dialog:
            self._import_report = None

    def _close_import_report(self) -> None:
        """The report names entries, so it goes when the vault locks."""
        dialog = self._import_report
        self._import_report = None
        if dialog is not None:
            dialog.destroy()

    def on_export_csv(self, *_args) -> None:
        gtk = self.gtk
        if self.vault_key is None:
            if not self._ensure_vault_key():
                self._sync_note(_("Unlock the vault before exporting a CSV."))
                return
        if not self.saved:
            self._sync_note(_("There are no saved passwords to export."))
            return
        confirm = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.WARNING,
            buttons=gtk.ButtonsType.OK_CANCEL,
            text=_("Export passwords as plaintext CSV?"),
        )
        confirm.format_secondary_text(
            _("The CSV file is not encrypted. Anyone who can open that file can read every password. "
            "Delete it when you are done moving the entries.")
        )
        safe_check = gtk.CheckButton.new_with_label(_("Safe to open in a spreadsheet"))
        safe_note = gtk.Label(
            label=_("Puts ' before any cell that starts with = + - or @, so Excel or LibreOffice shows it instead of "
            "running it as a formula. Leave this off when importing into another password manager.")
        )
        safe_note.set_line_wrap(True)
        safe_note.set_max_width_chars(60)
        safe_note.set_xalign(0)
        safe_note.get_style_context().add_class("dim-label")
        message_area = confirm.get_message_area()
        message_area.pack_start(safe_check, False, False, 0)
        message_area.pack_start(safe_note, False, False, 0)
        safe_check.show()
        safe_note.show()
        answer = confirm.run()
        spreadsheet_safe = safe_check.get_active()
        confirm.destroy()
        if answer != gtk.ResponseType.OK:
            return
        dialog = gtk.FileChooserDialog(
            title=_("Export CSV"),
            transient_for=self.window,
            action=gtk.FileChooserAction.SAVE,
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Export"), gtk.ResponseType.OK)
        dialog.set_current_name("local-password.csv")
        dialog.set_do_overwrite_confirmation(True)
        filt = gtk.FileFilter()
        filt.set_name("CSV files")
        filt.add_pattern("*.csv")
        dialog.add_filter(filt)
        response = dialog.run()
        target = dialog.get_filename()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not target:
            return
        path = Path(target)
        if path.suffix.lower() != ".csv":
            path = path.with_suffix(".csv")
        try:
            text = format_password_csv(self.saved, spreadsheet_safe=spreadsheet_safe)
            write_private_export(path, text.encode("utf-8"))
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not write that CSV file."))
            return
        note = ngettext(
            "Exported {saved} entry to {name}.", "Exported {saved} entries to {name}.", len(self.saved)
        ).format(saved=len(self.saved), name=path.name)
        self._sync_note(note)

    def apply_dark(self) -> None:
        context = self.window.get_style_context()
        if self.dark:
            context.add_class("dark")
        else:
            context.remove_class("dark")
        self._style_theme_buttons()

    def _match_dialog(self, dialog) -> None:
        context = dialog.get_style_context()
        context.add_class("app")
        if self.dark:
            context.add_class("dark")
        self._track_activity(dialog)

    def _card(self):
        outer = self.gtk.Box(orientation=self.gtk.Orientation.VERTICAL)
        outer.get_style_context().add_class("card")
        outer.set_vexpand(True)
        inner = self.gtk.Box(orientation=self.gtk.Orientation.VERTICAL, spacing=12)
        for setter in (
            inner.set_margin_top,
            inner.set_margin_bottom,
            inner.set_margin_start,
            inner.set_margin_end,
        ):
            setter(18)
        outer.pack_start(inner, True, True, 0)
        return outer, inner

    def _scroll_page(self, page):
        """Wrap page content so short windows can scroll to the bottom."""
        gtk = self.gtk
        scroller = gtk.ScrolledWindow()
        scroller.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.set_hexpand(True)
        # Keep the scrollbar from covering labels on narrow widths.
        try:
            scroller.set_overlay_scrolling(True)
        except AttributeError:
            pass
        inner = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        scroller.add(inner)
        page.pack_start(scroller, True, True, 0)
        return inner

    def _brand_logo(self):
        gtk = self.gtk
        try:
            from gi.repository import GdkPixbuf
        except Exception:
            return None
        for path in _icon_candidates():
            if not path.is_file() or path.suffix.lower() != ".png":
                continue
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 28, 28, True)
            except Exception:
                continue
            return gtk.Image.new_from_pixbuf(pixbuf)
        return None

    def _build_dashboard(self, page) -> None:
        gtk = self.gtk
        eyebrow = gtk.Label(label=_("ON THIS COMPUTER"), xalign=0)
        eyebrow.get_style_context().add_class("eyebrow")
        page.pack_start(eyebrow, False, False, 0)

        self.dashboard_welcome = gtk.Label(label=_("Welcome to Local Password"), xalign=0)
        self.dashboard_welcome.get_style_context().add_class("section-title")
        page.pack_start(self.dashboard_welcome, False, False, 0)

        self.dashboard_lede = gtk.Label(
            label=(
                _("Generate a strong password, save it under a name, and keep the vault locked "
                "when you step away. Everything stays on this computer.")
            ),
            xalign=0,
        )
        self.dashboard_lede.set_line_wrap(True)
        self.dashboard_lede.get_style_context().add_class("lede")
        page.pack_start(self.dashboard_lede, False, False, 0)

        stats = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        stats.set_homogeneous(True)
        saved_card, saved_inner = self._card()
        saved_card.get_style_context().remove_class("card")
        saved_card.get_style_context().add_class("entry-card")
        self.dashboard_count = gtk.Label(label="0", xalign=0)
        self.dashboard_count.get_style_context().add_class("stat-value")
        saved_caption = gtk.Label(label=_("Saved passwords"), xalign=0)
        saved_caption.get_style_context().add_class("stat-label")
        saved_inner.pack_start(self.dashboard_count, False, False, 0)
        saved_inner.pack_start(saved_caption, False, False, 0)
        stats.pack_start(saved_card, True, True, 0)

        favorite_card, favorite_inner = self._card()
        favorite_card.get_style_context().remove_class("card")
        favorite_card.get_style_context().add_class("entry-card")
        self.dashboard_favorites = gtk.Label(label="0", xalign=0)
        self.dashboard_favorites.get_style_context().add_class("stat-value")
        favorite_caption = gtk.Label(label=_("Favorites"), xalign=0)
        favorite_caption.get_style_context().add_class("stat-label")
        favorite_inner.pack_start(self.dashboard_favorites, False, False, 0)
        favorite_inner.pack_start(favorite_caption, False, False, 0)
        stats.pack_start(favorite_card, True, True, 0)

        status_card, status_inner = self._card()
        status_card.get_style_context().remove_class("card")
        status_card.get_style_context().add_class("entry-card")
        self.dashboard_lock_value = gtk.Label(label=_("No vault"), xalign=0)
        self.dashboard_lock_value.get_style_context().add_class("stat-value")
        lock_caption = gtk.Label(label=_("Vault status"), xalign=0)
        lock_caption.get_style_context().add_class("stat-label")
        status_inner.pack_start(self.dashboard_lock_value, False, False, 0)
        status_inner.pack_start(lock_caption, False, False, 0)
        stats.pack_start(status_card, True, True, 0)
        self.dashboard_stats = stats
        page.pack_start(stats, False, False, 0)

        actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.dashboard_generate = gtk.Button(label=_("Generate password"))
        self.dashboard_generate.get_style_context().add_class("primary")
        self.dashboard_generate.connect("clicked", lambda *_: self.show_section("generate"))
        self.dashboard_add = gtk.Button(label=_("Add password"))
        self.dashboard_add.get_style_context().add_class("secondary")
        self.dashboard_add.connect("clicked", self.on_add_password)
        self.dashboard_open_saved = gtk.Button(label=_("Open Saved"))
        self.dashboard_open_saved.get_style_context().add_class("secondary")
        self.dashboard_open_saved.connect("clicked", lambda *_: self.show_section("saved"))
        actions.pack_start(self.dashboard_generate, False, False, 0)
        actions.pack_start(self.dashboard_add, False, False, 0)
        actions.pack_start(self.dashboard_open_saved, False, False, 0)
        self.dashboard_import = gtk.Button(label=_("Import passwords"))
        self.dashboard_import.get_style_context().add_class("secondary")
        self.dashboard_import.set_no_show_all(True)
        self.dashboard_import.connect("clicked", self.on_import_csv)
        actions.pack_start(self.dashboard_import, False, False, 0)
        page.pack_start(actions, False, False, 0)

        self.dashboard_recent_label = gtk.Label(label=_("Recently used"), xalign=0)
        self.dashboard_recent_label.get_style_context().add_class("eyebrow")
        page.pack_start(self.dashboard_recent_label, False, False, 0)
        self.dashboard_recent = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        page.pack_start(self.dashboard_recent, False, False, 0)
        self.dashboard_empty = gtk.Label(
            label=(
                _("No passwords are saved yet. Open Generate, create one, give it a name, "
                "then Save. A passphrase will lock the vault.")
            ),
            xalign=0,
        )
        self.dashboard_empty.set_line_wrap(True)
        self.dashboard_empty.get_style_context().add_class("hint")
        page.pack_start(self.dashboard_empty, False, False, 0)

    def _refresh_dashboard(self) -> None:
        gtk = self.gtk
        for child in list(self.dashboard_recent.get_children()):
            self.dashboard_recent.remove(child)
        if self.locked and self.vault_key is None:
            self.dashboard_welcome.set_text(_("Your vault is locked"))
            self.dashboard_lede.set_text(
                _("Unlock from the header. Generate still works while the vault stays locked.")
            )
            # One unlock path (header). Hide empty stats and the extra unlock CTA.
            self.dashboard_stats.hide()
            self.dashboard_open_saved.hide()
            self.dashboard_import.hide()
            self.dashboard_recent_label.hide()
            self.dashboard_empty.hide()
            self.dashboard_recent.hide()
            return
        self.dashboard_stats.show()
        self.dashboard_open_saved.show()
        active = active_saved_entries(self.saved)
        count = len(active)
        favorites = sum(1 for item in active if item.favorite)
        self.dashboard_count.set_text(str(count))
        self.dashboard_favorites.set_text(str(favorites))
        if count == 0:
            self.dashboard_welcome.set_text(_("Welcome to Local Password"))
            self.dashboard_lede.set_text(
                _("Generate a strong password, save it under a name, and keep the vault locked "
                "when you step away. Everything stays on this computer.")
            )
            self.dashboard_lock_value.set_text(_("No vault") if not vault_path().is_file() else _("Empty"))
            self.dashboard_empty.set_text(
                _("No passwords are saved yet. Generate one, Add password for an account "
                "you already have, or Import passwords from another password manager's CSV export. "
                "A passphrase will lock the vault.")
            )
            self.dashboard_empty.show()
            self.dashboard_import.show()
            self.dashboard_recent_label.hide()
            self.dashboard_recent.hide()
            return
        self.dashboard_import.hide()
        weak_count, reuse_count, stale_count, breached_count, attention_count = (
            password_health_summary(self.saved, breach_counts=self.breach_counts)
        )
        self.dashboard_welcome.set_text(_("Ready when you are"))
        if attention_count:
            parts = []
            if weak_count:
                parts.append(
                    ngettext("{weak_count} weak password", "{weak_count} weak passwords", weak_count).format(
                        weak_count=weak_count
                    )
                )
            if reuse_count:
                parts.append(
                    ngettext("{reuse_count} reused password", "{reuse_count} reused passwords", reuse_count).format(
                        reuse_count=reuse_count
                    )
                )
            if stale_count:
                parts.append(
                    ngettext("{stale_count} stale password", "{stale_count} stale passwords", stale_count).format(
                        stale_count=stale_count
                    )
                )
            if breached_count:
                parts.append(
                    _("{breached_count} found in known breaches").format(breached_count=breached_count)
                )
            detail = (
                _(" and ").join(parts)
                if parts
                else _("{attention_count} needing attention").format(attention_count=attention_count)
            )
            self.dashboard_lede.set_text(
                ngettext(
                    "Open Saved to review health. {detail} needs attention.",
                    "Open Saved to review health. {detail} need attention.",
                    attention_count,
                ).format(detail=detail)
            )
        else:
            self.dashboard_lede.set_text(
                _("Open Saved to copy a password or username, or Generate to make another. "
                "Saved passwords look strong, unique, and recently changed.")
            )
        self.dashboard_lock_value.set_text(_("Unlocked"))
        self.dashboard_empty.hide()
        self.dashboard_recent_label.show()
        self.dashboard_recent.show()
        if any(item.last_used for item in self.saved):
            self.dashboard_recent_label.set_text(_("Recently used"))
        else:
            self.dashboard_recent_label.set_text(_("Recently changed"))
        health = HealthIndex(self.saved, breach_counts=self.breach_counts)
        for item in recently_used_entries(self.saved, 5):
            row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
            row.get_style_context().add_class("entry-card")
            for setter in (
                row.set_margin_top,
                row.set_margin_bottom,
                row.set_margin_start,
                row.set_margin_end,
            ):
                setter(10)
            text = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
            text.set_hexpand(True)
            name = gtk.Label(label=item.name, xalign=0)
            name.get_style_context().add_class("saved-name")
            text.pack_start(name, False, False, 0)
            dates = entry_dates_label(item)
            if dates:
                when = gtk.Label(label=dates, xalign=0)
                when.get_style_context().add_class("hint")
                text.pack_start(when, False, False, 0)
            used = gtk.Label(label=last_used_label(item), xalign=0)
            used.get_style_context().add_class("hint")
            text.pack_start(used, False, False, 0)
            if health.breach_count(item) > 0:
                badge = gtk.Label(label=_("Breached"), xalign=1)
                badge.get_style_context().add_class("danger")
            elif health.is_weak(item):
                badge = gtk.Label(label=_("Weak"), xalign=1)
                badge.get_style_context().add_class("danger")
            elif health.reused_with(item):
                badge = gtk.Label(label=_("Reused"), xalign=1)
                badge.get_style_context().add_class("danger")
            elif health.is_stale(item):
                badge = gtk.Label(label=_("Stale"), xalign=1)
                badge.get_style_context().add_class("danger")
            else:
                badge = gtk.Label(label="••••••••", xalign=1)
                badge.get_style_context().add_class("hint")
            row.pack_start(text, True, True, 0)
            row.pack_start(badge, False, False, 0)
            self.dashboard_recent.pack_start(row, False, False, 0)
        self.dashboard_recent.show_all()

    def _build_controls(self, controls) -> None:
        gtk = self.gtk
        heading = gtk.Label(label=_("Generator options"), xalign=0)
        heading.get_style_context().add_class("card-title")
        controls.pack_start(heading, False, False, 0)
        mode_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        mode_row.set_homogeneous(True)
        self.mode_characters = gtk.Button(label=_("Characters"))
        self.mode_words = gtk.Button(label=_("Words"))
        for button in (self.mode_characters, self.mode_words):
            button.get_style_context().add_class("mode")
            mode_row.pack_start(button, True, True, 0)
        self.mode_characters.connect("clicked", lambda *_: self.set_mode("characters"))
        self.mode_words.connect("clicked", lambda *_: self.set_mode("passphrase"))
        controls.pack_start(mode_row, False, False, 0)

        self.character_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        controls.pack_start(self.character_box, False, False, 0)
        self.length = gtk.SpinButton.new_with_range(
            generator.MIN_PASSWORD_LENGTH, generator.MAX_PASSWORD_LENGTH, 1
        )
        self.length.set_value(16)
        self.length.set_numeric(True)
        self.character_box.pack_start(self._labeled(_("Password length"), self.length), False, False, 0)

        self.length_scale = gtk.Scale.new_with_range(
            gtk.Orientation.HORIZONTAL,
            generator.MIN_PASSWORD_LENGTH, generator.MAX_PASSWORD_LENGTH, 1,
        )
        self.length_scale.set_adjustment(self.length.get_adjustment())
        self.length_scale.set_draw_value(False)
        set_accessible_name(self.length_scale, _("Password length"))
        self.character_box.pack_start(self.length_scale, False, False, 0)
        self.uppercase = self._switch_row(self.character_box, _("Uppercase (A–Z)"), True)
        self.lowercase = self._switch_row(self.character_box, _("Lowercase (a–z)"), True)
        self.digits = self._switch_row(self.character_box, _("Numbers (0–9)"), True)
        self.symbols = self._switch_row(self.character_box, _("Symbols"), True)
        self.ambiguous = self._switch_row(
            self.character_box, _("Exclude ambiguous characters"), False
        )
        exclude_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
        exclude_label = gtk.Label(label=_("Also exclude"), xalign=0)
        self.exclude_entry = gtk.Entry()
        self.exclude_entry.set_placeholder_text(_("e.g. $!@"))
        self.exclude_entry.set_max_length(generator.MAX_EXCLUDE_LENGTH)
        label_control(exclude_label, self.exclude_entry)
        exclude_hint = gtk.Label(
            label=_("Characters a site rejects. Exclude ambiguous drops 0/O/1/l lookalikes."),
            xalign=0,
        )
        exclude_hint.set_line_wrap(True)
        exclude_hint.get_style_context().add_class("hint")
        exclude_box.pack_start(exclude_label, False, False, 0)
        exclude_box.pack_start(self.exclude_entry, False, False, 0)
        exclude_box.pack_start(exclude_hint, False, False, 0)
        self.character_box.pack_start(exclude_box, False, False, 0)

        self.word_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        self.word_box.set_no_show_all(True)
        controls.pack_start(self.word_box, False, False, 0)
        self.words = gtk.SpinButton.new_with_range(
            generator.MIN_WORD_COUNT, generator.MAX_WORD_COUNT, 1
        )
        self.words.set_value(generator.DEFAULT_WORD_COUNT)
        self.words.set_numeric(True)
        self.word_box.pack_start(self._labeled(_("Words"), self.words), False, False, 0)
        sep_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        sep_row.set_homogeneous(True)
        self.separator_buttons: dict[str, object] = {}
        for label, value in (
            (_("Space"), " "),
            (_("Hyphen"), "-"),
            (_("Underscore"), "_"),
            (_("Period"), "."),
        ):
            button = gtk.Button(label=label)
            button.get_style_context().add_class("mode")
            button.connect(
                "clicked",
                lambda *_args, chosen=value: self.set_separator(chosen),
            )
            sep_row.pack_start(button, True, True, 0)
            self.separator_buttons[value] = button
        self.separator = " "
        self.word_box.pack_start(sep_row, False, False, 0)
        self.capitalize = self._chip(_("Capitalize words"), False)
        self.capitalize.set_halign(gtk.Align.START)
        self.word_box.pack_start(self.capitalize, False, False, 0)
        word_hint = gtk.Label(
            label=_("Six words are about 78 bits; five stay under the strong line."),
            xalign=0,
        )
        word_hint.set_line_wrap(True)
        word_hint.get_style_context().add_class("hint")
        self.word_box.pack_start(word_hint, False, False, 0)
        self._style_separator_buttons()

        self.count = gtk.SpinButton.new_with_range(1, generator.MAX_PASSWORD_COUNT, 1)
        self.count.set_value(1)
        self.count.set_numeric(True)
        controls.pack_start(self._labeled(_("Number of passwords"), self.count), False, False, 0)

        self._style_mode_buttons()

    def _build_result(self, result) -> None:
        gtk = self.gtk
        heading = gtk.Label(label=_("Generated password"), xalign=0)
        heading.get_style_context().add_class("card-title")
        result.pack_start(heading, False, False, 0)
        head = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        self.strength = gtk.Label(label=_("Ready when you are"), xalign=0)
        self.strength.get_style_context().add_class("strength")
        self.strength.set_hexpand(True)
        self.bits = gtk.Label(label=_("Waiting to generate"), xalign=1)
        self.bits.get_style_context().add_class("bits")
        head.pack_start(self.strength, True, True, 0)
        head.pack_start(self.bits, False, False, 0)

        self.meter = gtk.ProgressBar()
        self.meter.set_fraction(0)
        set_accessible_name(self.meter, _("Strength meter"))
        caption = gtk.Label(
            label=_("Search-space estimate. Strong starts at about 75 bits."),
            xalign=0,
        )
        caption.set_line_wrap(True)
        caption.get_style_context().add_class("caption")

        self.note = gtk.Label(label="", xalign=0)
        self.note.set_line_wrap(True)
        self.note.get_style_context().add_class("danger")
        self.note.set_no_show_all(True)
        self.note.hide()
        result.pack_start(self.note, False, False, 0)

        self.buffer = gtk.TextBuffer()
        self.view = gtk.TextView.new_with_buffer(self.buffer)
        self.buffer.set_text(_("Your next password starts here."))
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
        self.view.set_left_margin(14)
        self.view.set_right_margin(14)
        self.view.set_top_margin(14)
        self.view.set_bottom_margin(14)
        self.view.get_style_context().add_class("slab")
        set_accessible_name(self.view, _("Generated password"))
        self.view.connect("realize", lambda *_: self.view.drag_source_unset())
        scroller = gtk.ScrolledWindow()
        scroller.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(120)
        scroller.set_max_content_height(200)
        scroller.set_vexpand(False)
        scroller.add(self.view)

        name_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
        name_label = gtk.Label(label=_("Name"), xalign=0)
        self.name_entry = gtk.Entry()
        self.name_entry.set_placeholder_text(_("Email, bank, router"))
        self.name_entry.set_max_length(MAX_NAME_LENGTH)
        label_control(name_label, self.name_entry)
        self.name_entry.connect("activate", self.on_save)
        name_box.pack_start(name_label, False, False, 0)
        name_box.pack_start(self.name_entry, False, False, 0)

        actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_homogeneous(True)
        self.reveal_button = gtk.Button(label=_("Show"))
        self.reveal_button.get_style_context().add_class("secondary")
        self.reveal_button.set_sensitive(False)
        self.reveal_button.connect("clicked", self.on_toggle_result_reveal)
        self.copy_button = gtk.Button(label=_("Copy"))
        self.copy_button.get_style_context().add_class("secondary")
        self.copy_button.set_sensitive(False)
        self.copy_button.connect("clicked", self.on_copy)
        self.regenerate_button = gtk.Button(label=_("Regenerate"))
        self.regenerate_button.get_style_context().add_class("secondary")
        self.regenerate_button.set_sensitive(False)
        self.regenerate_button.connect("clicked", self.on_regenerate)
        self.save_button = gtk.Button(label=_("Save to Vault"))
        self.save_button.get_style_context().add_class("secondary")
        self.save_button.set_sensitive(False)
        self.save_button.connect("clicked", self.on_save_to_vault)
        for button in (
            self.reveal_button,
            self.copy_button,
        ):
            actions.pack_start(button, True, True, 0)

        self.result_revealed = False
        self.single_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        self.single_box.set_vexpand(False)
        self.single_box.pack_start(scroller, False, False, 0)
        self.single_box.pack_start(head, False, False, 0)
        self.single_box.pack_start(self.meter, False, False, 0)
        self.single_box.pack_start(caption, False, False, 0)
        self.single_box.pack_start(actions, False, False, 0)

        result.pack_start(self.single_box, False, False, 0)

        self.batch_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        self.batch_scroll = gtk.ScrolledWindow()
        self.batch_scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        self.batch_scroll.set_vexpand(True)
        self.batch_scroll.set_min_content_height(220)
        self.batch_scroll.set_no_show_all(True)
        self.batch_scroll.hide()
        self.batch_scroll.add(self.batch_box)
        result.pack_start(self.batch_scroll, True, True, 0)
        self.generate_button = gtk.Button(label=_("Generate password"))
        self.generate_button.get_style_context().add_class("primary")
        self.generate_button.connect("clicked", self.on_generate)
        result.pack_start(self.generate_button, False, False, 0)
        result.pack_start(self.save_button, False, False, 0)
        self.batch: list[str] = []

        self.status = gtk.Label(
            label=_("Generate a password. Name it, then save it."),
            xalign=0,
        )
        self.status.set_line_wrap(True)
        self.status.get_style_context().add_class("hint")
        result.pack_start(self.status, False, False, 0)

    def _build_settings(self, page) -> None:
        gtk = self.gtk
        appearance = gtk.Label(label=_("APPEARANCE"), xalign=0)
        appearance.get_style_context().add_class("eyebrow")
        page.pack_start(appearance, False, False, 0)
        theme_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.theme_buttons: dict[str, object] = {}
        for mode, label in (
            (THEME_LIGHT, _("Light")),
            (THEME_DARK, _("Dark")),
            (THEME_SYSTEM, _("System")),
        ):
            button = gtk.Button(label=label)
            button.get_style_context().add_class("mode")
            button.connect("clicked", lambda *_args, chosen=mode: self.set_theme_mode(chosen))
            theme_row.pack_start(button, False, False, 0)
            self.theme_buttons[mode] = button
        # Keep a dark_button alias for older tests that flip Dark.
        self.dark_button = self.theme_buttons[THEME_DARK]
        page.pack_start(theme_row, False, False, 0)
        self._style_theme_buttons()

        security = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        security.get_style_context().add_class("settings-block")
        security_label = gtk.Label(label=_("SECURITY"), xalign=0)
        security_label.get_style_context().add_class("eyebrow")
        security.pack_start(security_label, False, False, 0)
        security_hint = gtk.Label(
            label=_("Clipboard clear is best-effort. Optional breach checks are in Vault."),
            xalign=0,
        )
        security_hint.set_line_wrap(True)
        security_hint.get_style_context().add_class("hint")
        security.pack_start(security_hint, False, False, 0)

        clear_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        clear_caption = gtk.Label(label=_("Clear clipboard"), xalign=0)
        clear_caption.set_hexpand(True)
        clear_row.pack_start(clear_caption, True, True, 0)
        self.clipboard_clear_combo = gtk.ComboBoxText()
        for seconds, label in CLIPBOARD_CLEAR_OPTIONS:
            self.clipboard_clear_combo.append(str(seconds), label)
        self.clipboard_clear_combo.set_active_id(str(self.preferences.clipboard_clear_seconds))
        self.clipboard_clear_combo.connect("changed", self._on_clipboard_clear_changed)
        label_control(clear_caption, self.clipboard_clear_combo)
        clear_row.pack_start(self.clipboard_clear_combo, False, False, 0)
        security.pack_start(clear_row, False, False, 0)

        lock_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        lock_caption = gtk.Label(label=_("Auto-lock"), xalign=0)
        lock_caption.set_hexpand(True)
        lock_row.pack_start(lock_caption, True, True, 0)
        self.auto_lock_combo = gtk.ComboBoxText()
        for seconds, label in AUTO_LOCK_OPTIONS:
            self.auto_lock_combo.append(str(seconds), label)
        self.auto_lock_combo.set_active_id(str(self.preferences.auto_lock_seconds))
        self.auto_lock_combo.connect("changed", self._on_auto_lock_changed)
        label_control(lock_caption, self.auto_lock_combo)
        lock_row.pack_start(self.auto_lock_combo, False, False, 0)
        security.pack_start(lock_row, False, False, 0)

        self.confirm_reveal_button = self._switch_row(
            security, _("Confirm before reveal"), self.preferences.confirm_before_reveal
        )
        self.confirm_reveal_button.connect("notify::active", lambda button, _: self._on_confirm_reveal_toggled(button))

        self.lock_on_open_button = self._switch_row(
            security, _("Lock on open"), self.preferences.lock_on_open
        )
        self.lock_on_open_button.connect("notify::active", lambda button, _: self._on_lock_on_open_toggled(button))

        self.lock_now_button = gtk.Button(label=_("Lock vault now"))
        self.lock_now_button.get_style_context().add_class("secondary")
        self.lock_now_button.set_halign(gtk.Align.START)
        self.lock_now_button.connect("clicked", self.on_lock_now)
        security.pack_start(self.lock_now_button, False, False, 0)

        self.change_passphrase_button = gtk.Button(label=_("Change passphrase"))
        self.change_passphrase_button.get_style_context().add_class("secondary")
        self.change_passphrase_button.set_halign(gtk.Align.START)
        self.change_passphrase_button.connect("clicked", self.on_change_passphrase)
        security.pack_start(self.change_passphrase_button, False, False, 0)
        page.pack_start(security, False, False, 0)

        files = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        files.get_style_context().add_class("settings-block")
        files_label = gtk.Label(label=_("VAULT FILE"), xalign=0)
        files_label.get_style_context().add_class("eyebrow")
        files.pack_start(files_label, False, False, 0)
        files_hint = gtk.Label(
            label=_("Vault exports stay encrypted. CSV export is plaintext — keep it private."),
            xalign=0,
        )
        files_hint.set_line_wrap(True)
        files_hint.get_style_context().add_class("hint")
        files.pack_start(files_hint, False, False, 0)
        file_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.export_button = gtk.Button(label=_("Export vault"))
        self.import_button = gtk.Button(label=_("Import vault"))
        for button in (self.export_button, self.import_button):
            button.get_style_context().add_class("secondary")
            file_row.pack_start(button, True, True, 0)
        self.export_button.connect("clicked", self.on_export_vault)
        self.import_button.connect("clicked", self.on_import_vault)
        files.pack_start(file_row, False, False, 0)
        backup_hint = gtk.Label(
            label=(
                _(
                    "An encrypted backup is kept each day you change the vault (last "
                    "{MAX_VAULT_BACKUPS}), and before each import, merge, or CSV import "
                    "(also the last {MAX_VAULT_BACKUPS})."
                ).format(MAX_VAULT_BACKUPS=MAX_VAULT_BACKUPS)
            ),
            xalign=0,
        )
        backup_hint.set_line_wrap(True)
        backup_hint.get_style_context().add_class("hint")
        files.pack_start(backup_hint, False, False, 0)
        self.restore_backup_button = gtk.Button(label=_("Restore backup"))
        self.restore_backup_button.get_style_context().add_class("secondary")
        self.restore_backup_button.set_halign(gtk.Align.START)
        self.restore_backup_button.connect("clicked", self.on_restore_backup)
        files.pack_start(self.restore_backup_button, False, False, 0)
        csv_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.import_csv_button = gtk.Button(label=_("Import CSV"))
        self.export_csv_button = gtk.Button(label=_("Export CSV"))
        for button in (self.import_csv_button, self.export_csv_button):
            button.get_style_context().add_class("secondary")
            csv_row.pack_start(button, True, True, 0)
        self.import_csv_button.connect("clicked", self.on_import_csv)
        self.export_csv_button.connect("clicked", self.on_export_csv)
        files.pack_start(csv_row, False, False, 0)
        page.pack_start(files, False, False, 0)

        transfer = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        transfer.get_style_context().add_class("settings-block")
        transfer_label = gtk.Label(label=_("VAULT TRANSFER"), xalign=0)
        transfer_label.get_style_context().add_class("eyebrow")
        transfer.pack_start(transfer_label, False, False, 0)
        sync_hint = gtk.Label(
            label=_("Moves the encrypted vault on the same Wi-Fi. The passphrase stays here."),
            xalign=0,
        )
        sync_hint.set_line_wrap(True)
        sync_hint.get_style_context().add_class("hint")
        transfer.pack_start(sync_hint, False, False, 0)
        sync_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.send_button = gtk.Button(label=_("Send vault"))
        self.receive_button = gtk.Button(label=_("Receive vault"))
        for button in (self.send_button, self.receive_button):
            button.get_style_context().add_class("secondary")
            sync_row.pack_start(button, True, True, 0)
        self.send_button.connect("clicked", self.on_send_vault)
        self.receive_button.connect("clicked", self.on_receive_vault)
        transfer.pack_start(sync_row, False, False, 0)
        self.sync_status = gtk.Label(label="", xalign=0)
        self.sync_status.set_line_wrap(True)
        self.sync_status.get_style_context().add_class("hint")
        transfer.pack_start(self.sync_status, False, False, 0)
        page.pack_start(transfer, False, False, 0)

        folder = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        folder.get_style_context().add_class("settings-block")
        folder_label = gtk.Label(label=_("SYNC FOLDER"), xalign=0)
        folder_label.get_style_context().add_class("eyebrow")
        folder.pack_start(folder_label, False, False, 0)
        folder_hint = gtk.Label(
            label=_(
                "Keeps your devices in step through a folder that Syncthing, Dropbox, iCloud Drive, "
                "or a similar app shares. Each device writes its own encrypted file there. "
                "The passphrase never leaves this computer."
            ),
            xalign=0,
        )
        folder_hint.set_line_wrap(True)
        folder_hint.get_style_context().add_class("hint")
        folder.pack_start(folder_hint, False, False, 0)
        self.folder_path_label = gtk.Label(label="", xalign=0)
        self.folder_path_label.set_line_wrap(True)
        self.folder_path_label.set_selectable(True)
        folder.pack_start(self.folder_path_label, False, False, 0)
        folder_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.choose_folder_button = gtk.Button(label=_("Choose sync folder"))
        self.sync_now_button = gtk.Button(label=_("Sync now"))
        self.stop_folder_button = gtk.Button(label=_("Turn off sync"))
        for button in (self.choose_folder_button, self.sync_now_button, self.stop_folder_button):
            button.get_style_context().add_class("secondary")
            folder_row.pack_start(button, True, True, 0)
        self.choose_folder_button.connect("clicked", self.on_choose_sync_folder)
        self.sync_now_button.connect("clicked", self.on_sync_now)
        self.stop_folder_button.connect("clicked", self.on_turn_off_folder_sync)
        folder.pack_start(folder_row, False, False, 0)
        self.join_device_button = gtk.Button(label=_("Use the other device's passphrase"))
        self.join_device_button.get_style_context().add_class("secondary")
        self.join_device_button.set_halign(gtk.Align.START)
        self.join_device_button.set_no_show_all(True)
        self.join_device_button.connect("clicked", self.on_join_other_device)
        folder.pack_start(self.join_device_button, False, False, 0)
        self.folder_status = gtk.Label(label="", xalign=0)
        self.folder_status.set_line_wrap(True)
        self.folder_status.get_style_context().add_class("hint")
        folder.pack_start(self.folder_status, False, False, 0)
        page.pack_start(folder, False, False, 0)

        updates = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        updates.get_style_context().add_class("settings-block")
        updates_label = gtk.Label(label=_("UPDATES"), xalign=0)
        updates_label.get_style_context().add_class("eyebrow")
        updates.pack_start(updates_label, False, False, 0)
        updates_hint = gtk.Label(
            label=_(
                "Asks GitHub for the newest release only when you press the button, or once a week "
                "if you turn that on. GitHub sees this computer's IP address. "
                "Nothing is downloaded or installed."
            ),
            xalign=0,
        )
        updates_hint.set_line_wrap(True)
        updates_hint.get_style_context().add_class("hint")
        updates.pack_start(updates_hint, False, False, 0)
        self.check_updates_button = gtk.Button(label=_("Check for updates"))
        self.check_updates_button.get_style_context().add_class("secondary")
        self.check_updates_button.set_halign(gtk.Align.START)
        self.check_updates_button.connect("clicked", self.on_check_for_updates)
        updates.pack_start(self.check_updates_button, False, False, 0)
        self.weekly_updates_switch = self._switch_row(
            updates, _("Check weekly"), self.preferences.check_updates_weekly
        )
        self.weekly_updates_switch.connect("notify::active", lambda button, _: self._on_weekly_updates_toggled(button))
        self.update_status = gtk.Label(label="", xalign=0)
        self.update_status.set_line_wrap(True)
        self.update_status.get_style_context().add_class("hint")
        updates.pack_start(self.update_status, False, False, 0)
        self.release_page_button = gtk.Button(label=_("Open release page"))
        self.release_page_button.get_style_context().add_class("secondary")
        self.release_page_button.set_halign(gtk.Align.START)
        self.release_page_button.set_tooltip_text(_("Opens the release on GitHub, in your browser"))
        self.release_page_button.set_no_show_all(True)
        self.release_page_button.hide()
        self.release_page_button.connect("clicked", self.on_open_release_page)
        updates.pack_start(self.release_page_button, False, False, 0)
        page.pack_start(updates, False, False, 0)

        diagnostics = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        diagnostics.get_style_context().add_class("settings-block")
        diagnostics_label = gtk.Label(label=_("DIAGNOSTICS"), xalign=0)
        diagnostics_label.get_style_context().add_class("eyebrow")
        diagnostics.pack_start(diagnostics_label, False, False, 0)
        diagnostics_hint = gtk.Label(
            label=_(
                "Off unless you turn it on. When on, an unexpected error records only where it happened "
                "in the app's code: the error type and the file, line, and function names. Never the "
                "error text, passwords, or vault contents. Nothing is sent; export the records yourself "
                "to attach them to a bug report. Turning this off deletes them."
            ),
            xalign=0,
        )
        diagnostics_hint.set_line_wrap(True)
        diagnostics_hint.get_style_context().add_class("hint")
        diagnostics.pack_start(diagnostics_hint, False, False, 0)
        self.crash_diagnostics_switch = self._switch_row(
            diagnostics, _("Record crash diagnostics"), self.preferences.crash_diagnostics
        )
        self.crash_diagnostics_switch.connect(
            "notify::active", lambda button, _: self._on_crash_diagnostics_toggled(button)
        )
        self.diagnostics_status = gtk.Label(label="", xalign=0)
        self.diagnostics_status.set_line_wrap(True)
        self.diagnostics_status.get_style_context().add_class("hint")
        diagnostics.pack_start(self.diagnostics_status, False, False, 0)
        self.export_diagnostics_button = gtk.Button(label=_("Export diagnostics"))
        self.export_diagnostics_button.get_style_context().add_class("secondary")
        self.export_diagnostics_button.set_halign(gtk.Align.START)
        self.export_diagnostics_button.connect("clicked", self.on_export_diagnostics)
        diagnostics.pack_start(self.export_diagnostics_button, False, False, 0)
        page.pack_start(diagnostics, False, False, 0)
        if not self.preferences.crash_diagnostics:
            self._delete_diagnostics()
        self._refresh_diagnostics()

        about = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        about.get_style_context().add_class("settings-block")
        about_label = gtk.Label(label=_("ABOUT"), xalign=0)
        about_label.get_style_context().add_class("eyebrow")
        about.pack_start(about_label, False, False, 0)
        about_title = gtk.Label(label=_("Local Password {APP_VERSION}").format(APP_VERSION=APP_VERSION), xalign=0)
        about_title.get_style_context().add_class("saved-name")
        about.pack_start(about_title, False, False, 0)
        about_body = gtk.Label(
            label=(
                _("A local password manager and generator for this computer. "
                "Passwords stay in an encrypted vault you unlock with a passphrase "
                "or recovery key. No account, analytics, or advertising telemetry.")
            ),
            xalign=0,
        )
        about_body.set_line_wrap(True)
        about_body.get_style_context().add_class("hint")
        about.pack_start(about_body, False, False, 0)
        about_privacy = gtk.Label(
            label=(
                _("Privacy: the vault stays on this device. Optional breach checks send "
                "only a short password-hash prefix to Have I Been Pwned — never the "
                "password or vault. Check for updates asks GitHub only for the newest version number. "
                "Full text: PRIVACY.md. Limits: SECURITY.md.")
            ),
            xalign=0,
        )
        about_privacy.set_line_wrap(True)
        about_privacy.get_style_context().add_class("hint")
        about.pack_start(about_privacy, False, False, 0)
        about_credit = gtk.Label(
            label=(
                _("Passphrases use the EFF large wordlist, created by Joseph Bonneau "
                "and the Electronic Frontier Foundation, under CC BY 3.0 US. "
                "The EFF does not endorse this project.")
            ),
            xalign=0,
        )
        about_credit.set_line_wrap(True)
        about_credit.get_style_context().add_class("hint")
        about.pack_start(about_credit, False, False, 0)
        about_support = gtk.Label(
            label=(
                _("Local Password is free for everyone, with no ads and no paid features. "
                "Donations pay for code signing and an independent security review. "
                "The button opens a web page in your browser; the app sends nothing.")
            ),
            xalign=0,
        )
        about_support.set_line_wrap(True)
        about_support.get_style_context().add_class("hint")
        about.pack_start(about_support, False, False, 0)
        self.support_button = gtk.Button(label=_("Support the project"))
        self.support_button.get_style_context().add_class("secondary")
        self.support_button.set_halign(gtk.Align.START)
        self.support_button.set_tooltip_text(_("Opens how to sponsor Local Password, in your browser"))
        self.support_button.connect("clicked", lambda _button: webbrowser.open(SUPPORT_URL))
        about.pack_start(self.support_button, False, False, 0)
        page.pack_start(about, False, False, 0)

    def _build_manager(self, page) -> None:
        gtk = self.gtk
        self.saved_heading = gtk.Label(label=_("Saved passwords"), xalign=0)
        self.saved_heading.get_style_context().add_class("section-title")
        page.pack_start(self.saved_heading, False, False, 0)
        saved_lede = gtk.Label(
            label=(
                _("Passwords stay masked until you show them. "
                "Flags mark weak, reused, stale, or breached ones.")
            ),
            xalign=0,
        )
        saved_lede.set_line_wrap(True)
        saved_lede.get_style_context().add_class("hint")
        page.pack_start(saved_lede, False, False, 0)

        saved_actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.add_password_button = gtk.Button(label=_("Add password"))
        self.add_password_button.get_style_context().add_class("secondary")
        self.add_password_button.connect("clicked", self.on_add_password)
        self.saved_generate_button = gtk.Button(label=_("Generate password"))
        self.saved_generate_button.get_style_context().add_class("primary")
        self.saved_generate_button.connect("clicked", lambda *_: self.show_section("generate"))
        self.check_breaches_button = gtk.Button(label=_("Check breaches"))
        self.check_breaches_button.get_style_context().add_class("secondary")
        self.check_breaches_button.connect("clicked", self.on_check_breaches)
        saved_actions.pack_start(self.saved_generate_button, False, False, 0)
        saved_actions.pack_start(self.add_password_button, False, False, 0)
        saved_actions.pack_start(self.check_breaches_button, False, False, 0)
        page.pack_start(saved_actions, False, False, 0)
        self.saved_actions_row = saved_actions

        self.vault_health = gtk.Label(xalign=0)
        self.vault_health.set_line_wrap(True)
        self.vault_health.get_style_context().add_class("health-summary")
        self.vault_health.set_no_show_all(True)
        page.pack_start(self.vault_health, False, False, 0)
        self.expanded_entries = set()
        self.find_entry = gtk.Entry()
        self.find_entry.set_placeholder_text(_("Search name, username, URL, notes, category"))
        self.find_entry.connect("changed", self._on_search_changed)
        set_accessible_name(self.find_entry, _("Search saved passwords"))
        page.pack_start(self.find_entry, False, False, 0)

        filter_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.needs_attention_only = self._chip(_("Needs attention"), False)
        self.needs_attention_only.connect("toggled", lambda *_args: self._refresh_saved_rows())
        filter_row.pack_start(self.needs_attention_only, False, False, 0)
        self.saved_view_combo = gtk.ComboBoxText()
        self.saved_view_combo.append("all", _("All"))
        self.saved_view_combo.append("favorites", _("Favorites"))
        self.saved_view_combo.append("archived", _("Archived"))
        self.saved_view_combo.set_active_id("all")
        set_accessible_name(self.saved_view_combo, _("Show"))
        self.saved_view_combo.connect("changed", lambda *_args: self._refresh_saved_rows())
        filter_row.pack_start(self.saved_view_combo, False, False, 0)
        self.category_combo = gtk.ComboBoxText()
        self.category_combo.append("all", _("All categories"))
        self.category_combo.set_active_id("all")
        set_accessible_name(self.category_combo, _("Category"))
        self._suppress_category_change = False
        self.category_combo.connect("changed", self._on_category_filter_changed)
        self.category_combo.set_hexpand(True)
        filter_row.pack_start(self.category_combo, True, True, 0)
        self.sort_combo = gtk.ComboBoxText()
        self.sort_combo.append(SAVED_SORT_NAME, _("Sort: Name"))
        self.sort_combo.append(SAVED_SORT_RECENT, _("Sort: Recent"))
        self.sort_combo.append(SAVED_SORT_CHANGED, _("Sort: Changed"))
        self.sort_combo.set_active_id(SAVED_SORT_NAME)
        set_accessible_name(self.sort_combo, _("Sort"))
        self.saved_sort_mode = SAVED_SORT_NAME
        self._suppress_sort_change = False
        self.sort_combo.connect("changed", self._on_sort_combo_changed)
        filter_row.pack_start(self.sort_combo, False, False, 0)
        page.pack_start(filter_row, False, False, 0)
        self.filter_row = filter_row
        # One filter strip now; keep sort_row for lock/refresh show-hide paths.
        self.sort_row = filter_row

        message_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.manager_message = gtk.Label(label="", xalign=0)
        self.manager_message.set_line_wrap(True)
        self.manager_message.set_hexpand(True)
        self.manager_message.get_style_context().add_class("hint")
        message_row.pack_start(self.manager_message, True, True, 0)
        self.clear_search_button = gtk.Button(label=_("Clear search"))
        self.clear_search_button.get_style_context().add_class("secondary")
        self.clear_search_button.set_no_show_all(True)
        self.clear_search_button.hide()
        self.clear_search_button.connect("clicked", self.on_clear_search)
        message_row.pack_start(self.clear_search_button, False, False, 0)
        self.undo_remove_button = gtk.Button(label=_("Undo"))
        self.undo_remove_button.get_style_context().add_class("secondary")
        self.undo_remove_button.set_no_show_all(True)
        self.undo_remove_button.hide()
        self.undo_remove_button.connect("clicked", self.on_undo_remove)
        message_row.pack_start(self.undo_remove_button, False, False, 0)
        page.pack_start(message_row, False, False, 0)

        self.import_panel = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        self.import_panel.set_no_show_all(True)
        import_button = gtk.Button(label=_("Import passwords"))
        import_button.get_style_context().add_class("primary")
        import_button.set_halign(gtk.Align.START)
        import_button.connect("clicked", self.on_import_csv)
        self.import_panel.pack_start(import_button, False, False, 0)
        self.import_panel.pack_start(self._csv_export_help(expanded=True), False, False, 0)
        for child in self.import_panel.get_children():
            child.show_all()
        page.pack_start(self.import_panel, False, False, 0)

        self.saved_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        self.saved_scroll = gtk.ScrolledWindow()
        self.saved_scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        self.saved_scroll.set_vexpand(True)
        self.saved_scroll.set_min_content_height(240)
        self.saved_scroll.add(self.saved_box)
        page.pack_start(self.saved_scroll, True, True, 0)

        self.lock_button = gtk.Button(label=_("Unlock"))
        self.lock_button.get_style_context().add_class("primary")
        self.lock_button.set_no_show_all(True)
        self.lock_button.hide()
        self.lock_button.connect("clicked", self.on_lock_toggle)
        page.pack_start(self.lock_button, False, False, 0)

        self.saved: list[SavedPassword] = []
        self.removed_entry: SavedPassword | None = None
        self.showing_saved = False
        self.save_ready = False
        self.locked = False
        self.vault_key = None
        self.section = "generate"
        self._prepare_saved()
        self.show_section("generate")

    def _labeled(self, caption: str, control):
        row = self.gtk.Box(orientation=self.gtk.Orientation.VERTICAL, spacing=4)
        line = self.gtk.Box(orientation=self.gtk.Orientation.HORIZONTAL, spacing=8)
        label = self.gtk.Label(label=caption, xalign=0)
        label.set_hexpand(True)
        label_control(label, control)
        line.pack_start(label, True, True, 0)
        line.pack_start(control, False, False, 0)
        row.pack_start(line, False, False, 0)
        return row

    def _switch_row(self, parent, label: str, active: bool):
        gtk = self.gtk
        row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        caption = gtk.Label(label=label, xalign=0)
        caption.set_line_wrap(True)
        caption.set_hexpand(True)
        switch = gtk.Switch()
        switch.set_active(active)
        switch.set_valign(gtk.Align.CENTER)
        switch.set_tooltip_text(label)
        label_control(caption, switch)
        row.pack_start(caption, True, True, 0)
        row.pack_end(switch, False, False, 0)
        parent.pack_start(row, False, False, 0)
        return switch

    def _chip(self, name: str, active: bool):
        button = self.gtk.ToggleButton(label=chip_label(name, active))
        button.set_active(active)
        button.get_style_context().add_class("chip")
        button.connect("toggled", lambda widget: self._paint_chip(widget, name))
        self._paint_chip(button, name)
        return button

    def _paint_chip(self, button, name: str) -> None:
        button.set_label(chip_label(name, button.get_active()))
        style = button.get_style_context()
        if button.get_active():
            style.add_class("on")
            style.remove_class("off")
        else:
            style.add_class("off")
            style.remove_class("on")

    def _style_mode_buttons(self) -> None:
        characters = self.mode == "characters"
        for button, selected in (
            (self.mode_characters, characters),
            (self.mode_words, not characters),
        ):
            set_accessible_name(button, button.get_label(), _("Selected") if selected else "")
            style = button.get_style_context()
            if selected:
                style.add_class("on")
                style.remove_class("off")
            else:
                style.add_class("off")
                style.remove_class("on")

    def set_separator(self, separator: str) -> None:
        self.separator = separator
        self._style_separator_buttons()

    def _style_separator_buttons(self) -> None:
        for value, button in self.separator_buttons.items():
            set_accessible_name(
                button, _("{label} separator").format(label=button.get_label()), _("Selected") if value == self.separator else ""
            )
            style = button.get_style_context()
            if value == self.separator:
                style.add_class("on")
                style.remove_class("off")
            else:
                style.add_class("off")
                style.remove_class("on")

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.apply_mode()

    def apply_mode(self) -> None:
        words = self.mode == "passphrase"
        self.character_box.set_visible(not words)
        if words:
            self.word_box.set_no_show_all(False)
            self.word_box.show_all()
            self._style_separator_buttons()
        else:
            self.word_box.hide()
        self._style_mode_buttons()

    def _generate_kwargs(self) -> dict:
        return {
            "mode": self.mode,
            "length": self.length.get_value_as_int(),
            "words": self.words.get_value_as_int(),
            "count": self.count.get_value_as_int(),
            "digits": self.digits.get_active(),
            "uppercase": self.uppercase.get_active(),
            "lowercase": self.lowercase.get_active(),
            "symbols": self.symbols.get_active(),
            "exclude_ambiguous": self.ambiguous.get_active(),
            "exclude": self.exclude_entry.get_text(),
            "separator": self.separator,
            "capitalize": self.capitalize.get_active(),
        }

    def _paint_strength(self, label: str) -> None:
        strength_style = self.strength.get_style_context()
        for name in ("very-weak", "weak", "fair", "strong", "very-strong"):
            strength_style.remove_class(name)
        key = label.casefold().replace(" ", "-")
        strength_style.add_class(key)
        meter_style = self.meter.get_style_context()
        if label in ("Strong", "Very strong"):
            meter_style.remove_class("weak")
        else:
            meter_style.add_class("weak")

    def show_section(self, section: str) -> None:
        """Show Dashboard, Generate, Saved, or Settings. Hidden pages stay hidden after show_all."""
        self._note_activity()
        if section == "create":
            section = "generate"
        if section not in ("dashboard", "generate", "saved", "settings"):
            section = "dashboard"
        self.section = section
        views = {
            "dashboard": self.dashboard_view,
            "generate": self.create_view,
            "saved": self.saved_view,
            "settings": self.settings_view,
        }
        titles = {
            "dashboard": _("Dashboard"),
            "generate": _("Create"),
            "saved": _("Vault"),
            "settings": _("Settings"),
        }
        for name, view in views.items():
            if name == section:
                view.set_no_show_all(False)
                view.show_all()
            else:
                view.set_no_show_all(True)
                view.hide()
        self.page_title.set_text(titles[section])
        self.page_subtitle.set_text({
            "generate": _("Make a password. Save it when you’re ready."),
            "saved": _("Your saved passwords and account details."),
            "settings": _("Make Local Password work for you."),
            "dashboard": _("Your vault on this computer."),
        }[section])
        if section == "saved":
            self._refresh_saved_rows()
            self._update_lock_button()
        elif section == "generate":
            self.apply_mode()
        elif section == "dashboard":
            self._refresh_dashboard()
            self._update_lock_button()
        elif section == "settings":
            self._refresh_diagnostics()
        for button, name in (
            (self.dashboard_tab, "dashboard"),
            (self.create_tab, "generate"),
            (self.saved_tab, "saved"),
            (self.settings_tab, "settings"),
        ):
            style = button.get_style_context()
            if name == section:
                style.add_class("on")
                style.remove_class("off")
            else:
                style.add_class("off")
                style.remove_class("on")

    def set_note(self, text: str) -> None:
        self.note.set_text(text)
        if text:
            self.note.show()
        else:
            self.note.hide()

    def on_generate(self, _button) -> None:
        try:
            result = generate(**self._generate_kwargs())
        except ValueError as exc:
            self.set_note(str(exc))
            return
        self._apply_generated(result)

    def on_regenerate(self, *_args) -> None:
        if not self.current:
            return
        kwargs = self._generate_kwargs()
        kwargs["count"] = 1
        try:
            result = generate(**kwargs)
        except ValueError as exc:
            self.set_note(str(exc))
            return
        if len(self.batch) > 1:
            # Keep the batch list; replace only when single result is showing.
            pass
        self._apply_generated(result)

    def _apply_generated(self, result: Generated) -> None:
        passwords = [line for line in result.text.splitlines() if line]
        self.batch = passwords
        self.generate_button.set_label(_("Generate another") if len(passwords) == 1 else _("Generate passwords"))
        self.save_button.set_no_show_all(len(passwords) > 1)
        self.save_button.set_visible(len(passwords) == 1)
        self.current = result.text
        self.showing_saved = False
        self.save_ready = True
        self.result_revealed = False
        self._refresh_result_display()
        if len(passwords) > 1:
            self._show_batch(passwords)
        else:
            self._show_single()
        self.strength.set_text(tier_label(result.label))
        self._paint_strength(result.label)
        self.bits.set_text(result.bits_label)
        self.meter.set_fraction(result.fraction)
        self.set_note(result.note)
        self.copy_button.set_sensitive(True)
        self.save_button.set_sensitive(True)
        self.reveal_button.set_sensitive(True)
        self.regenerate_button.set_sensitive(True)
        if len(passwords) > 1:
            self.status.set_text(_("Name the ones you want to keep. The rest are gone when you close."))
        else:
            self.status.set_text(_("Name it, then save it. Otherwise it is gone when you close."))

    def _masked_text(self, text: str) -> str:
        return "\n".join("•" * max(len(line), 8) for line in text.splitlines())

    def _refresh_result_display(self) -> None:
        if not self.current:
            self.buffer.set_text("")
            self.reveal_button.set_label(_("Hide"))
            return
        if self.result_revealed:
            self.buffer.set_text(self.current)
            self.reveal_button.set_label(_("Hide"))
        else:
            self.buffer.set_text(self._masked_text(self.current))
            self.reveal_button.set_label(_("Show"))

    def on_toggle_result_reveal(self, *_args) -> None:
        if not self.current:
            return
        self.result_revealed = not self.result_revealed
        self._refresh_result_display()

    def _show_single(self) -> None:
        self.batch_scroll.hide()
        self.batch_scroll.set_no_show_all(True)
        self.single_box.set_no_show_all(False)
        self.single_box.show_all()

    def _show_batch(self, passwords: list[str]) -> None:
        for child in list(self.batch_box.get_children()):
            self.batch_box.remove(child)
        for index, password in enumerate(passwords):
            self.batch_box.pack_start(self._batch_row(index, password), False, False, 0)
        self.single_box.hide()
        self.single_box.set_no_show_all(True)
        self.batch_scroll.set_no_show_all(False)
        self.batch_scroll.show_all()

    def _batch_row(self, index: int, password: str):
        gtk = self.gtk
        row = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        row.get_style_context().add_class("entry-card")
        for setter in (
            row.set_margin_top,
            row.set_margin_bottom,
            row.set_margin_start,
            row.set_margin_end,
        ):
            setter(10)
        state = {"revealed": False, "password": password}
        secret = gtk.Label(label=self._masked_text(password), xalign=0)
        secret.set_line_wrap(True)
        secret.set_selectable(False)
        secret.set_max_width_chars(42)
        secret.get_style_context().add_class("saved-name")
        bits = entry_strength_bits(password)
        tier = generator.strength_tier(bits)
        strength = gtk.Label(label=_("{tier} · about {bits} bits").format(tier=tier_label(tier), bits=round(bits)), xalign=0)
        strength.get_style_context().add_class("strength")
        key = tier.casefold().replace(" ", "-")
        strength.get_style_context().add_class(key)
        name = gtk.Entry()
        name.set_placeholder_text(_("Name this one"))
        name.set_max_length(MAX_NAME_LENGTH)
        set_accessible_name(name, _("Name this one"))
        note = gtk.Label(label="", xalign=0)
        note.set_line_wrap(True)
        note.get_style_context().add_class("hint")
        actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)

        def current_password() -> str:
            return state["password"]

        def paint_strength() -> None:
            value = entry_strength_bits(state["password"])
            label = generator.strength_tier(value)
            strength.set_text(_("{label} · about {value} bits").format(label=tier_label(label), value=round(value)))
            style = strength.get_style_context()
            for old in (
                "very-weak",
                "weak",
                "fair",
                "strong",
                "very-strong",
            ):
                style.remove_class(old)
            style.add_class(label.casefold().replace(" ", "-"))

        def paint_secret() -> None:
            if state["revealed"]:
                secret.set_text(state["password"])
                secret.set_selectable(True)
                show.set_label(_("Hide"))
            else:
                secret.set_text(self._masked_text(state["password"]))
                secret.set_selectable(False)
                show.set_label(_("Show"))

        def toggle_show(*_args) -> None:
            state["revealed"] = not state["revealed"]
            paint_secret()

        def regenerate_one(*_args) -> None:
            kwargs = self._generate_kwargs()
            kwargs["count"] = 1
            try:
                result = generate(**kwargs)
            except ValueError as exc:
                note.set_text(str(exc))
                return
            fresh = result.text.splitlines()[0] if result.text else ""
            if not fresh:
                return
            state["password"] = fresh
            self.batch[index] = fresh
            self.current = "\n".join(self.batch)
            paint_secret()
            paint_strength()
            note.set_text(_("Regenerated."))
            self.status.set_text(_("Regenerated one password. Name and save the ones you want."))

        show = gtk.Button(label=_("Show"))
        show.get_style_context().add_class("secondary")
        show.connect("clicked", toggle_show)
        copy = gtk.Button(label=_("Copy"))
        copy.get_style_context().add_class("primary")
        copy.connect("clicked", lambda *_args: self.on_copy_text(current_password()))
        again = gtk.Button(label=_("Regenerate"))
        again.get_style_context().add_class("secondary")
        again.connect("clicked", regenerate_one)
        save = gtk.Button(label=_("Save"))
        save.get_style_context().add_class("secondary")
        save.connect(
            "clicked",
            lambda *_args: self.on_save_one(current_password(), name, note),
        )
        name.connect(
            "activate",
            lambda *_args: self.on_save_one(current_password(), name, note),
        )
        for button in (show, copy, again, save):
            actions.pack_start(button, True, True, 0)
        row.pack_start(secret, False, False, 0)
        row.pack_start(strength, False, False, 0)
        row.pack_start(name, False, False, 0)
        row.pack_start(actions, False, False, 0)
        row.pack_start(note, False, False, 0)
        return row

    def on_save_one(self, password: str, name_entry, row_status) -> None:
        """Save one generated password. The others stay unsaved."""
        try:
            label = clean_name(name_entry.get_text())
        except ValueError as exc:
            row_status.set_text(str(exc))
            self.status.set_text(str(exc))
            return
        if not self._ensure_vault_key():
            return
        try:
            updated = self._prepare_new_save(label, [password])
            if updated is None:
                return
            self._commit_vault(updated)
        except ValueError as exc:
            self._show_save_error(str(exc))
            row_status.set_text(str(exc))
            self.status.set_text(str(exc))
            return
        except OSError:
            row_status.set_text(_("Could not save the password."))
            self.status.set_text(_("Could not save the password."))
            return
        self.saved = updated
        self.locked = False
        self._update_lock_button()
        row_status.set_text(_("Saved as {label}.").format(label=label))
        self.status.set_text(_("Saved as {label}. The others stay unsaved until you save them.").format(label=label))

    def on_copy(self, _button) -> None:
        if not self.current:
            return
        self.on_copy_text(self.current)

    def _prepare_saved(self) -> None:
        """Leave saved passwords hidden until the passphrase unlocks them."""
        self.vault_key = None
        self.saved = []
        self.showing_saved = False
        self.locked = False
        vault = vault_path()
        plain = saved_passwords_path()
        try:
            if vault.is_symlink() or (plain.is_symlink() and not vault.exists()):
                raise ValueError(_("The saved password file is a symbolic link."))
            if vault.exists() or (plain.exists() and plain.is_file()):
                self.locked = True
                self.status.set_text(_("Saved passwords are locked."))
        except ValueError as exc:
            self.locked = True
            self.status.set_text(str(exc))
        self._refresh_saved_rows()
        self._update_lock_button()

    def _on_category_filter_changed(self, *_args) -> None:
        if self._suppress_category_change:
            return
        self._refresh_saved_rows()

    def _on_sort_combo_changed(self, *_args) -> None:
        if self._suppress_sort_change:
            return
        active = self.sort_combo.get_active_id()
        if active is None or active not in SAVED_SORT_MODES:
            return
        self.saved_sort_mode = active
        self._refresh_saved_rows()

    def _refresh_category_filter(self) -> None:
        current = self.category_combo.get_active_id() or "all"
        categories = sorted(
            {item.category for item in self.saved if item.category},
            key=str.casefold,
        )
        self._suppress_category_change = True
        try:
            self.category_combo.remove_all()
            self.category_combo.append("all", _("All categories"))
            for category in categories:
                self.category_combo.append(category, category)
            if current != "all" and current in categories:
                self.category_combo.set_active_id(current)
            else:
                self.category_combo.set_active_id("all")
        finally:
            self._suppress_category_change = False

    def _refresh_saved_rows(self) -> None:
        self._cancel_pending_search()
        for child in list(self.saved_box.get_children()):
            self.saved_box.remove(child)
        self._saved_more = []
        query = self.find_entry.get_text()
        self.vault_health.hide()
        self.import_panel.hide()
        if self.locked and self.vault_key is None:
            self.expanded_entries.clear()
            self._saved_view_key = None
            self._saved_row_limit = SAVED_PAGE_SIZE
            self.find_entry.hide()
            self.filter_row.hide()
            self.sort_row.hide()
            self.saved_actions_row.hide()
            self.saved_scroll.hide()
            self._hide_clear_search()
            self.saved_heading.set_text(_("Saved"))
            self.saved_heading.show()
            self.manager_message.set_text(
                _("Saved passwords are locked. The passphrase or the recovery key opens all of them. ")
                + PASSPHRASE_LOSS_WARNING
            )
            self.manager_message.show()
            return
        self.find_entry.show()
        self.filter_row.show()
        self.sort_row.show()
        self.saved_actions_row.show()
        if not self.saved:
            self.saved_scroll.hide()
            self._hide_clear_search()
            self.saved_heading.set_text(_("Saved"))
            self.saved_heading.show()
            self.manager_message.set_text(
                _("Nothing saved yet. Generate a password, Add password for an account you already use, "
                "or import the CSV export from another password manager.")
            )
            self.manager_message.show()
            self.import_panel.show()
            return
        self._refresh_category_filter()
        category = self.category_combo.get_active_id() or "all"
        view = self.saved_view_combo.get_active_id() or "all"
        favorites_only = view == "favorites"
        archived_only = view == "archived"
        attention_only = self.needs_attention_only.get_active()
        view_key = (query, category, view, attention_only, self.saved_sort_mode)
        if view_key != self._saved_view_key:
            self._saved_view_key = view_key
            self._saved_row_limit = SAVED_PAGE_SIZE
        pool = [item for item in self.saved if item.archived] if archived_only else active_saved_entries(self.saved)
        pool_health = HealthIndex(pool, breach_counts=self.breach_counts)
        matches = [
            item
            for item in pool
            if entry_matches(item, query)
            and (not favorites_only or item.favorite)
            and (not attention_only or pool_health.needs_attention(item))
            and (category == "all" or item.category == category)
        ]
        matches = sorted_saved_entries(
            matches,
            self.saved_sort_mode,
            all_items=pool,
            health=pool_health,
        )
        active = active_saved_entries(self.saved)
        archived_count = len(self.saved) - len(active)
        weak_count, reuse_count, stale_count, breached_count, _attention = password_health_summary(
            self.saved, breach_counts=self.breach_counts
        )
        self.vault_health.set_text(
            _(
                "Password health · {weak_count} potentially weak · {reuse_count} reuse "
                "groups · {stale_count} older entries\nLocal estimates, not a breach "
                "check. Reuse means identical passwords. Older means unchanged for 180 "
                "days; age alone does not mean unsafe."
            ).format(weak_count=weak_count, reuse_count=reuse_count, stale_count=stale_count)
        )
        self.vault_health.show()
        if archived_only:
            count = archived_count
            heading = ngettext("{count} archived", "{count} archived", count).format(count=count)
        else:
            count = len(active)
            heading = ngettext("{count} saved", "{count} saved", count).format(count=count)
            if weak_count:
                heading += _(" · {weak_count} weak").format(weak_count=weak_count)
            if reuse_count:
                heading += _(" · {reuse_count} reused").format(reuse_count=reuse_count)
            if stale_count:
                heading += _(" · {stale_count} stale").format(stale_count=stale_count)
            if breached_count:
                heading += _(" · {breached_count} breached").format(breached_count=breached_count)
            if archived_count:
                heading += _(" · {archived_count} archived").format(archived_count=archived_count)
        self.saved_heading.set_text(heading)
        self.saved_heading.show()
        if not matches:
            self.saved_scroll.hide()
            if archived_only:
                self.manager_message.set_text(_("No archived password matches that search."))
            elif attention_only:
                self.manager_message.set_text(_("No saved password needs attention for that filter."))
            else:
                self.manager_message.set_text(_("No saved password matches that search."))
            self.manager_message.show()
            if query.strip():
                self._show_clear_search()
            else:
                self._hide_clear_search()
            return
        self.manager_message.set_text("")
        self.manager_message.hide()
        self._hide_clear_search()
        self.saved_scroll.show()
        shown = matches[: self._saved_row_limit]
        self._saved_more = matches[self._saved_row_limit :]
        for item in shown:
            self.saved_box.pack_start(self._saved_row(item), False, False, 0)
        self._pack_show_more_button()
        self.saved_box.show_all()

    def _pack_show_more_button(self) -> None:
        if not self._saved_more:
            return
        gtk = self.gtk
        count = min(SAVED_PAGE_SIZE, len(self._saved_more))
        button = gtk.Button(label=_("Show {count} more ({saved_more} not shown)").format(count=count, saved_more=len(self._saved_more)))
        button.get_style_context().add_class("secondary")
        button.set_halign(gtk.Align.CENTER)
        button.connect("clicked", self.on_show_more_saved)
        self.saved_box.pack_start(button, False, False, 0)

    def on_show_more_saved(self, button) -> None:
        self.saved_box.remove(button)
        page, self._saved_more = self._saved_more[:SAVED_PAGE_SIZE], self._saved_more[SAVED_PAGE_SIZE:]
        self._saved_row_limit += len(page)
        for item in page:
            self.saved_box.pack_start(self._saved_row(item), False, False, 0)
        self._pack_show_more_button()
        self.saved_box.show_all()

    def _menu_action(self, menu, label: str, callback) -> None:
        item = self.gtk.MenuItem(label=label)
        item.connect("activate", callback)
        menu.append(item)

    def _saved_row_more_menu(self, item: SavedPassword):
        gtk = self.gtk
        menu = gtk.Menu()
        login_text = login_copy_text(item)
        if login_text:
            self._menu_action(
                menu,
                _("Copy login"),
                lambda *_args, entry=item, text=login_text: self.on_copy_saved_secret(
                    entry, text
                ),
            )
            self._menu_action(
                menu,
                _("Copy username"),
                lambda *_args, entry=item: self.on_copy_saved_secret(entry, entry.username),
            )
        for label, value in optional_copy_fields(item):
            self._menu_action(
                menu,
                label,
                lambda *_args, entry=item, text=value: self.on_copy_saved_secret(entry, text),
            )
            if label == "Copy URL" and browseable_url(item.url):
                self._menu_action(
                    menu,
                    _("Open URL"),
                    lambda *_args, entry=item: self.on_open_url(entry),
                )
        self._menu_action(
            menu,
            _("Check breach"),
            lambda *_args, entry=item: self.on_check_breach_one(entry),
        )
        if item.history:
            self._menu_action(
                menu,
                _("Previous ({history})").format(history=len(item.history)),
                lambda *_args, entry=item: self.on_previous_passwords(entry),
            )
        self._menu_action(
            menu,
            _("Unfavorite") if item.favorite else _("Favorite"),
            lambda *_args, entry=item: self.on_toggle_favorite(entry),
        )
        self._menu_action(
            menu,
            _("Unarchive") if item.archived else _("Archive"),
            lambda *_args, entry=item: self.on_toggle_archived(entry),
        )
        self._menu_action(
            menu,
            _("Duplicate"),
            lambda *_args, entry=item: self.on_duplicate_entry(entry),
        )
        self._menu_action(
            menu,
            _("Rename"),
            lambda *_args, entry=item: self.on_rename_entry(entry),
        )
        self._menu_action(
            menu,
            _("Category"),
            lambda *_args, entry=item: self.on_set_category(entry),
        )
        self._menu_action(
            menu,
            _("Username"),
            lambda *_args, entry=item: self.on_set_username(entry),
        )
        self._menu_action(
            menu,
            _("URL"),
            lambda *_args, entry=item: self.on_set_url(entry),
        )
        self._menu_action(
            menu,
            _("Notes"),
            lambda *_args, entry=item: self.on_set_notes(entry),
        )
        self._menu_action(
            menu,
            _("Edit"),
            lambda *_args, entry=item: self.on_edit_entry(entry),
        )
        self._menu_action(
            menu,
            _("Remove"),
            lambda *_args, label=item.name: self.on_remove(label),
        )
        menu.show_all()
        return menu

    def _saved_row(self, item: SavedPassword):
        gtk = self.gtk
        shell = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        shell.get_style_context().add_class("entry-card")
        shell.set_border_width(12)
        header = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        name = gtk.Label(label=item.name, xalign=0)
        name.get_style_context().add_class("saved-name")
        name.set_hexpand(True)
        header.pack_start(name, True, True, 0)
        favorite = gtk.Button(label="★" if item.favorite else "☆")
        favorite.get_style_context().add_class("secondary")
        favorite.set_tooltip_text(_("Remove favorite") if item.favorite else _("Add favorite"))
        set_accessible_name(
            favorite,
            _("Remove {name} from favorites").format(name=item.name) if item.favorite else _("Add {name} to favorites").format(name=item.name),
        )
        favorite.connect("clicked", lambda *_: self.on_toggle_favorite(item))
        header.pack_end(favorite, False, False, 0)
        shell.pack_start(header, False, False, 0)
        detail = gtk.Expander(label=_("View details"))
        set_accessible_name(detail, _("View details for {name}").format(name=item.name))

        def fill_details() -> None:
            if detail.get_child() is None:
                body = self._saved_detail_row(item)
                detail.add(body)
                body.show_all()

        if item.name in self.expanded_entries:
            fill_details()
            detail.set_expanded(True)

        def remember_expansion(widget, _param):
            if widget.get_expanded():
                fill_details()
                self.expanded_entries.add(item.name)
            else:
                self.expanded_entries.discard(item.name)
                if item.name in self.revealed_names:
                    self.revealed_names.discard(item.name)
                    self._refresh_saved_rows()
        detail.connect("notify::expanded", remember_expansion)
        shell.pack_start(detail, False, False, 0)
        return shell

    def _saved_detail_row(self, item: SavedPassword):
        gtk = self.gtk
        shell = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=0)
        shell.get_style_context().add_class("entry-card")
        row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        for setter in (
            row.set_margin_top,
            row.set_margin_bottom,
            row.set_margin_start,
            row.set_margin_end,
        ):
            setter(10)
        text = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
        title = item.name
        if item.favorite:
            title = f"★ {title}"
        if item.archived:
            title = _("{title} (archived)").format(title=title)
        name = gtk.Label(label=title, xalign=0)
        name.set_halign(gtk.Align.START)
        name.get_style_context().add_class("saved-name")
        if item.favorite:
            set_accessible_name(name, _("Favorite: {value}").format(value=title[2:]))
        meta_bits = [part for part in (item.username, item.category, item.url) if part]
        text.pack_start(name, False, False, 0)
        if meta_bits:
            meta = gtk.Label(label=" · ".join(meta_bits), xalign=0)
            meta.set_line_wrap(True)
            meta.set_halign(gtk.Align.START)
            meta.get_style_context().add_class("hint")
            text.pack_start(meta, False, False, 0)
        dates = entry_dates_label(item)
        if dates:
            when = gtk.Label(label=dates, xalign=0)
            when.set_halign(gtk.Align.START)
            when.get_style_context().add_class("hint")
            text.pack_start(when, False, False, 0)
        used = gtk.Label(label=last_used_label(item), xalign=0)
        used.set_halign(gtk.Align.START)
        used.get_style_context().add_class("hint")
        text.pack_start(used, False, False, 0)
        health = HealthIndex(self.saved, breach_counts=self.breach_counts)
        for warning in (
            breach_warning_for(health.breach_count(item)),
            strength_warning_for(item),
            health.reuse_warning(item),
            stale_warning_for(item, today=health.today),
        ):
            if not warning:
                continue
            warn = gtk.Label(label=warning, xalign=0)
            warn.set_line_wrap(True)
            warn.set_halign(gtk.Align.START)
            warn.get_style_context().add_class("danger")
            text.pack_start(warn, False, False, 0)
        shown = item.name in self.revealed_names
        secret = gtk.Label(label=item.password if shown else "••••••••••••", xalign=0)
        secret.set_line_wrap(True)
        secret.set_selectable(shown)
        secret.set_halign(gtk.Align.START)
        secret.get_style_context().add_class("hint")
        if not shown:
            set_accessible_name(secret, _("Password hidden"))
        text.pack_start(secret, False, False, 0)
        if item.notes.strip():
            notes = gtk.Label(label=item.notes, xalign=0)
            notes.set_line_wrap(True)
            notes.set_halign(gtk.Align.START)
            notes.get_style_context().add_class("hint")
            text.pack_start(notes, False, False, 0)
        otp = entry_totp(item.extras)
        if otp is None and entry_totp_text(item):
            unreadable = gtk.Label(
                label=_("The two-factor key could not be read. Use Edit to fix or clear it."), xalign=0
            )
            unreadable.set_line_wrap(True)
            unreadable.set_halign(gtk.Align.START)
            unreadable.get_style_context().add_class("danger")
            text.pack_start(unreadable, False, False, 0)
        text.set_hexpand(True)
        actions = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        show = gtk.Button(label=_("Hide") if shown else _("Show"))
        show.get_style_context().add_class("secondary")
        show.connect("clicked", lambda *_args, label=item.name: self.on_toggle_reveal(label))
        copy = gtk.Button(label=_("Copy password"))
        copy.get_style_context().add_class("primary")
        copy.connect(
            "clicked",
            lambda *_args, entry=item: self.on_copy_saved_secret(entry, entry.password),
        )
        replace_btn = gtk.Button(label=_("Replace"))
        if health.needs_attention(item):
            replace_btn.get_style_context().add_class("primary")
            copy.get_style_context().remove_class("primary")
            copy.get_style_context().add_class("secondary")
        else:
            replace_btn.get_style_context().add_class("secondary")
        replace_btn.connect("clicked", lambda *_args, entry=item: self.on_replace_password(entry))
        edit = gtk.Button(label=_("Edit"))
        edit.get_style_context().add_class("secondary")
        edit.connect("clicked", lambda *_args, entry=item: self.on_edit_entry(entry))
        more = gtk.MenuButton(label=_("Manage"))
        more.get_style_context().add_class("secondary")
        more.set_popup(self._saved_row_more_menu(item))
        for button, spoken in (
            (
                show,
                (_("Hide password for {name}") if shown else _("Show password for {name}")).format(name=item.name),
            ),
            (copy, _("Copy password for {name}").format(name=item.name)),
            (replace_btn, _("Replace password for {name}").format(name=item.name)),
            (edit, _("Edit {name}").format(name=item.name)),
            (more, _("Manage {name}").format(name=item.name)),
        ):
            set_accessible_name(button, spoken)
        actions.pack_start(show, False, False, 0)
        actions.pack_start(copy, False, False, 0)
        if otp is not None:
            code_label = gtk.Label(xalign=0)
            code_label.set_halign(gtk.Align.START)
            code_label.get_style_context().add_class("hint")
            text.pack_start(code_label, False, False, 0)
            copy_code = gtk.Button(label=_("Copy code"))
            copy_code.get_style_context().add_class("secondary")
            set_accessible_name(copy_code, _("Copy one-time code for {name}").format(name=item.name))
            copy_code.connect(
                "clicked",
                lambda *_args, entry=item, config=otp: self.on_copy_saved_secret(entry, totp_code(config)[0]),
            )
            actions.pack_start(copy_code, False, False, 0)
            self._keep_code_current(code_label, otp)
        actions.pack_start(edit, False, False, 0)
        actions.pack_start(replace_btn, False, False, 0)
        actions.pack_start(more, False, False, 0)
        row.pack_start(text, True, True, 0)
        row.pack_start(actions, False, False, 0)
        shell.pack_start(row, False, False, 0)
        return shell

    def _keep_code_current(self, label, config) -> None:
        """Show the entry's one-time code and refresh it every second while the label is on screen."""
        from gi.repository import GLib

        def show() -> bool:
            code, left = totp_code(config)
            label.set_text(
                ngettext(
                    "One-time code {code}, changes in {left} second",
                    "One-time code {code}, changes in {left} seconds",
                    left,
                ).format(code=grouped_code(code), left=left)
            )
            return True

        show()
        source = GLib.timeout_add_seconds(1, show)
        label.connect("destroy", lambda *_args: GLib.source_remove(source))

    def on_open_url(self, item: SavedPassword) -> None:
        self._note_activity()
        if open_entry_url(item.url):
            message = _("Opening {value}.").format(value=item.url.strip())
        else:
            message = _("That URL could not be opened.")
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()

    def on_toggle_favorite(self, item: SavedPassword) -> None:
        """Star or clear Favorite on a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        try:
            updated = toggle_entry_favorite(self.saved, current)
            self._commit_vault(updated)
        except (OSError, ValueError) as exc:
            self.status.set_text(str(exc) or _("Could not update Favorite."))
            return
        self.saved = updated
        stamped = next(entry for entry in updated if entry.name == current.name)
        message = _("Favorited {name}.").format(name=stamped.name) if stamped.favorite else _("Cleared favorite on {name}.").format(name=stamped.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def on_toggle_archived(self, item: SavedPassword) -> None:
        """Archive or unarchive a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        try:
            updated = toggle_entry_archived(self.saved, current)
            self._commit_vault(updated)
        except (OSError, ValueError) as exc:
            self.status.set_text(str(exc) or _("Could not update Archive."))
            return
        self.saved = updated
        stamped = next(entry for entry in updated if entry.name == current.name)
        message = _("Archived {name}.").format(name=stamped.name) if stamped.archived else _("Unarchived {name}.").format(name=stamped.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def on_duplicate_entry(self, item: SavedPassword) -> None:
        """Copy a Saved row under a new name ending in (copy)."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        try:
            updated = duplicate_entry(self.saved, current)
            self._commit_vault(updated)
        except (OSError, ValueError) as exc:
            self.status.set_text(str(exc) or _("Could not duplicate that entry."))
            return
        self.saved = updated
        fresh = updated[0]
        message = _("Duplicated as {name}.").format(name=fresh.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def on_rename_entry(self, item: SavedPassword) -> None:
        """Change only the name on a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        new_name = self._rename_entry_dialog(current)
        if new_name is None:
            return
        if new_name == current.name:
            message = _("{name} already uses that name.").format(name=current.name)
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        try:
            updated = rename_entry(self.saved, current, new_name)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            if self.section == "saved":
                self.manager_message.set_text(str(exc))
                self.manager_message.show()
            return
        except OSError:
            message = _("Could not rename that entry.")
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        stamped = next(entry for entry in updated if entry.name == new_name)
        if current.name in self.revealed_names and stamped.name != current.name:
            self.revealed_names.discard(current.name)
            self.revealed_names.add(stamped.name)
        self.saved = updated
        message = _("Renamed to {name}.").format(name=stamped.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def _rename_entry_dialog(self, item: SavedPassword) -> str | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Rename saved password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Rename"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        hint = gtk.Label(label=_("Rename \"{name}\". Other fields stay the same.").format(name=item.name), xalign=0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        content.pack_start(hint, False, False, 0)
        caption = gtk.Label(label=_("Name"), xalign=0)
        content.pack_start(caption, False, False, 0)
        name_entry = gtk.Entry()
        name_entry.set_text(item.name)
        name_entry.set_activates_default(True)
        label_control(caption, name_entry)
        content.pack_start(name_entry, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        name_entry.grab_focus()
        name_entry.select_region(0, -1)
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            try:
                label = clean_name(name_entry.get_text())
            except ValueError as exc:
                problem.set_text(str(exc))
                problem.show()
                continue
            dialog.destroy()
            return label

    def on_set_category(self, item: SavedPassword) -> None:
        """Set or clear category on a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        new_category = self._category_entry_dialog(current)
        if new_category is None:
            return
        if new_category == current.category:
            if current.category:
                message = _("{name} already uses that category.").format(name=current.name)
            else:
                message = _("{name} has no category.").format(name=current.name)
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        try:
            updated = set_entry_category(self.saved, current, new_category)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            if self.section == "saved":
                self.manager_message.set_text(str(exc))
                self.manager_message.show()
            return
        except OSError:
            message = _("Could not update that category.")
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        self.saved = updated
        stamped = next(entry for entry in updated if entry.name == current.name)
        if stamped.category:
            message = _("Set category on {name} to {category}.").format(name=stamped.name, category=stamped.category)
        else:
            message = _("Cleared category on {name}.").format(name=stamped.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def _category_entry_dialog(self, item: SavedPassword) -> str | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Category"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Save"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        hint = gtk.Label(
            label=(
                _(
                    "Category for \"{name}\". Pick a preset or type your own. Leave blank to "
                    "clear. Other fields stay the same."
                ).format(name=item.name)
            ),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        content.pack_start(hint, False, False, 0)
        caption = gtk.Label(label=_("Category"), xalign=0)
        content.pack_start(caption, False, False, 0)
        category_entry = gtk.Entry()
        category_entry.set_text(item.category)
        category_entry.set_activates_default(True)
        label_control(caption, category_entry)
        content.pack_start(category_entry, False, False, 0)
        presets = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=6)
        presets.set_homogeneous(False)
        for label in category_choices(self.saved):
            chip = gtk.Button(label=label)
            chip.get_style_context().add_class("secondary")
            chip.connect(
                "clicked",
                lambda *_args, chosen=label: category_entry.set_text(chosen),
            )
            presets.pack_start(chip, False, False, 0)
        scroller = gtk.ScrolledWindow()
        scroller.set_policy(gtk.PolicyType.AUTOMATIC, gtk.PolicyType.NEVER)
        scroller.add(presets)
        content.pack_start(scroller, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        category_entry.grab_focus()
        category_entry.select_region(0, -1)
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            try:
                label = clean_category(category_entry.get_text())
            except ValueError as exc:
                problem.set_text(str(exc))
                problem.show()
                continue
            dialog.destroy()
            return label

    def on_set_username(self, item: SavedPassword) -> None:
        """Set or clear username on a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        new_username = self._username_entry_dialog(current)
        if new_username is None:
            return
        if new_username == current.username:
            if current.username:
                message = _("{name} already uses that username.").format(name=current.name)
            else:
                message = _("{name} has no username.").format(name=current.name)
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        try:
            updated = set_entry_username(self.saved, current, new_username)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            if self.section == "saved":
                self.manager_message.set_text(str(exc))
                self.manager_message.show()
            return
        except OSError:
            message = _("Could not update that username.")
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        self.saved = updated
        stamped = next(entry for entry in updated if entry.name == current.name)
        if stamped.username:
            message = _("Set username on {name} to {username}.").format(name=stamped.name, username=stamped.username)
        else:
            message = _("Cleared username on {name}.").format(name=stamped.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def _username_entry_dialog(self, item: SavedPassword) -> str | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Username"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Save"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        hint = gtk.Label(
            label=_("Username for \"{name}\". Leave blank to clear. Other fields stay the same.").format(name=item.name),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        content.pack_start(hint, False, False, 0)
        caption = gtk.Label(label=_("Username"), xalign=0)
        content.pack_start(caption, False, False, 0)
        username_entry = gtk.Entry()
        username_entry.set_text(item.username)
        username_entry.set_activates_default(True)
        label_control(caption, username_entry)
        content.pack_start(username_entry, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        username_entry.grab_focus()
        username_entry.select_region(0, -1)
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            try:
                label = clean_username(username_entry.get_text())
            except ValueError as exc:
                problem.set_text(str(exc))
                problem.show()
                continue
            dialog.destroy()
            return label

    def on_set_url(self, item: SavedPassword) -> None:
        """Set or clear website URL on a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        new_url = self._url_entry_dialog(current)
        if new_url is None:
            return
        if new_url == current.url:
            if current.url:
                message = _("{name} already uses that URL.").format(name=current.name)
            else:
                message = _("{name} has no URL.").format(name=current.name)
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        try:
            updated = set_entry_url(self.saved, current, new_url)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            if self.section == "saved":
                self.manager_message.set_text(str(exc))
                self.manager_message.show()
            return
        except OSError:
            message = _("Could not update that URL.")
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        self.saved = updated
        stamped = next(entry for entry in updated if entry.name == current.name)
        if stamped.url:
            message = _("Set URL on {name}.").format(name=stamped.name)
        else:
            message = _("Cleared URL on {name}.").format(name=stamped.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def _url_entry_dialog(self, item: SavedPassword) -> str | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Website URL"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Save"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        hint = gtk.Label(
            label=_("Website for \"{name}\". Leave blank to clear. Other fields stay the same.").format(name=item.name),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        content.pack_start(hint, False, False, 0)
        caption = gtk.Label(label=_("URL"), xalign=0)
        content.pack_start(caption, False, False, 0)
        url_entry = gtk.Entry()
        url_entry.set_text(item.url)
        url_entry.set_activates_default(True)
        label_control(caption, url_entry)
        url_entry.set_placeholder_text("https://example.com")
        content.pack_start(url_entry, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        url_entry.grab_focus()
        url_entry.select_region(0, -1)
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            try:
                label = clean_url(url_entry.get_text())
            except ValueError as exc:
                problem.set_text(str(exc))
                problem.show()
                continue
            dialog.destroy()
            return label

    def on_set_notes(self, item: SavedPassword) -> None:
        """Set or clear notes on a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        new_notes = self._notes_entry_dialog(current)
        if new_notes is None:
            return
        if new_notes == current.notes:
            if current.notes:
                message = _("{name} already uses those notes.").format(name=current.name)
            else:
                message = _("{name} has no notes.").format(name=current.name)
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        try:
            updated = set_entry_notes(self.saved, current, new_notes)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            if self.section == "saved":
                self.manager_message.set_text(str(exc))
                self.manager_message.show()
            return
        except OSError:
            message = _("Could not update those notes.")
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        self.saved = updated
        stamped = next(entry for entry in updated if entry.name == current.name)
        if stamped.notes:
            message = _("Updated notes on {name}.").format(name=stamped.name)
        else:
            message = _("Cleared notes on {name}.").format(name=stamped.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def _notes_entry_dialog(self, item: SavedPassword) -> str | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Notes"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Save"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        hint = gtk.Label(
            label=(
                _(
                    "Notes for \"{name}\". Leave blank to clear. Notes do not reveal the "
                    "password. Other fields stay the same."
                ).format(name=item.name)
            ),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        content.pack_start(hint, False, False, 0)
        caption = gtk.Label(label=_("Notes"), xalign=0)
        content.pack_start(caption, False, False, 0)
        view = gtk.TextView()
        view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(item.notes)
        view.set_size_request(-1, 96)
        label_control(caption, view)
        content.pack_start(view, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        view.grab_focus()
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            buffer = view.get_buffer()
            text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
            try:
                label = clean_notes(text)
            except ValueError as exc:
                problem.set_text(str(exc))
                problem.show()
                continue
            dialog.destroy()
            return label

    def _confirm_breach_check(self, *, one: bool) -> bool:
        gtk = self.gtk
        title = _("Check one password for breaches?") if one else _("Check saved passwords for breaches?")
        dialog = gtk.Dialog(title=title, transient_for=self.window, modal=True)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Check"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(10)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        body = gtk.Label(
            label=(
                _("This asks Have I Been Pwned whether a password appears in known leaks. "
                "Only the first five characters of a SHA-1 hash leave this computer — "
                "never the password, the full hash, or your vault. "
                "Results stay in this session until you lock or check again.")
            ),
            xalign=0,
        )
        body.set_line_wrap(True)
        body.set_max_width_chars(52)
        content.pack_start(body, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response == gtk.ResponseType.OK

    def on_check_breaches(self, *_args) -> None:
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Unlock saved passwords before checking for breaches."))
            return
        if self._breach_check_running:
            self.status.set_text(_("A breach check is already running."))
            return
        active = active_saved_entries(self.saved)
        if not active:
            self.status.set_text(_("Nothing saved to check yet."))
            return
        if not self._confirm_breach_check(one=False):
            return
        passwords = [item.password for item in active]
        self._start_breach_check(passwords)

    def on_check_breach_one(self, item: SavedPassword) -> None:
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Unlock saved passwords before checking for breaches."))
            return
        if self._breach_check_running:
            self.status.set_text(_("A breach check is already running."))
            return
        if not self._confirm_breach_check(one=True):
            return
        self._start_breach_check([item.password], focus_name=item.name)

    def _start_breach_check(
        self, passwords: list[str], *, focus_name: str | None = None
    ) -> None:
        self._breach_check_running = True
        self.check_breaches_button.set_sensitive(False)
        self.status.set_text(_("Checking for breaches…"))
        if self.section == "saved":
            self.manager_message.set_text(_("Checking for breaches…"))
            self.manager_message.show()

        def worker() -> None:
            from gi.repository import GLib

            try:
                results = check_breaches(
                    passwords,
                    fetch_range=lambda prefix: fetch_hibp_range(prefix, user_agent=HIBP_USER_AGENT),
                )
                GLib.idle_add(self._breach_check_finished, results, None, focus_name)
            except ValueError as exc:
                GLib.idle_add(self._breach_check_finished, None, str(exc), focus_name)
            except Exception:
                GLib.idle_add(
                    self._breach_check_finished,
                    None,
                    _("Could not finish the breach check."),
                    focus_name,
                )

        threading.Thread(target=worker, daemon=True).start()

    def _breach_check_finished(
        self,
        found: BreachResults | None,
        error: str | None,
        focus_name: str | None,
    ) -> bool:
        self._breach_check_running = False
        self.check_breaches_button.set_sensitive(True)
        if found is not None and not found.counts:
            # Nothing could be checked: report why, as before.
            error = found.problem or _("Could not finish the breach check.")
        if error:
            self.status.set_text(error)
            if self.section == "saved":
                self.manager_message.set_text(error)
                self.manager_message.show()
            return False
        assert found is not None
        results = found.counts
        self.breach_counts.update(results)
        hit_names = [
            item.name
            for item in active_saved_entries(self.saved)
            if self.breach_counts.get(password_sha1_hex(item.password), 0) > 0
        ]
        checked = len(results)
        hits = sum(1 for count in results.values() if count > 0)
        if focus_name is not None:
            digest = next(iter(results))
            count = results[digest]
            if count > 0:
                message = _("{focus_name}: {warning}").format(focus_name=focus_name, warning=breach_warning_for(count))
            else:
                message = _("{focus_name}: not found in known breaches.").format(focus_name=focus_name)
        elif hits == 0:
            message = (
                ngettext(
                    "Checked {checked} distinct password. None were found in known breaches.",
                    "Checked {checked} distinct passwords. None were found in known breaches.",
                    checked,
                ).format(checked=checked)
            )
        else:
            sample = ", ".join(hit_names[:5])
            if len(hit_names) > 5:
                sample += "…"
            named = f" ({sample})" if hit_names else ""
            message = (
                ngettext(
                    "Checked {checked} distinct password. {hits} found in known breaches{named}. "
                    "Replace those passwords.",
                    "Checked {checked} distinct passwords. {hits} found in known breaches{named}. "
                    "Replace those passwords.",
                    checked,
                ).format(checked=checked, hits=hits, named=named)
            )
        if found.failed:
            message += " " + ngettext(
                "{count} password could not be checked ({problem}). Check again to finish.",
                "{count} passwords could not be checked ({problem}). Check again to finish.",
                found.failed,
            ).format(count=found.failed, problem=found.problem.rstrip("."))
        self.status.set_text(message)
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
        return False

    def on_replace_password(self, item: SavedPassword) -> None:
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        if not self._confirm_replace_password(item):
            return
        old_digest = password_sha1_hex(item.password)
        fresh = strong_replacement_password()
        try:
            updated = replace_entry_password(self.saved, item, fresh)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            if self.section == "saved":
                self.manager_message.set_text(str(exc))
                self.manager_message.show()
            return
        except OSError:
            message = _("Could not save the new password.")
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        self.breach_counts.pop(old_digest, None)
        self.saved = updated
        self.revealed_names.add(item.name)
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        self.on_copy_text(fresh)
        seconds = self.preferences.clipboard_clear_seconds
        if seconds:
            message = (
                ngettext(
                    "Replaced the password for {name} and copied it. The old one is under "
                    "Previous. Clipboard clears in {seconds} second.",
                    "Replaced the password for {name} and copied it. The old one is under "
                    "Previous. Clipboard clears in {seconds} seconds.",
                    seconds,
                ).format(name=item.name, seconds=seconds)
            )
        else:
            message = (
                _(
                    "Replaced the password for {name} and copied it. The old one is under "
                    "Previous."
                ).format(name=item.name)
            )
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()

    def on_previous_passwords(self, item: SavedPassword) -> None:
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        if not item.history:
            self.status.set_text(_("There is no previous password for that entry."))
            return
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Previous passwords"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Close"), gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(10)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        intro = gtk.Label(
            label=(
                _(
                    "Earlier passwords for \"{name}\". Copy one, or Restore to make it current "
                    "again. Up to {MAX_PASSWORD_HISTORY} are kept."
                ).format(name=item.name, MAX_PASSWORD_HISTORY=MAX_PASSWORD_HISTORY)
            ),
            xalign=0,
        )
        intro.set_line_wrap(True)
        intro.set_max_width_chars(46)
        content.pack_start(intro, False, False, 0)
        choice: dict[str, object] = {"action": None}

        def choose_copy(_button, secret: str) -> None:
            choice["action"] = ("copy", secret)
            dialog.response(gtk.ResponseType.CLOSE)

        def choose_restore(_button, slot: int) -> None:
            choice["action"] = ("restore", slot)
            dialog.response(gtk.ResponseType.CLOSE)

        for index, revision in enumerate(item.history):
            row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
            detail = gtk.Label(xalign=0)
            when = revision.replaced_at.strip()
            if when:
                detail.set_text(_("Replaced {when}").format(when=when))
            else:
                detail.set_text(_("Previous {value}").format(value=index + 1))
            detail.set_line_wrap(True)
            row.pack_start(detail, True, True, 0)
            copy_btn = gtk.Button(label=_("Copy"))
            copy_btn.get_style_context().add_class("secondary")
            copy_btn.connect("clicked", choose_copy, revision.password)
            restore_btn = gtk.Button(label=_("Restore"))
            restore_btn.get_style_context().add_class("secondary")
            restore_btn.connect("clicked", choose_restore, index)
            row.pack_start(copy_btn, False, False, 0)
            row.pack_start(restore_btn, False, False, 0)
            content.pack_start(row, False, False, 0)
        dialog.show_all()
        dialog.run()
        dialog.destroy()
        action = choice["action"]
        if not isinstance(action, tuple):
            return
        if action[0] == "copy":
            self.on_copy_text(str(action[1]))
            message = _("Copied a previous password.")
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        if action[0] == "restore":
            self._restore_previous(item, int(action[1]))

    def _restore_previous(self, item: SavedPassword, index: int) -> None:
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        try:
            updated = restore_entry_password(self.saved, current, index)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            if self.section == "saved":
                self.manager_message.set_text(str(exc))
                self.manager_message.show()
            return
        except OSError:
            message = _("Could not restore that password.")
            self.status.set_text(message)
            if self.section == "saved":
                self.manager_message.set_text(message)
                self.manager_message.show()
            return
        restored = next(entry for entry in updated if entry.name == current.name)
        self.saved = updated
        self.revealed_names.add(restored.name)
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        self.on_copy_text(restored.password)
        message = _("Restored the previous password for {name} and copied it.").format(name=restored.name)
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()

    def _confirm_replace_password(self, item: SavedPassword) -> bool:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Replace password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        replace = dialog.add_button(_("Replace"), gtk.ResponseType.OK)
        replace.get_style_context().add_class("primary")
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        reason = ""
        strength = strength_warning_for(item)
        reuse = reuse_warning_for(item, self.saved)
        if strength and reuse:
            reason = f" {strength} {reuse}"
        elif strength:
            reason = f" {strength}"
        elif reuse:
            reason = f" {reuse}"
        label = gtk.Label(
            label=(
                _(
                    "Replace the password for \"{name}\" with a new strong password?{reason} "
                    "The new password is saved and copied. The old one stays under Previous. "
                    "Update the site next."
                ).format(name=item.name, reason=reason)
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response == gtk.ResponseType.OK

    def on_toggle_reveal(self, name: str) -> None:
        if name in self.revealed_names:
            self.revealed_names.remove(name)
        else:
            if self.preferences.confirm_before_reveal and not self._confirm_reveal(name):
                return
            self.revealed_names.add(name)
        self._refresh_saved_rows()

    def _confirm_reveal(self, name: str) -> bool:
        gtk = self.gtk
        dialog = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.QUESTION,
            buttons=gtk.ButtonsType.OK_CANCEL,
            text=_("Show this password?"),
        )
        dialog.format_secondary_text(
            _("\"{name}\" will be visible on screen until you hide it or lock the vault.").format(name=name)
        )
        self._match_dialog(dialog)
        answer = dialog.run()
        dialog.destroy()
        return answer == gtk.ResponseType.OK

    def _update_lock_button(self) -> None:
        style = self.lock_button.get_style_context()
        header = self.header_lock_button.get_style_context()
        status = self.vault_status.get_style_context()
        status.remove_class("locked")
        status.remove_class("unlocked")
        if self.vault_key is not None:
            # Header Lock is enough when unlocked; keep the page clear.
            self.lock_button.hide()
            self.header_lock_button.set_label(_("Lock"))
            header.remove_class("primary")
            header.add_class("secondary")
            self.header_lock_button.show()
            self.vault_status.set_text(_("Vault unlocked"))
            status.add_class("unlocked")
            return
        if self.locked:
            self.lock_button.set_label(_("Unlock"))
            style.add_class("primary")
            style.remove_class("secondary")
            self.lock_button.show()
            self.header_lock_button.set_label(_("Unlock"))
            header.add_class("primary")
            header.remove_class("secondary")
            self.header_lock_button.show()
            self.vault_status.set_text(_("Vault locked"))
            status.add_class("locked")
            return
        self.lock_button.hide()
        self.header_lock_button.hide()
        self.vault_status.set_text(_("No vault yet"))

    def _sync_note(self, text: str) -> bool:
        self.sync_status.set_text(text)
        if text:
            self.sync_status.show()
        if self.section == "saved":
            self.manager_message.set_text(text)
            if text:
                self.manager_message.show()
        return False

    def _arm_folder_timer(self) -> None:
        from gi.repository import GLib

        if self._folder_timer_source or not self.folder_settings.folder:
            return
        self._folder_timer_source = GLib.timeout_add_seconds(FOLDER_SYNC_SECONDS, self._folder_tick)

    def _folder_tick(self) -> bool:
        if not self.folder_settings.folder:
            self._folder_timer_source = 0
            return False
        self.run_folder_sync()
        return True

    def _schedule_folder_sync(self) -> None:
        """Sync soon after an unlock or a save, once the current handler returns."""
        from gi.repository import GLib

        if self._folder_sync_source or not self.folder_settings.folder:
            return

        def run() -> bool:
            self._folder_sync_source = 0
            self.run_folder_sync()
            return False

        self._folder_sync_source = GLib.timeout_add(300, run)

    def _stop_folder_sync(self) -> None:
        from gi.repository import GLib

        for name in ("_folder_sync_source", "_folder_timer_source"):
            source = getattr(self, name)
            if source:
                GLib.source_remove(source)
                setattr(self, name, 0)

    def _store_folder_settings(self, settings: folder_sync.SyncSettings) -> None:
        self.folder_settings = settings
        try:
            folder_sync.store_settings(settings)
        except (OSError, ValueError):
            self._folder_note(_("Could not save the sync settings on this computer."))

    def _forget_folder_base(self) -> None:
        """The vault was replaced on purpose: merge it next time instead of deleting what it lacks."""
        if self.folder_settings.folder and self.folder_settings.written:
            self._store_folder_settings(folder_sync.forget_base(self.folder_settings))

    def _folder_note(self, text: str) -> None:
        self.folder_status.set_text(text)

    def _show_folder_settings(self) -> None:
        folder = self.folder_settings.folder
        if folder:
            self.folder_path_label.set_text(_("Syncing through {folder}").format(folder=folder))
        else:
            self.folder_path_label.set_text(_("Sync is off."))
        self.sync_now_button.set_sensitive(bool(folder))
        self.stop_folder_button.set_sensitive(bool(folder))
        outcome = self.folder_outcome
        self.join_device_button.set_visible(bool(folder) and outcome is not None and outcome.other_passphrase > 0)

    def _folder_summary(self, outcome: folder_sync.SyncOutcome) -> str:
        when = time.strftime("%H:%M")
        if outcome.devices:
            parts = [
                ngettext(
                    "Synced with {count} other device at {time}.",
                    "Synced with {count} other devices at {time}.",
                    outcome.devices,
                ).format(count=outcome.devices, time=when)
            ]
        else:
            parts = [_("Sync folder checked at {time}. No other device has synced there yet.").format(time=when)]
        changes = outcome.added + outcome.updated + outcome.removed if outcome.items is not None else 0
        if changes:
            parts.append(
                _("Changes here: added {added}, updated {updated}, removed {removed}.").format(
                    added=outcome.added, updated=outcome.updated, removed=outcome.removed
                )
            )
        if outcome.conflicts:
            parts.append(
                ngettext(
                    "{count} entry changed here was also changed or removed on another device. "
                    "The newer change was kept; a password it replaced is under Previous.",
                    "{count} entries changed here were also changed or removed on another device. "
                    "The newer changes were kept; passwords they replaced are under Previous.",
                    outcome.conflicts,
                ).format(count=outcome.conflicts)
            )
        if outcome.clamped:
            parts.append(
                _("A device's clock is ahead, so its changes were dated 10 minutes from now. "
                  "Check the date and time on your devices.")
            )
        if outcome.other_passphrase:
            parts.append(
                ngettext(
                    "{count} device uses a different passphrase, so its passwords were not read.",
                    "{count} devices use a different passphrase, so their passwords were not read.",
                    outcome.other_passphrase,
                ).format(count=outcome.other_passphrase)
            )
        if outcome.unreadable:
            parts.append(
                ngettext(
                    "{count} file could not be read yet. The sync app may still be copying it.",
                    "{count} files could not be read yet. The sync app may still be copying them.",
                    outcome.unreadable,
                ).format(count=outcome.unreadable)
            )
        return " ".join(parts)

    def run_folder_sync(self, *, manual: bool = False) -> bool:
        """Merge with the other devices' files in the sync folder. Returns True when it started.

        Reading, decrypting and merging the folder run on a worker thread. The GTK
        thread then saves the merged list and writes this device's copy, only if the
        vault, its key, the sync settings and the list are still the ones the worker
        started from; otherwise nothing is written and the sync runs again. Automatic
        runs wait while a dialog is open, and any run waits to apply while a dialog
        opened since it started is open, since the dialog's caller writes with the
        list it read before.
        """
        settings = self.folder_settings
        if not settings.folder or self.vault_key is None or self._folder_syncing:
            return False
        already_open = self._open_modal_windows()
        if not manual and already_open:
            return False
        self._folder_syncing = True
        key = self.vault_key
        local = list(self.saved)
        cache = self._peer_cache

        def work() -> tuple[folder_sync.SyncPlan | None, str]:
            try:
                return folder_sync.plan_sync(Path(settings.folder), settings, key, local, cache=cache), ""
            except ValueError as exc:
                return None, str(exc)
            except OSError:
                return None, _("Could not write to the sync folder. Check that it still exists and is writable.")
            except Exception:
                # The GTK thread must always hear back, or sync would stay marked running.
                return None, _("Sync stopped because of an unexpected error. It will try again later.")

        def apply(result: tuple[folder_sync.SyncPlan | None, str]) -> bool:
            if any(window not in already_open for window in self._open_modal_windows()):
                from gi.repository import GLib

                GLib.timeout_add(500, lambda: apply(result))  # Apply once the dialog has closed.
                return False
            try:
                self._apply_folder_sync(settings, key, local, *result)
            finally:
                self._folder_syncing = False
            return False

        if self._folder_sync_inline:
            apply(work())
            return True

        from gi.repository import GLib

        def run() -> None:
            result = work()
            GLib.idle_add(lambda: apply(result))

        threading.Thread(target=run, name="folder-sync", daemon=True).start()
        return True

    def _apply_folder_sync(
        self,
        settings: folder_sync.SyncSettings,
        key,
        local: list[SavedPassword],
        plan: folder_sync.SyncPlan | None,
        problem: str,
    ) -> None:
        if self.vault_key is not key or self.folder_settings != settings:
            # Locked, rekeyed or sync settings changed while the worker ran. Nothing
            # was written, so the folder and the settings still agree.
            return
        if plan is None:
            self._folder_note(problem)
            return
        if self.saved != local:
            # Edited here while the worker ran: merge again with the edit.
            self._schedule_folder_sync()
            return
        items = plan.outcome.items
        if items is not None:
            # Save the merged list before publishing it, so a failed save leaves this
            # device's file and stored base as they were.
            self._folder_syncing = True
            try:
                self._commit_vault(items)
            except VaultChangedError as exc:
                self._folder_note(str(exc))
                return
            except (OSError, ValueError):
                self._folder_note(_("Could not save the synced passwords on this computer."))
                return
            self.saved = items
            names = {item.name for item in items}
            self.revealed_names &= names
            self.expanded_entries &= names
            self._refresh_saved_rows()
            if self.section == "dashboard":
                self._refresh_dashboard()
        try:
            outcome = folder_sync.publish_sync(plan)
        except OSError:
            self._folder_note(_("Could not write to the sync folder. Check that it still exists and is writable."))
            return
        self._store_folder_settings(outcome.settings)
        self.folder_outcome = outcome
        self._folder_note(self._folder_summary(outcome))
        self._show_folder_settings()

    def on_choose_sync_folder(self, *_args) -> None:
        gtk = self.gtk
        self._note_activity()
        if not vault_path().is_file():
            self._folder_note(_("Save a password first. There is no vault to sync yet."))
            return
        dialog = gtk.FileChooserDialog(
            title=_("Choose sync folder"),
            transient_for=self.window,
            action=gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Use this folder"), gtk.ResponseType.OK)
        if self.folder_settings.folder and Path(self.folder_settings.folder).is_dir():
            dialog.set_current_folder(self.folder_settings.folder)
        response = dialog.run()
        chosen = dialog.get_filename()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not chosen:
            return
        self.use_sync_folder(Path(chosen))

    def use_sync_folder(self, folder: Path) -> None:
        """Start syncing through [folder], keeping this device's name."""
        folder = folder.resolve()
        if folder == vault_path().parent.resolve():
            self._folder_note(_("Choose a folder that your sync app shares, not the folder that holds the vault."))
            return
        if not self._unlock_for_folder(_("Unlock the vault to start syncing it.")):
            self._folder_note(_("Unlock the vault to start syncing. Sync was not turned on."))
            return
        current = self.folder_settings
        same = current.folder and Path(current.folder) == folder
        self._store_folder_settings(
            folder_sync.SyncSettings(str(folder), current.device, current.written if same else "")
        )
        self._show_folder_settings()
        self._arm_folder_timer()
        self.run_folder_sync(manual=True)

    def _unlock_for_folder(self, message: str) -> bool:
        if self.vault_key is not None:
            return True
        if not self._ensure_vault_key(message):
            return False
        self.revealed_names.clear()
        self._clear_stale_lock_status()
        self._update_lock_button()
        self._refresh_saved_rows()
        return True

    def on_sync_now(self, *_args) -> None:
        self._note_activity()
        if not self._unlock_for_folder(_("Unlock the vault to sync it.")):
            self._folder_note(_("Saved passwords are locked."))
            return
        self.run_folder_sync(manual=True)

    def on_turn_off_folder_sync(self, *_args) -> None:
        self._note_activity()
        settings = self.folder_settings
        if not settings.folder:
            return
        self._store_folder_settings(folder_sync.SyncSettings("", settings.device, ""))
        self.folder_outcome = None
        self._stop_folder_sync()
        self._show_folder_settings()
        if not settings.device:
            self._folder_note(_("Sync is off."))
            return
        self._folder_note(
            _(
                "Sync is off. This device's file {name} stays in the folder so the other devices keep "
                "what it shared; delete it there if this device should no longer take part."
            ).format(name=folder_sync.file_name(settings.device))
        )

    def on_join_other_device(self, *_args) -> None:
        """Switch this vault to the passphrase another device in the folder uses."""
        gtk = self.gtk
        self._note_activity()
        settings = self.folder_settings
        if not settings.folder or not self._ensure_vault_key():
            return
        secret = self._prompt_passphrase(
            confirm=False,
            message=_(
                "Enter the passphrase or recovery key that the other device uses. "
                "It is checked here and not sent anywhere."
            ),
        )
        if secret is None:
            return
        try:
            other = folder_sync.unlock_other_copy(Path(settings.folder), settings, self.vault_key, secret)
        finally:
            del secret
        if other is None:
            self._folder_note(_("That passphrase or recovery key did not open any other device's file in the sync folder."))
            return
        confirm = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.WARNING,
            buttons=gtk.ButtonsType.OK_CANCEL,
            text=_("Use the other device's passphrase on this computer?"),
        )
        confirm.format_secondary_text(
            _(
                "Your passwords here are kept and merged with that device's. Afterwards this vault "
                "opens only with the other device's passphrase or its recovery key, not the current ones. "
                "The current vault is copied to Backups first; that copy still opens with the current passphrase."
            )
        )
        answer = confirm.run()
        confirm.destroy()
        if answer != gtk.ResponseType.OK:
            self._folder_note(_("Nothing was changed."))
            return
        self._backup_before("before-merge")
        try:
            write_vault(other, self.saved, expect_fingerprint=self._vault_fingerprint)
        except VaultChangedError:
            self._folder_note(
                _("The vault was changed by another Local Password window or another app, so the passphrase "
                "was not switched. Try again.")
            )
            return
        except (OSError, ValueError):
            self._folder_note(_("Could not rewrite the vault with the other device's passphrase."))
            return
        self.vault_key = other
        self.run_folder_sync(manual=True)

    def on_send_vault(self, *_args) -> None:
        """Offer the encrypted vault until another device presents the pairing code."""
        path = vault_path()
        if not path.is_file():
            self._sync_note(_("Save a password on this computer first."))
            return
        try:
            offer = vault_sync.VaultOffer(path.read_bytes())
            offer.start()
        except (OSError, ValueError) as exc:
            self._sync_note(str(exc))
            return
        if offer.error or offer.port == 0:
            offer.stop()
            self._sync_note(offer.error or _("Could not offer the vault on this network."))
            return
        self._show_offer(offer)

    def _show_offer(self, offer: vault_sync.VaultOffer) -> None:
        from gi.repository import GLib

        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Send vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        # Sending reads only the encrypted file, so an idle lock may happen underneath.
        dialog._lp_lock_safe = True
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        label = gtk.Label(
            label=(
                _("On the other device, choose Receive vault and enter this code. "
                "Both devices need the same Wi-Fi. The passphrase stays on this computer. "
                "The first time, Windows may ask to allow this app on private networks.")
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        code = gtk.Label(label=offer.code, xalign=0)
        code.set_selectable(True)
        code.get_style_context().add_class("pairing-code")
        content.pack_start(code, False, False, 0)
        where = offer.where()
        if where:
            address = gtk.Label(
                label=_("On the other device, pick this address: {where}").format(where=where),
                xalign=0,
            )
            address.set_line_wrap(True)
            address.set_max_width_chars(42)
            address.set_selectable(True)
            content.pack_start(address, False, False, 0)
        limit = gtk.Label(label=_("The offer lasts two minutes."), xalign=0)
        limit.get_style_context().add_class("hint")
        content.pack_start(limit, False, False, 0)
        dialog.show_all()

        def tick() -> bool:
            if offer.sent:
                dialog.response(gtk.ResponseType.OK)
                return False
            if offer.error:
                dialog.response(gtk.ResponseType.CANCEL)
                return False
            return True

        source = GLib.timeout_add(400, tick)
        dialog.run()
        GLib.source_remove(source)
        sent = offer.sent
        problem = offer.error
        offer.stop()
        dialog.destroy()
        if sent:
            self._sync_note(_("The encrypted vault was sent. The passphrase stayed on this computer."))
        elif problem:
            self._sync_note(problem)
        else:
            self._sync_note(_("The offer was cancelled. Nothing was sent."))

    def on_receive_vault(self, *_args) -> None:
        """Pull an encrypted vault from a device that is offering one."""
        from gi.repository import GLib

        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Receive vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Receive"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        label = gtk.Label(
            label=(
                _("Enter the 6-digit code from the other device. "
                "Both devices need the same Wi-Fi. The passphrase is not sent.")
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        code_entry = gtk.Entry()
        code_entry.set_placeholder_text(_("6-digit code"))
        code_entry.set_max_length(6)
        set_accessible_name(code_entry, _("6-digit code"))
        content.pack_start(code_entry, False, False, 0)
        address_entry = gtk.Entry()
        address_entry.set_placeholder_text(_("Optional address, such as 192.168.1.20:12345"))
        set_accessible_name(address_entry, _("Optional address"))
        content.pack_start(address_entry, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        code_entry.grab_focus()
        code_entry.connect("activate", lambda *_args: dialog.response(gtk.ResponseType.OK))
        code = ""
        address = ""
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return
            try:
                code = vault_sync.normalize_code(code_entry.get_text())
            except ValueError as exc:
                problem.set_text(str(exc))
                continue
            address = address_entry.get_text().strip()
            dialog.destroy()
            break
        if address:
            # An address the user typed needs no picking.
            self._pull_vault(code, address)
            return
        self._sync_note(_("Looking for the other device."))

        def look() -> None:
            try:
                found = vault_sync.find_offers()
            except ValueError as exc:
                GLib.idle_add(self._sync_note, str(exc))
                return
            GLib.idle_add(self._pick_offer, code, found)

        threading.Thread(target=look, name="vault-find", daemon=True).start()

    def _pick_offer(self, code: str, found: list[vault_sync.FoundOffer]) -> bool:
        """Ask which device to receive from. The code goes only to the one picked."""
        if not found:
            self._sync_note(vault_sync.NO_OFFERS)
            return False
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Receive vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Receive"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        label = gtk.Label(
            label=(
                _("Pick the address the other device shows. "
                "If none of these match it, cancel: another device may be pretending to offer a vault.")
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        choices: list[tuple[object, vault_sync.FoundOffer]] = []
        group = None
        for offer in found:
            button = gtk.RadioButton.new_with_label_from_widget(group, offer.address)
            group = group or button
            content.pack_start(button, False, False, 0)
            choices.append((button, offer))
        dialog.show_all()
        response = dialog.run()
        picked = next((offer for button, offer in choices if button.get_active()), None)
        dialog.destroy()
        if response != gtk.ResponseType.OK or picked is None:
            self._sync_note(_("Nothing was received."))
            return False
        self._pull_vault(code, picked.address)
        return False

    def _pull_vault(self, code: str, address: str) -> None:
        from gi.repository import GLib

        self._sync_note(_("Receiving from {address}.").format(address=address))

        def work() -> None:
            try:
                blob = vault_sync.receive_vault(code, address)
            except ValueError as exc:
                GLib.idle_add(self._sync_note, str(exc))
                return
            GLib.idle_add(self._apply_received, blob)

        threading.Thread(target=work, name="vault-receive", daemon=True).start()

    def _apply_received(self, blob: bytes) -> bool:
        try:
            self._merge_or_store(blob)
        except ValueError as exc:
            self._sync_note(str(exc))
        except OSError:
            self._sync_note(_("Could not save the vault from the other device."))
        return False

    def _merge_or_store(self, blob: bytes) -> None:
        path = vault_path()
        if not path.is_file():
            # Keep a received vault only once it unlocks here. Otherwise a device
            # that only pretends to offer one could plant its own vault.
            message = _(
                "Enter the passphrase or recovery key for the vault you received. "
                "Nothing is saved until it unlocks."
            )
            while True:
                secret = self._prompt_passphrase(confirm=False, message=message)
                if secret is None:
                    self._sync_note(_("Nothing was saved from the other device."))
                    return
                try:
                    material, items = open_vault_bytes(secret, blob)
                except ValueError as exc:
                    message = _("{problem} Try again, or cancel to save nothing.").format(problem=exc)
                    continue
                break
            try:
                # Refuse if another window or app created a vault meanwhile;
                # then this falls through to the merge path below.
                store_vault_blob(blob, path, expect_fingerprint=None)
            except VaultChangedError:
                pass
            else:
                self._forget_folder_base()
                if not material.recovery_wrap:
                    self._prepare_saved()
                    self.show_section("saved")
                    self._sync_note(
                        _("Vault received. Unlock it to add a recovery key. The passphrase was not sent.")
                    )
                    return
                self.vault_key = material
                self.saved = items
                self.locked = False
                self.showing_saved = False
                self._update_lock_button()
                self.show_section("saved")
                self._refresh_saved_rows()
                self._sync_note(_("Vault received and unlocked. The passphrase was not sent."))
                return
        if not self._ensure_vault_key():
            self._sync_note(_("Unlock this computer's vault before merging. Nothing was replaced."))
            return
        incoming = items_from_same_vault(blob, self.vault_key)
        if incoming is None:
            self._merge_foreign(blob)
            return
        self._finish_merge(incoming)

    def _merge_foreign(self, blob: bytes) -> None:
        while True:
            secret = self._prompt_passphrase(
                confirm=False,
                message=(
                    _("This vault uses a different passphrase. Enter it to merge the passwords. "
                    "It is not sent.")
                ),
            )
            if secret is None:
                self._sync_note(_("Nothing was merged."))
                return
            try:
                _material, incoming = open_vault_bytes(secret, blob)
            except ValueError as exc:
                self._sync_note(str(exc))
                continue
            self._finish_merge(incoming)
            return

    def _backup_before(self, reason: str) -> None:
        try:
            backup_vault_file(reason=reason)
        except (OSError, ValueError):
            pass

    def _finish_merge(self, incoming: list[SavedPassword]) -> None:
        merged, splits = merge_saved(self.saved, incoming)
        self._backup_before("before-merge")
        self._commit_vault(merged)
        self.saved = merged
        self.locked = False
        self.show_section("saved")
        self._refresh_saved_rows()
        self._update_lock_button()
        if splits:
            extra = ngettext(
                " {splits} name differed, so both copies were kept.",
                " {splits} names differed, so both copies were kept.",
                splits,
            ).format(splits=splits)
        else:
            extra = ""
        self._sync_note(_("Passwords arrived. The passphrase was not sent.") + extra)

    def _prompt_passphrase(self, *, confirm: bool, message: str | None = None) -> str | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Continue"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        if message is None and confirm:
            message = _("Choose a passphrase to lock saved passwords. It is not stored.")
        elif message is None:
            message = _("Enter the passphrase or the recovery key.")
        label = gtk.Label(label=message, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        if confirm:
            warning = gtk.Label(label=PASSPHRASE_LOSS_WARNING, xalign=0)
            warning.set_line_wrap(True)
            warning.set_max_width_chars(42)
            warning.get_style_context().add_class("danger")
            content.pack_start(warning, False, False, 0)
        entry = gtk.Entry()
        entry.set_visibility(False)
        entry.set_input_purpose(gtk.InputPurpose.PASSWORD)
        entry.set_placeholder_text(_("Passphrase") if confirm else _("Passphrase or recovery key"))
        set_accessible_name(entry, _("Passphrase") if confirm else _("Passphrase or recovery key"), message)
        content.pack_start(entry, False, False, 0)
        confirm_entry = None
        if confirm:
            confirm_entry = gtk.Entry()
            confirm_entry.set_visibility(False)
            confirm_entry.set_input_purpose(gtk.InputPurpose.PASSWORD)
            confirm_entry.set_placeholder_text(_("Repeat the passphrase"))
            set_accessible_name(confirm_entry, _("Repeat the passphrase"))
            content.pack_start(confirm_entry, False, False, 0)
            strength = gtk.Label(label="", xalign=0)
            strength.set_line_wrap(True)
            strength.set_max_width_chars(42)
            strength.get_style_context().add_class("hint")
            content.pack_start(strength, False, False, 0)
            entry.connect(
                "changed",
                lambda widget: strength.set_text(generator.passphrase_strength_label(widget.get_text())),
            )
            tip = gtk.Label(label=PASSPHRASE_TIP, xalign=0)
            tip.set_line_wrap(True)
            tip.set_max_width_chars(42)
            tip.get_style_context().add_class("hint")
            content.pack_start(tip, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        for field in (entry, confirm_entry):
            if field is not None:
                field.connect("changed", lambda *_args: problem.set_text(""))
        dialog.show_all()
        entry.grab_focus()
        entry.connect("activate", lambda *_args: dialog.response(gtk.ResponseType.OK))
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            first = entry.get_text()
            second = confirm_entry.get_text() if confirm_entry is not None else first
            if len(first) < MIN_PASSPHRASE_LENGTH:
                problem.set_text(
                    _("Use at least {MIN_PASSPHRASE_LENGTH} characters for the passphrase.").format(MIN_PASSPHRASE_LENGTH=MIN_PASSPHRASE_LENGTH)
                )
                continue
            if confirm:
                weakness = generator.passphrase_problem(first)
                if weakness is not None:
                    problem.set_text(weakness)
                    continue
            if first != second:
                problem.set_text(_("Those passphrases do not match."))
                continue
            dialog.destroy()
            return first

    def _confirm_recovery_key(self, recovery_key: str) -> bool:
        """Show the recovery key once. Saving continues only after two of its words are typed back."""
        gtk = self.gtk
        back_response = 1
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        back_button = dialog.add_button(_("Back"), back_response)
        continue_button = dialog.add_button(_("Next"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        outer = dialog.get_content_area()
        outer.set_margin_top(16)
        outer.set_margin_bottom(16)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        stack = gtk.Stack()
        outer.pack_start(stack, True, True, 0)
        content = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        stack.add_named(content, "key")
        label = gtk.Label(
            label=(
                _("Write down this recovery key. It opens your saved passwords if you forget the passphrase. "
                "It will not be shown again.")
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        key = gtk.Label(label=recovery_key, xalign=0)
        key.set_line_wrap(True)
        key.set_selectable(True)
        key.set_max_width_chars(42)
        key.get_style_context().add_class("recovery-key")
        content.pack_start(key, False, False, 0)
        key_actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        key_actions.set_homogeneous(True)
        print_button = gtk.Button(label=_("Print recovery sheet"))
        print_button.get_style_context().add_class("secondary")
        print_button.connect("clicked", lambda *_args: self._print_recovery_sheet(recovery_key))
        key_actions.pack_start(print_button, True, True, 0)
        copy = gtk.Button(label=_("Copy recovery key"))
        copy.get_style_context().add_class("secondary")
        copy.connect("clicked", lambda *_args: self.on_copy_text(recovery_key))
        key_actions.pack_start(copy, True, True, 0)
        content.pack_start(key_actions, False, False, 0)
        copy_warning = gtk.Label(
            label=(
                _("Writing the key on paper is safer. Other apps and clipboard managers "
                "can read what you copy until it is cleared.")
            ),
            xalign=0,
        )
        copy_warning.set_line_wrap(True)
        copy_warning.set_max_width_chars(42)
        copy_warning.get_style_context().add_class("hint")
        content.pack_start(copy_warning, False, False, 0)

        positions = recovery_check_positions()
        check_page = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        stack.add_named(check_page, "check")
        ordinals = _(" and ").join(_("word {number}").format(number=position + 1) for position in positions)
        ask = gtk.Label(
            label=_("To check you have the recovery key, type {ordinals} from what you wrote down.").format(ordinals=ordinals),
            xalign=0,
        )
        ask.set_line_wrap(True)
        ask.set_max_width_chars(42)
        check_page.pack_start(ask, False, False, 0)
        answers = []
        for position in positions:
            caption = gtk.Label(label=_("Word {value}").format(value=position + 1), xalign=0)
            answer = gtk.Entry()
            answer.set_activates_default(True)
            answer.set_input_hints(gtk.InputHints.NO_SPELLCHECK | gtk.InputHints.LOWERCASE)
            label_control(caption, answer)
            check_page.pack_start(caption, False, False, 0)
            check_page.pack_start(answer, False, False, 0)
            answers.append(answer)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.set_max_width_chars(42)
        problem.get_style_context().add_class("danger")
        check_page.pack_start(problem, False, False, 0)
        for answer in answers:
            answer.connect("changed", lambda *_args: problem.set_text(""))

        def show_page(name: str) -> None:
            stack.set_visible_child_name(name)
            back_button.set_visible(name == "check")
            continue_button.set_label(_("Continue") if name == "check" else _("Next"))
            if name == "check":
                answers[0].grab_focus()

        dialog.show_all()
        show_page("key")
        while True:
            response = dialog.run()
            if response == back_response:
                show_page("key")
                continue
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return False
            if stack.get_visible_child_name() == "key":
                for answer in answers:
                    answer.set_text("")
                show_page("check")
                continue
            if recovery_words_match(recovery_key, positions, [answer.get_text() for answer in answers]):
                dialog.destroy()
                return True
            problem.set_text(_("Those words do not match the recovery key. Check what you wrote, or go Back to see it."))

    def _print_recovery_sheet(self, recovery_key: str, export_to: Path | None = None) -> bool:
        """Print the recovery sheet. No copy is written to disk unless the user prints to a file."""
        gtk = self.gtk
        sheet = recovery_sheet_text(recovery_key)
        operation = gtk.PrintOperation()
        operation.set_n_pages(1)
        operation.set_unit(gtk.Unit.POINTS)
        operation.set_job_name(_("Local Password recovery key"))

        def draw_page(_operation, context, _page_number) -> None:
            import gi

            gi.require_version("Pango", "1.0")
            gi.require_version("PangoCairo", "1.0")
            from gi.repository import Pango, PangoCairo

            layout = context.create_pango_layout()
            layout.set_font_description(Pango.FontDescription.from_string("Monospace 12"))
            layout.set_width(int(context.get_width() * Pango.SCALE))
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            layout.set_text(sheet, -1)
            cairo_context = context.get_cairo_context()
            cairo_context.move_to(36, 36)
            PangoCairo.show_layout(cairo_context, layout)

        operation.connect("draw-page", draw_page)
        try:
            if export_to is not None:
                operation.set_export_filename(str(export_to))
                result = operation.run(gtk.PrintOperationAction.EXPORT, None)
            else:
                result = operation.run(gtk.PrintOperationAction.PRINT_DIALOG, self.window)
        except Exception:
            self._sync_note(_("Could not print the recovery sheet. Write the key down instead."))
            return False
        return result == gtk.PrintOperationResult.APPLY

    def _ensure_vault_key(self, message: str | None = None) -> bool:
        if self.vault_key is not None:
            return True
        vault = vault_path()
        plain = saved_passwords_path()
        try:
            if vault.exists():
                phrase = self._prompt_passphrase(confirm=False, message=message)
                if phrase is None:
                    self.status.set_text(_("Not saved. Saved passwords stay locked."))
                    return False
                blob = read_vault_blob()
                material, items = open_vault_bytes(phrase, blob)
                opened_fingerprint = hashlib.sha256(blob).hexdigest()
                rewritten = False
                if not material.recovery_wrap:
                    recovery = new_recovery_key()
                    if self._confirm_recovery_key(recovery):
                        material = new_vault_key(phrase, recovery, n=material.n)
                        try:
                            write_vault(material, items, expect_fingerprint=opened_fingerprint)
                        except VaultChangedError:
                            self.status.set_text(
                                _("The vault was changed by another Local Password window or another app "
                                "while the recovery key was shown, so that recovery key was not added. "
                                "Nothing was saved. Unlock again to load the latest version.")
                            )
                            return False
                        rewritten = True
                    else:
                        self.status.set_text(LEGACY_READ_ONLY_MESSAGE)
                self.vault_key = material
                if not rewritten:
                    # The setter fingerprints the file as it is now; the items came from blob.
                    self._vault_fingerprint = opened_fingerprint
                self.saved = items
                self.locked = False
                return True
            phrase = self._prompt_passphrase(confirm=True)
            if phrase is None:
                self.status.set_text(_("Not saved. A passphrase is what locks it."))
                return False
            recovery = new_recovery_key()
            if not self._confirm_recovery_key(recovery):
                self.status.set_text(_("Not saved. Write down the recovery key to finish."))
                return False
            items = load_saved_passwords(plain) if plain.exists() and plain.is_file() else []
            material = new_vault_key(phrase, recovery)
            try:
                write_vault(material, items, expect_fingerprint=None)
            except VaultChangedError:
                self.status.set_text(
                    _("Another Local Password window or another app created a vault here while the "
                    "passphrase was chosen, so this one was not created. Nothing was saved. "
                    "Unlock the existing vault to continue.")
                )
                return False
            if plain.exists():
                erase_saved_file(plain)
            self.vault_key = material
            self.saved = items
            self.locked = False
            return True
        except ValueError as exc:
            self.status.set_text(str(exc))
            return False
        except OSError:
            self.status.set_text(_("Could not lock the saved passwords."))
            return False

    def start_browser_bridge(self) -> bool:
        """Let the browser host ask this window for logins while it runs."""
        self._browser_bridge = BridgeServer(vault_path().parent, self._browser_request_from_thread)
        return self._browser_bridge.start()

    def stop_browser_bridge(self) -> None:
        bridge = self._browser_bridge
        if bridge is not None:
            bridge.stop()
            self._browser_bridge = None

    def _browser_request_from_thread(self, origin: str) -> dict:
        from gi.repository import GLib

        done = threading.Event()
        reply: dict = {"ok": False, "error": "request_failed"}

        def run() -> bool:
            nonlocal reply
            try:
                reply = self.answer_browser_request(origin)
            finally:
                done.set()
            return False

        GLib.idle_add(run)
        done.wait()
        return reply

    def answer_browser_request(self, origin: str) -> dict:
        """Ask the user to approve one login for [origin]. Runs on the GTK main loop.

        The passphrase is asked when the vault is locked or the browser session has
        run out; otherwise only the choice of login is. The form is never submitted.
        """
        from browser_native import matches

        self._note_activity()
        self.window.present()
        if not vault_path().exists():
            return {"ok": False, "error": "no_matching_login"}
        session = self._browser_session
        if self.vault_key is None or not session.active:
            phrase = self._prompt_passphrase(
                confirm=False,
                message=_("A browser asks for a saved login for {origin}. Enter the passphrase or the recovery key.").format(origin=origin),
            )
            if phrase is None:
                return {"ok": False, "error": "cancelled"}
            try:
                blob = read_vault_blob()
                material, items = open_vault_bytes(phrase, blob)
            except (ValueError, OSError):
                self.status.set_text(_("The vault could not be unlocked for the browser. Check your passphrase or recovery key, then try again from the browser."))
                return {"ok": False, "error": "unlock_failed"}
            finally:
                del phrase
            if self.vault_key is None:
                self.vault_key = material
                self._vault_fingerprint = hashlib.sha256(blob).hexdigest()
                self.saved = items
                self.locked = False
                self.revealed_names.clear()
                self._clear_stale_lock_status()
                self._update_lock_button()
                self._refresh_saved_rows()
                if self.section == "dashboard":
                    self._refresh_dashboard()
            session.start()
        candidates = [item for item in self.saved if matches(item, origin)]
        if not candidates:
            self.status.set_text(_("No saved login matches {origin}. Add its full HTTPS URL to the entry.").format(origin=origin))
            return {"ok": False, "error": "no_matching_login"}
        item = self._choose_browser_login(origin, candidates)
        if item is None:
            return {"ok": False, "error": "cancelled"}
        return {"ok": True, "origin": origin, "username": item.username, "password": item.password}

    def _choose_browser_login(self, origin: str, candidates: list[SavedPassword]) -> SavedPassword | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        fill = dialog.add_button(_("Fill selected login"), gtk.ResponseType.OK)
        fill.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(16)
        content.set_spacing(8)
        heading = gtk.Label(label=_("Choose a saved login"), xalign=0)
        heading.get_style_context().add_class("section-title")
        content.pack_start(heading, False, False, 0)
        site = gtk.Label(label=origin, xalign=0)
        site.set_line_wrap(True)
        site.set_max_width_chars(48)
        content.pack_start(site, False, False, 0)
        selector = gtk.ComboBoxText()
        for item in candidates:
            selector.append_text(item.name + (" — " + item.username if item.username else ""))
        selector.set_active(0)
        set_accessible_name(selector, _("Saved account"))
        content.pack_start(selector, False, False, 0)
        note = gtk.Label(
            label=_("Fill this login into the site shown above? The form will not be submitted."),
            xalign=0,
        )
        note.set_line_wrap(True)
        note.set_max_width_chars(48)
        content.pack_start(note, False, False, 0)
        minutes = max(1, self._browser_session.seconds_left // 60)
        session = gtk.Label(
            label=ngettext(
                "Browser fills ask only for this approval for the next {minutes} minute, or until the vault locks.",
                "Browser fills ask only for this approval for the next {minutes} minutes, or until the vault locks.",
                minutes,
            ).format(minutes=minutes),
            xalign=0,
        )
        session.set_line_wrap(True)
        session.set_max_width_chars(48)
        session.get_style_context().add_class("hint")
        content.pack_start(session, False, False, 0)
        dialog.show_all()
        selector.grab_focus()
        response = dialog.run()
        index = selector.get_active()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not 0 <= index < len(candidates):
            return None
        return candidates[index]

    def _clear_stale_lock_status(self) -> None:
        """Drop Generate status text that still says locked after a successful unlock."""
        if self.status.get_text() in (
            _("Saved passwords are locked."),
            _("Saved passwords locked after sitting idle."),
            _("The saved password file is damaged."),
        ):
            self.status.set_text(_("Generate a password. Name it, then save it."))

    def on_lock_toggle(self, _button) -> None:
        if self.vault_key is not None:
            self._lock_saved()
            return
        if not self._ensure_vault_key():
            self._update_lock_button()
            return
        self.revealed_names.clear()
        self._clear_stale_lock_status()
        self._update_lock_button()
        if self.section == "dashboard":
            self._refresh_dashboard()
        else:
            self.show_section("saved")

    def _lock_saved(self) -> None:
        self.flush_last_used()
        self._last_used_pending = False
        if self._last_used_source:
            from gi.repository import GLib

            GLib.source_remove(self._last_used_source)
            self._last_used_source = 0
        self.clear_pending_clipboard()
        self._peer_cache = folder_sync.PeerCache()
        self._close_import_report()
        self.vault_key = None
        self.saved = []
        self.removed_entry = None
        self.undo_remove_button.hide()
        self.revealed_names.clear()
        self.breach_counts.clear()
        self._breach_check_running = False
        if hasattr(self, "check_breaches_button"):
            self.check_breaches_button.set_sensitive(True)
        self.locked = vault_path().exists() or saved_passwords_path().exists()
        self._refresh_saved_rows()
        if self.showing_saved:
            self.current = ""
            self.buffer.set_text("")
            self.copy_button.set_sensitive(False)
            self.strength.set_text(_("Result"))
            self.bits.set_text(_("Waiting to generate"))
            self.meter.set_fraction(0)
            self.showing_saved = False
            self.save_ready = False
            self.save_button.set_sensitive(False)
        self.status.set_text(_("Saved passwords are locked."))
        self._update_lock_button()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def on_copy_text(self, text: str) -> None:
        if not text:
            return
        self._note_activity()
        copied = False
        # On Windows, GTK Clipboard.set_text often looks successful but does not
        # put text on the system clipboard other apps paste from. Prefer Win32.
        if sys.platform == "win32":
            copied = generator.copy_with_windows(text)
        if not copied and copy_with_xclip(text):
            copied = True
        if not copied:
            try:
                clipboard = self.gtk.Clipboard.get(self.gdk.SELECTION_CLIPBOARD)
                clipboard.set_text(text, -1)
                clipboard.store()
                copied = True
            except Exception:
                copied = False
        if not copied and sys.platform != "win32":
            copied = generator.copy_with_windows(text)
        if copied:
            self._schedule_clipboard_clear(text)
            seconds = self.preferences.clipboard_clear_seconds
            if seconds:
                message = ngettext(
                    "Copied. Clipboard clears in {seconds} second.", "Copied. Clipboard clears in {seconds} seconds.", seconds
                ).format(seconds=seconds)
            else:
                message = _("Copied.")
        else:
            message = _("Copy failed.")
        self.status.set_text(message)
        if self.section == "saved" and self.vault_key is not None:
            self.manager_message.set_text(message)
            self.manager_message.show()
        if self.section == "settings":
            self._sync_note(message)

    def on_copy_saved_secret(self, item: SavedPassword, text: str) -> None:
        """Copy a field from a saved entry and mark that entry as recently used.

        The stamp is kept in memory and saved with the next change, at lock or quit,
        or within LAST_USED_FLUSH_SECONDS, so copying does not rewrite the vault
        (and wake every synced device) each time.
        """
        self.on_copy_text(text)
        if self.vault_key is None or not text:
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            return
        self.saved = touch_last_used(self.saved, current)
        self._last_used_pending = True
        self._arm_last_used_flush()
        if self.saved_sort_mode == SAVED_SORT_RECENT:
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def _arm_last_used_flush(self) -> None:
        from gi.repository import GLib

        if not self._last_used_source:
            self._last_used_source = GLib.timeout_add_seconds(LAST_USED_FLUSH_SECONDS, self._last_used_timer)

    def _last_used_timer(self) -> bool:
        self._last_used_source = 0
        if self._open_modal_windows():
            # A dialog's caller writes with the list it read before; try again later.
            self._arm_last_used_flush()
            return False
        self.flush_last_used()
        return False

    def flush_last_used(self) -> None:
        """Save "last used" stamps kept in memory. Any vault write saves them too."""
        if not self._last_used_pending or self.vault_key is None:
            return
        self._last_used_pending = False
        try:
            self._commit_vault(self.saved)
        except VaultChangedError:
            pass  # The file changed elsewhere and was reloaded; these stamps are dropped.
        except (OSError, ValueError):
            self._last_used_pending = True

    def _prepare_new_save(self, label, passwords):
        names = [label] if len(passwords) == 1 else [f"{label} {i}" for i in range(1, len(passwords) + 1)]
        targets = {name_key(name) for name in names}
        conflicts = [item.name for item in self.saved if name_key(item.name) in targets]
        confirmed = False
        if conflicts:
            dialog = self.gtk.MessageDialog(transient_for=self.window, modal=True,
                message_type=self.gtk.MessageType.WARNING, buttons=self.gtk.ButtonsType.NONE,
                text=_("Replace existing password?"))
            dialog.format_secondary_text(_("Already saved: ") + ", ".join(conflicts) +
                _("\n\nReplace only the password with the generated value? Account details stay unchanged. The old password stays under Previous. Update the website separately."))
            dialog.add_button(_("Cancel"), self.gtk.ResponseType.CANCEL)
            dialog.add_button(_("Replace password"), self.gtk.ResponseType.OK)
            dialog.set_default_response(self.gtk.ResponseType.CANCEL)
            self._match_dialog(dialog)
            confirmed = dialog.run() == self.gtk.ResponseType.OK
            dialog.destroy()
            if not confirmed:
                return None
        return remember_named(self.saved, label, passwords, replace_existing=confirmed)

    def _show_save_error(self, message: str) -> None:
        dialog = self.gtk.MessageDialog(transient_for=self.window, modal=True,
            message_type=self.gtk.MessageType.WARNING, buttons=self.gtk.ButtonsType.CLOSE,
            text=_("Password not saved"))
        dialog.format_secondary_text(message)
        self._match_dialog(dialog)
        dialog.run()
        dialog.destroy()

    def on_save_to_vault(self, _button) -> None:
        if not self.save_ready or not self.current or self.showing_saved:
            return
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Save to Vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Save"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        dialog.set_default_size(400, -1)
        area = dialog.get_content_area()
        area.set_spacing(12)
        area.set_border_width(20)
        caption = gtk.Label(label=_("Name this password"), xalign=0)
        area.pack_start(caption, False, False, 0)
        entry = gtk.Entry()
        entry.set_placeholder_text(_("Email, bank, router"))
        label_control(caption, entry)
        entry.set_max_length(MAX_NAME_LENGTH)
        entry.set_activates_default(True)
        area.pack_start(entry, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        name = entry.get_text()
        dialog.destroy()
        if response == gtk.ResponseType.OK:
            self.name_entry.set_text(name)
            self.on_save(None)

    def on_save(self, _button) -> None:
        if not self.save_ready or not self.current or self.showing_saved:
            self.status.set_text(_("Generate a password. Name it, then save it."))
            return
        fresh = [line for line in self.current.splitlines() if line]
        try:
            label = clean_name(self.name_entry.get_text())
        except ValueError as exc:
            self.status.set_text(str(exc))
            return
        if not self._ensure_vault_key():
            return
        try:
            updated = self._prepare_new_save(label, fresh)
            if updated is None:
                return
            self._commit_vault(updated)
        except ValueError as exc:
            self._show_save_error(str(exc))
            self.status.set_text(str(exc))
            return
        except OSError:
            self.status.set_text(_("Could not save the password."))
            return
        self.saved = updated
        self.locked = False
        self.find_entry.set_text("")
        self.status.set_text(_("Saved as {label}.").format(label=label))
        self.show_section("saved")
        self.manager_message.set_text(_("Saved as {label}.").format(label=label))
        self.manager_message.show()

    def on_remove(self, name: str) -> None:
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        if not self._confirm_remove(name):
            return
        try:
            updated = remove_entry(self.saved, current)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            return
        except OSError:
            self.status.set_text(_("Could not remove the saved password."))
            return
        self.saved = updated
        self.removed_entry = current
        self.revealed_names.discard(name)
        self.showing_saved = False
        self._refresh_saved_rows()
        message = _("Removed \"{name}\". Undo to put it back.").format(name=current.name)
        self.status.set_text(message)
        self.manager_message.set_text(message)
        self.manager_message.show()
        self.undo_remove_button.show()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def on_undo_remove(self, *_args) -> None:
        """Restore the last removed Saved entry."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        item = self.removed_entry
        if item is None:
            self.status.set_text(_("Nothing to undo."))
            self.undo_remove_button.hide()
            return
        try:
            updated = restore_removed_entry(self.saved, item)
            self._commit_vault(updated)
        except (OSError, ValueError) as exc:
            self.status.set_text(str(exc) or _("Could not restore that entry."))
            return
        self.saved = updated
        restored = updated[0]
        self.removed_entry = None
        self.undo_remove_button.hide()
        message = _("Restored \"{name}\".").format(name=restored.name)
        self.status.set_text(message)
        self.manager_message.set_text(message)
        self.manager_message.show()
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def _confirm_remove(self, name: str) -> bool:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Remove saved password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        remove = dialog.add_button(_("Remove"), gtk.ResponseType.OK)
        remove.get_style_context().add_class("primary")
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        label = gtk.Label(
            label=_("Remove \"{name}\" from this computer? You can Undo in Vault.").format(name=name),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response == gtk.ResponseType.OK

    def on_add_password(self, *_args) -> None:
        """Add a password manually without generating one first."""
        self._note_activity()
        if not self._ensure_vault_key():
            return
        blank = SavedPassword("", "")
        created = self._edit_entry_dialog(blank, title=_("Add password"), require_password=True)
        if created is None:
            return
        stamp = utc_now()
        created = replace(created, created=stamp, modified=stamp)
        try:
            updated = upsert_entry(self.saved, created)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            if self.section == "saved":
                self.manager_message.set_text(str(exc))
                self.manager_message.show()
            return
        except OSError:
            self.status.set_text(_("Could not save the password."))
            return
        self.saved = updated
        self.locked = False
        self._update_lock_button()
        message = _("Saved {name}.").format(name=created.name)
        self.status.set_text(message)
        self.show_section("saved")
        self.manager_message.set_text(message)
        self.manager_message.show()

    def on_edit_entry(self, item: SavedPassword) -> None:
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        edited = self._edit_entry_dialog(item)
        if edited is None:
            return
        if edited.password != item.password:
            edited = with_changed_password(
                replace(
                    item,
                    name=edited.name,
                    username=edited.username,
                    url=edited.url,
                    notes=edited.notes,
                    category=edited.category,
                    favorite=edited.favorite,
                    archived=edited.archived,
                    last_used=edited.last_used,
                    extras=dict(edited.extras),
                ),
                edited.password,
            )
        try:
            updated = upsert_entry(self.saved, edited, previous_name=item.name)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            self.manager_message.set_text(str(exc))
            self.manager_message.show()
            return
        except OSError:
            self.status.set_text(_("Could not save the changes."))
            return
        if item.name in self.revealed_names and edited.name != item.name:
            self.revealed_names.discard(item.name)
            self.revealed_names.add(edited.name)
        self.saved = updated
        self._refresh_saved_rows()
        self.status.set_text(_("Updated {name}.").format(name=edited.name))
        self.manager_message.set_text(_("Updated {name}.").format(name=edited.name))
        self.manager_message.show()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def _edit_entry_dialog(
        self,
        item: SavedPassword,
        *,
        title: str = _("Edit saved password"),
        require_password: bool = False,
    ) -> SavedPassword | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=title, transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Save"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        dialog.set_default_size(620, 680)
        dialog.set_resizable(True)
        scroll = gtk.ScrolledWindow()
        scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        content = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        scroll.add(content)
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)

        def field(caption: str, value: str, *, password: bool = False, multiline: bool = False):
            box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
            label = gtk.Label(label=caption, xalign=0)
            box.pack_start(label, False, False, 0)
            if multiline:
                view = gtk.TextView()
                view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
                view.get_buffer().set_text(value)
                view.set_size_request(-1, 72)
                label_control(label, view)
                box.pack_start(view, False, False, 0)
                content.pack_start(box, False, False, 0)
                return view
            entry = gtk.Entry()
            entry.set_text(value)
            label_control(label, entry)
            if password:
                entry.set_visibility(False)
                entry.set_input_purpose(gtk.InputPurpose.PASSWORD)
            box.pack_start(entry, False, False, 0)
            content.pack_start(box, False, False, 0)
            return entry

        name_entry = field(_("Name"), item.name)
        username_entry = field(_("Username"), item.username)
        url_entry = field(_("URL"), item.url)
        password_entry = field(_("Password"), item.password, password=True)
        reveal = gtk.CheckButton(label=_("Show password"))
        reveal.connect("toggled", lambda button: password_entry.set_visibility(button.get_active()))
        content.pack_start(reveal, False, False, 0)
        totp_entry = field(_("Two-factor key (TOTP)"), entry_totp_text(item), password=True)
        totp_entry.set_max_length(MAX_TOTP_LENGTH)
        totp_hint = gtk.Label(
            label=_("Optional. Paste the setup key or otpauth:// link a site shows when you turn on "
            "two-factor sign-in, and this entry shows its one-time codes."),
            xalign=0,
        )
        totp_hint.set_line_wrap(True)
        totp_hint.get_style_context().add_class("hint")
        content.pack_start(totp_hint, False, False, 0)
        category_entry = field(_("Category"), item.category)
        presets = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=6)
        for label in DEFAULT_CATEGORIES:
            chip = gtk.Button(label=label)
            chip.get_style_context().add_class("secondary")
            chip.connect(
                "clicked",
                lambda *_args, chosen=label: category_entry.set_text(chosen),
            )
            presets.pack_start(chip, False, False, 0)
        scroller = gtk.ScrolledWindow()
        scroller.set_policy(gtk.PolicyType.AUTOMATIC, gtk.PolicyType.NEVER)
        scroller.add(presets)
        content.pack_start(scroller, False, False, 0)
        notes_view = field(_("Notes"), item.notes, multiline=True)
        favorite = gtk.CheckButton(label=_("Favorite"))
        favorite.set_active(item.favorite)
        content.pack_start(favorite, False, False, 0)
        archived = gtk.CheckButton(label=_("Archived"))
        archived.set_active(item.archived)
        content.pack_start(archived, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        name_entry.grab_focus()
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            buffer = notes_view.get_buffer()
            notes = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
            try:
                raw_password = password_entry.get_text()
                if require_password and not raw_password.strip():
                    raise ValueError(_("Enter a password to save."))
                extras = dict(item.extras)
                totp_text = clean_totp(totp_entry.get_text())
                if totp_text:
                    extras[TOTP_KEY] = totp_text
                else:
                    extras.pop(TOTP_KEY, None)
                edited = SavedPassword(
                    clean_name(name_entry.get_text()),
                    _password_line(raw_password),
                    username=clean_username(username_entry.get_text()),
                    url=clean_url(url_entry.get_text()),
                    notes=clean_notes(notes),
                    category=clean_category(category_entry.get_text()),
                    favorite=favorite.get_active(),
                    archived=archived.get_active(),
                    created=item.created,
                    modified=item.modified,
                    last_used=item.last_used,
                    history=item.history,
                    extras=extras,
                )
            except ValueError as exc:
                problem.set_text(str(exc))
                continue
            if any(
                name_key(entry.name) == name_key(edited.name) and entry.name != item.name for entry in self.saved
            ):
                problem.set_text(_("Another saved password already uses that name."))
                continue
            dialog.destroy()
            return edited


if __name__ == "__main__":
    # Modules that import password_app lazily (folder_sync) must get this running
    # copy, not a second one loaded from the same file.
    sys.modules.setdefault("password_app", sys.modules[__name__])
    main()
