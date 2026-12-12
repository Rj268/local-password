"""Weak, reused, stale, and breached checks for saved entries. No I/O."""

from __future__ import annotations

import weakref
from datetime import date

import random_password_generator as generator
from breach_check import password_sha1_hex
from i18n import _, ngettext
from recovery_words import holds_password, password_entries
from vault_model import SavedPassword, active_saved_entries, stamp_date, utc_now

STALE_PASSWORD_DAYS = 180

_TIER_LABELS = {
    "Very weak": _("Very weak"),
    "Weak": _("Weak"),
    "Fair": _("Fair"),
    "Strong": _("Strong"),
    "Very strong": _("Very strong"),
}


def tier_label(tier: str) -> str:
    """Display text for a strength tier; the English tier stays the key for styles and logic."""
    return _TIER_LABELS.get(tier, tier)


def reused_password_groups(items: list[SavedPassword]) -> dict[str, list[str]]:
    """Map a password to the entry names that share it, only when reused. Recovery words are left out."""
    groups: dict[str, list[str]] = {}
    for item in password_entries(items):
        groups.setdefault(item.password, []).append(item.name)
    return {password: names for password, names in groups.items() if len(names) > 1}


def reuse_warning_for(item: SavedPassword, items: list[SavedPassword]) -> str:
    """Short note when this entry's password is also used elsewhere."""
    return _reuse_message(HealthIndex(items).reused_with(item))


def _reuse_message(others: list[str]) -> str:
    if not others:
        return ""
    if len(others) == 1:
        return _("Same password as {name}.").format(name=others[0])
    if len(others) == 2:
        return _("Same password as {first} and {second}.").format(first=others[0], second=others[1])
    return ngettext(
        "Same password as {count} other saved entry.", "Same password as {count} other saved entries.", len(others)
    ).format(count=len(others))


# Random passwords can contain short words or runs by chance, which costs a
# 12-character one up to about 20 of its 79 bits, so the pattern estimate only
# overrides the character-class one when it finds the password easy to guess.
# The line is the one a new vault passphrase must clear.
PATTERN_WEAK_BITS = generator.PASSPHRASE_MIN_BITS


def _strength(password: str) -> tuple[float, bool]:
    """Bits for the health checks, and whether a guessable pattern set them."""
    charset = generator.password_strength_bits(password)
    pattern = generator.estimate_guess_bits(password)
    if pattern < PATTERN_WEAK_BITS and pattern < charset:
        return pattern, True
    return charset, False


# The pattern estimate costs about half a millisecond, and every refresh checks
# every entry. Results are kept per entry object (entries are frozen) and hold no
# password text; each one is dropped when its entry is freed, as on lock.
_strength_by_entry: dict[int, tuple[weakref.ref, tuple[float, bool]]] = {}


def _entry_strength(item: SavedPassword) -> tuple[float, bool]:
    key = id(item)
    cached = _strength_by_entry.get(key)
    if cached is not None and cached[0]() is item:
        return cached[1]
    result = _strength(item.password)

    def forget(_ref: weakref.ref, key: int = key) -> None:
        _strength_by_entry.pop(key, None)

    _strength_by_entry[key] = (weakref.ref(item, forget), result)
    return result


def entry_strength_bits(password: str) -> float:
    """Estimate bits for a saved password from its character classes, lowered when
    it is built from a common password, word, keyboard run, sequence, year or repeat."""
    return _strength(password)[0]


def entry_is_weak(password: str) -> bool:
    """True when the estimate stays under the strong line (about 75 bits)."""
    return entry_strength_bits(password) < generator.STRONG_ENTROPY_BITS


def saved_entry_is_weak(item: SavedPassword) -> bool:
    """entry_is_weak for a saved entry, reusing the estimate while the entry lives."""
    return _entry_strength(item)[0] < generator.STRONG_ENTROPY_BITS


def strength_warning_for(item: SavedPassword) -> str:
    """Short note when this entry's password is under the strong line; none without a password."""
    if not holds_password(item):
        return ""
    bits, patterned = _entry_strength(item)
    if bits >= generator.STRONG_ENTROPY_BITS:
        return ""
    tier = tier_label(generator.strength_tier(bits))
    if patterned:
        return _("{tier} password (about {bits} bits): it follows a common password or pattern.").format(tier=tier, bits=round(bits))
    return _("{tier} password (about {bits} bits).").format(tier=tier, bits=round(bits))


def weak_password_names(items: list[SavedPassword]) -> list[str]:
    """Names of entries whose passwords stay under the strong line."""
    return [item.name for item in password_entries(items) if saved_entry_is_weak(item)]


def _parse_stamp_day(stamp: str) -> date | None:
    """Parse YYYY-MM-DD from an ISO stamp, or None when missing or invalid."""
    day = stamp_date(stamp)
    if not day:
        return None
    try:
        return date.fromisoformat(day)
    except ValueError:
        return None


def entry_changed_day(item: SavedPassword) -> date | None:
    """Day the password was last changed, falling back to created."""
    return _parse_stamp_day(item.modified) or _parse_stamp_day(item.created)


def entry_is_stale(
    item: SavedPassword,
    *,
    days: int = STALE_PASSWORD_DAYS,
    today: date | None = None,
) -> bool:
    """True when the password has not been changed for at least `days`."""
    changed = entry_changed_day(item)
    if changed is None:
        return False
    ref = today or _parse_stamp_day(utc_now()) or date.today()
    return (ref - changed).days >= days


def stale_warning_for(
    item: SavedPassword,
    *,
    days: int = STALE_PASSWORD_DAYS,
    today: date | None = None,
) -> str:
    """Short note when this entry's password has not been changed recently; none without a password."""
    if not holds_password(item) or not entry_is_stale(item, days=days, today=today):
        return ""
    day = stamp_date(item.modified) or stamp_date(item.created)
    return _("Not changed since {day}.").format(day=day)


def stale_password_names(
    items: list[SavedPassword],
    *,
    days: int = STALE_PASSWORD_DAYS,
    today: date | None = None,
) -> list[str]:
    """Names of entries whose passwords are older than the stale window."""
    return [item.name for item in password_entries(items) if entry_is_stale(item, days=days, today=today)]


class HealthIndex:
    """Weak, reused, stale, and breached checks for one list of entries.

    Reuse groups are built once, so checking every entry is linear rather than
    quadratic. Build one per refresh and let it go out of scope: it refers to
    the same passwords as the list it came from and must not outlive a lock.
    """

    def __init__(
        self,
        items: list[SavedPassword],
        *,
        today: date | None = None,
        breach_counts: dict[str, int] | None = None,
    ) -> None:
        self.today = today or _parse_stamp_day(utc_now()) or date.today()
        self.breach_counts = breach_counts or {}
        self.groups = reused_password_groups(items)

    def reused_with(self, item: SavedPassword) -> list[str]:
        return [name for name in self.groups.get(item.password, ()) if name != item.name]

    def reuse_warning(self, item: SavedPassword) -> str:
        return _reuse_message(self.reused_with(item))

    def breach_count(self, item: SavedPassword) -> int:
        if not self.breach_counts or not holds_password(item):
            return 0
        return self.breach_counts.get(password_sha1_hex(item.password), 0)

    def is_weak(self, item: SavedPassword) -> bool:
        return holds_password(item) and saved_entry_is_weak(item)

    def is_stale(self, item: SavedPassword) -> bool:
        return holds_password(item) and entry_is_stale(item, today=self.today)

    def needs_attention(self, item: SavedPassword) -> bool:
        if not holds_password(item):
            return False
        return (
            self.breach_count(item) > 0
            or self.is_weak(item)
            or bool(self.reused_with(item))
            or self.is_stale(item)
        )


def entry_needs_attention(
    item: SavedPassword,
    items: list[SavedPassword],
    *,
    today: date | None = None,
    breach_counts: dict[str, int] | None = None,
    health: HealthIndex | None = None,
) -> bool:
    """True when the password is weak, reused, stale, or known-breached this session.

    Pass `health`, built from `items`, when checking many entries of one list.
    """
    if health is None:
        health = HealthIndex(items, today=today, breach_counts=breach_counts)
    return health.needs_attention(item)


def password_health_summary(
    items: list[SavedPassword],
    *,
    today: date | None = None,
    breach_counts: dict[str, int] | None = None,
) -> tuple[int, int, int, int, int]:
    """Return (weak, reuse, stale, breached, attention) counts for active entries.

    Archived entries and recovery words are ignored so they do not keep Needs attention lit.
    Breached counts use session results from an optional HIBP check.
    """
    active = password_entries(active_saved_entries(items))
    health = HealthIndex(active, today=today, breach_counts=breach_counts)
    weak_count = reuse_count = stale_count = breached_count = attention_count = 0
    for item in active:
        weak = health.is_weak(item)
        stale = health.is_stale(item)
        breached = health.breach_count(item) > 0
        weak_count += weak
        stale_count += stale
        breached_count += breached
        attention_count += weak or stale or breached or bool(health.reused_with(item))
    reuse_count = len(health.groups)
    return weak_count, reuse_count, stale_count, breached_count, attention_count
