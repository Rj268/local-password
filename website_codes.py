"""Setting up website codes (two-factor sign-in) from a QR code or link. No I/O.

A site shows a QR code that holds an otpauth:// link with the key, the site's
name and the account. This module reads that link, suggests which saved login
it belongs to, and saves it. It also reads the QR codes Google Authenticator
shows to move all its codes at once (otpauth-migration://), whose layout is
not published by Google and is described in docs/WEBSITE_CODES.md.

Android (WebsiteCodes.kt) and iPhone (WebsiteCodes.swift) have the same rules,
and code_vectors.json pins them for all three.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass, field, replace
from urllib.parse import quote, unquote, urlsplit

from i18n import _
from recovery_words import is_recovery_words
from totp import MAX_TOTP_LENGTH, TOTP_KEY, clean_totp, entry_totp, parse_totp
from vault_model import (
    MAX_NAME_LENGTH,
    MAX_USERNAME_LENGTH,
    SavedPassword,
    clean_name,
    clean_username,
    name_key,
    numbered_name,
    utc_now,
)

LINK_PREFIX = "otpauth://"
EXPORT_PREFIX = "otpauth-migration://"
# One QR code holds under 3 KB; this leaves room for a link pasted by hand.
MAX_SCAN_LENGTH = 8000
MAX_EXPORT_CODES = 200
_ALGORITHMS = {0: "SHA1", 1: "SHA1", 2: "SHA256", 3: "SHA512"}
_DIGITS = {0: 6, 1: 6, 2: 8}
_TOTP_TYPES = (0, 2)
# Parts of a host name that say nothing about whose site it is.
_PLAIN_LABELS = frozenset({"www", "accounts", "account", "login", "auth", "signin", "app", "my", "id", "co", "com", "org", "net"})


@dataclass(frozen=True)
class CodeSetup:
    """One code to save: the stored key or link, and whose it is."""

    stored: str
    issuer: str = ""
    account: str = ""

    @property
    def title(self) -> str:
        return self.issuer or self.account


@dataclass(frozen=True)
class Export:
    """One of the QR codes Google Authenticator shows; a big export is split over several."""

    setups: tuple[CodeSetup, ...]
    skipped: int = 0
    batch_id: int = 0
    index: int = 0
    size: int = 1


@dataclass(frozen=True)
class Placement:
    """Where one brought-in code goes: into a saved login, into a new one, or nowhere because it is there already."""

    setup: CodeSetup
    name: str
    is_new: bool = False
    already: bool = False


@dataclass
class ExportCollector:
    """The parts of a split export scanned so far."""

    parts: dict[int, Export] = field(default_factory=dict)
    batch_id: int = 0
    size: int = 0

    def add(self, part: Export) -> None:
        if self.parts and (part.batch_id != self.batch_id or part.size != self.size):
            # A new export was started in Google Authenticator: begin again with it.
            self.parts.clear()
        self.batch_id, self.size = part.batch_id, part.size
        self.parts[part.index] = part

    @property
    def complete(self) -> bool:
        return bool(self.parts) and len(self.parts) >= self.size

    @property
    def missing(self) -> int:
        return max(self.size - len(self.parts), 0)

    @property
    def setups(self) -> list[CodeSetup]:
        return [setup for index in sorted(self.parts) for setup in self.parts[index].setups]

    @property
    def skipped(self) -> int:
        return sum(part.skipped for part in self.parts.values())


def _not_a_code() -> ValueError:
    return ValueError(_("That QR code is not for two-factor sign-in. Scan the one the site shows when you turn it on."))


def _one_line(text: str, limit: int) -> str:
    """Text from a QR code made safe to show and save: one line, no control characters, cut to fit."""
    kept = "".join(" " if unicodedata.category(character) in ("Cc", "Cf", "Zl", "Zp") else character for character in text)
    return " ".join(kept.split())[:limit].rstrip()


def _setup(stored: str, issuer: str, account: str) -> CodeSetup:
    return CodeSetup(stored, _one_line(issuer, MAX_NAME_LENGTH), _one_line(account, MAX_USERNAME_LENGTH))


def read_setup(text: str) -> CodeSetup | Export:
    """What a scanned QR code, tapped link or typed key sets up. Raises ValueError with words for the user."""
    value = text.strip()
    lowered = value.lower()
    if not value or len(value) > MAX_SCAN_LENGTH:
        raise _not_a_code()
    if lowered.startswith(EXPORT_PREFIX):
        return read_export(value)
    if not lowered.startswith(LINK_PREFIX):
        if ":" in value:
            raise _not_a_code()
        return CodeSetup(clean_totp(value))
    if lowered.startswith(LINK_PREFIX + "hotp"):
        raise ValueError(_("This site uses counter-based codes, which Local Password does not support."))
    parse_totp(value)
    return _labelled(value)


def _labelled(link: str) -> CodeSetup:
    rest = link[len(LINK_PREFIX) :].split("#", 1)[0]
    path, _mark, query = rest.partition("?")
    label = unquote(path.partition("/")[2])
    named, colon, account = label.partition(":")
    issuer = ""
    for pair in query.split("&"):
        key, _equals, value = pair.partition("=")
        if key.lower() == "issuer" and value:
            issuer = unquote(value.replace("+", " "))
    if not colon:
        named, account = "", label
    return _setup(clean_totp(link), issuer.strip() or named, account)


def make_link(secret: bytes, issuer: str, account: str, algorithm: str = "SHA1", digits: int = 6) -> str:
    """An otpauth link for a key, shortened to fit by leaving out names."""
    key = base64.b32encode(secret).decode("ascii").rstrip("=")
    options = f"secret={key}"
    if algorithm != "SHA1":
        options += f"&algorithm={algorithm}"
    if digits != 6:
        options += f"&digits={digits}"
    label = quote(account, safe="@")
    full = options
    if issuer:
        label = f"{quote(issuer, safe='')}:{label}"
        full += f"&issuer={quote(issuer, safe='')}"
    link = f"otpauth://totp/{label}?{full}"
    return link if len(link) <= MAX_TOTP_LENGTH else f"otpauth://totp/?{options}"


# --- Google Authenticator's export -----------------------------------------


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if at >= len(data) or shift > 63:
            raise ValueError
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value & 0xFFFFFFFFFFFFFFFF, at
        shift += 7


def _fields(data: bytes) -> list[tuple[int, int | bytes]]:
    """The fields of one protobuf message: whole numbers and byte strings."""
    found: list[tuple[int, int | bytes]] = []
    at = 0
    while at < len(data):
        tag, at = _varint(data, at)
        number, kind = tag >> 3, tag & 7
        if kind == 0:
            value, at = _varint(data, at)
            found.append((number, value))
            continue
        if kind == 2:
            length, at = _varint(data, at)
        elif kind in (1, 5):
            length = 8 if kind == 1 else 4
        else:
            raise ValueError
        if length > len(data) - at:
            raise ValueError
        if kind == 2:
            found.append((number, data[at : at + length]))
        at += length
    return found


def _small(value: int | bytes) -> int:
    if not isinstance(value, int):
        raise ValueError
    # Negative int32 values are written as 64-bit ones.
    return value - (1 << 64) if value >= 1 << 63 else value


def _bytes(value: int | bytes) -> bytes:
    if not isinstance(value, bytes):
        raise ValueError
    return value


def _exported(row: bytes) -> CodeSetup | None:
    """One code, or None for a kind Local Password cannot show (counter-based, or MD5)."""
    secret, name, issuer = b"", "", ""
    algorithm = digits = kind = 0
    for number, value in _fields(row):
        if number == 1:
            secret = _bytes(value)
        elif number == 2:
            name = _bytes(value).decode("utf-8")
        elif number == 3:
            issuer = _bytes(value).decode("utf-8")
        elif number == 4:
            algorithm = _small(value)
        elif number == 5:
            digits = _small(value)
        elif number == 6:
            kind = _small(value)
    if kind not in _TOTP_TYPES or algorithm not in _ALGORITHMS or digits not in _DIGITS:
        return None
    named, colon, account = name.partition(":")
    if colon and (not issuer or named.strip().casefold() == issuer.strip().casefold()):
        issuer, name = issuer or named, account
    issuer, name = _one_line(issuer, MAX_NAME_LENGTH), _one_line(name, MAX_USERNAME_LENGTH)
    link = make_link(secret, issuer, name, _ALGORITHMS[algorithm], _DIGITS[digits])
    try:
        parse_totp(link)
    except ValueError:
        return None
    return CodeSetup(link, issuer, name)


def read_export(link: str) -> Export:
    """The codes in one Google Authenticator export QR code."""
    damaged = ValueError(_("That Google Authenticator QR code could not be read. Show it again there and scan it once more."))
    query = urlsplit(link).query
    data = ""
    for pair in query.split("&"):
        key, _equals, value = pair.partition("=")
        if key.lower() == "data":
            # Some readers leave the base64 as it is, with + for itself rather than for a space.
            data = unquote(value).replace(" ", "+").replace("-", "+").replace("_", "/").rstrip("=")
    try:
        if not data or not re.fullmatch(r"[A-Za-z0-9+/]+", data):
            raise ValueError
        payload = _fields(base64.b64decode(data + "=" * (-len(data) % 4), validate=True))
        setups: list[CodeSetup] = []
        skipped = batch_id = index = 0
        size = 1
        for number, part in payload:
            if number == 1:
                setup = _exported(_bytes(part))
                if setup is None:
                    skipped += 1
                else:
                    setups.append(setup)
            elif number == 3:
                size = _small(part)
            elif number == 4:
                index = _small(part)
            elif number == 5:
                batch_id = _small(part)
    except (ValueError, binascii.Error) as exc:
        raise damaged from exc
    size = max(size, 1)
    if not setups and not skipped or len(setups) > MAX_EXPORT_CODES or size > 100 or not 0 <= index < size:
        raise damaged
    return Export(tuple(setups), skipped, batch_id, index, size)


# --- Which login a code belongs to ------------------------------------------


def _squeezed(text: str) -> str:
    """Letters and digits only, in lower case: "Git Hub" and "github" are one name."""
    return "".join(character for character in unicodedata.normalize("NFKC", text).lower() if character.isalnum())


def _host_labels(text: str) -> set[str]:
    """The telling parts of a web address: {"github"} for https://www.github.com/login."""
    value = text.strip().lower()
    if not value or any(character.isspace() for character in value):
        return set()
    rest = value.split("://", 1)[-1]
    host = re.split(r"[/?#]", rest, maxsplit=1)[0].rsplit("@", 1)[-1].split(":", 1)[0].strip(".")
    labels = host.split(".")
    if len(labels) < 2 or labels[-1].isdigit():
        return set()
    return {_squeezed(label) for label in labels[:-1]} - _PLAIN_LABELS - {""}


def _site_strength(item: SavedPassword, setup: CodeSetup) -> int:
    """How surely this login is for the code's site: 2 the same, 1 a longer name that starts with it, 0 no."""
    issuer = _squeezed(setup.issuer)
    if not issuer:
        return 0
    wanted = {issuer} | _host_labels(setup.issuer)
    if _squeezed(item.name) in wanted or _host_labels(item.url) & wanted or _host_labels(item.name) & wanted:
        return 2
    words = item.name.split()
    return int(any(_squeezed(" ".join(words[:count])) == issuer for count in range(1, len(words))))


def _same_account(item: SavedPassword, setup: CodeSetup) -> bool:
    account = setup.account.strip().casefold()
    return bool(account) and item.username.strip().casefold() == account


def _can_hold(item: SavedPassword) -> bool:
    return not item.archived and not is_recovery_words(item)


def logins_for(items: list[SavedPassword], setup: CodeSetup) -> list[SavedPassword]:
    """Every login a code can go into, the likeliest first and the rest by name."""

    def order(item: SavedPassword) -> tuple:
        strength = _site_strength(item, setup)
        return (-strength, not (strength and _same_account(item, setup)), name_key(item.name))

    return sorted((item for item in items if _can_hold(item)), key=order)


def suggested(items: list[SavedPassword], setup: CodeSetup) -> SavedPassword | None:
    """The one login this code is most likely for, or None when there is none or it is a toss-up."""
    ranked = [
        (_same_account(item, setup), strength, item)
        for item in items
        if _can_hold(item) and (strength := _site_strength(item, setup))
    ]
    if not ranked:
        return None
    best = max(rank[:2] for rank in ranked)
    first = [item for same, strength, item in ranked if (same, strength) == best]
    return first[0] if len(first) == 1 else None


def new_login_name(items: list[SavedPassword], setup: CodeSetup) -> str:
    base = clean_name((setup.title or _("Website code"))[:MAX_NAME_LENGTH])
    keys = {name_key(item.name) for item in items}
    return base if name_key(base) not in keys else numbered_name(base, keys)


def with_code(
    items: list[SavedPassword], setup: CodeSetup, name: str | None = None, now: str | None = None
) -> tuple[list[SavedPassword], str]:
    """Items with the code saved in the login called name, or in a new login; and that login's name.

    The changed or new login comes first, as edits do.
    """
    now = now or utc_now()
    stored = clean_totp(setup.stored)
    if name is None:
        entry = SavedPassword(
            new_login_name(items, setup), "", username=clean_username(setup.account),
            created=now, modified=now, extras={TOTP_KEY: stored},
        )
        return [entry, *items], entry.name
    existing = next((item for item in items if item.name == name), None)
    if existing is None:
        raise ValueError(_("That login is gone."))
    changed = replace(existing, extras={**existing.extras, TOTP_KEY: stored}, modified=now)
    return [changed, *(item for item in items if item is not existing)], existing.name


def _same_code(item: SavedPassword, setup: CodeSetup) -> bool:
    saved = entry_totp(item.extras)
    return saved is not None and saved == parse_totp(setup.stored)


def place_all(items: list[SavedPassword], setups: list[CodeSetup]) -> list[Placement]:
    """Where each brought-in code goes, without asking about each one.

    A code joins a login only when it is clearly the one: the same site, the
    same or no user name, and no code yet. Anything less sure becomes a new
    login, so no code that is already saved is ever replaced.
    """
    placed: list[Placement] = []
    names = list(items)
    filled: set[str] = set()
    seen: list[CodeSetup] = []
    for setup in setups:
        config = parse_totp(setup.stored)
        saved = next((item for item in items if _same_code(item, setup)), None)
        if saved is not None:
            placed.append(Placement(setup, saved.name, already=True))
            continue
        if any(parse_totp(other.stored) == config for other in seen):
            continue
        seen.append(setup)
        free = [
            item for item in items
            if item.name not in filled and not isinstance(item.extras.get(TOTP_KEY), str)
            and (not item.username.strip() or not setup.account or _same_account(item, setup))
        ]
        match = suggested(free, setup)
        if match is not None:
            filled.add(match.name)
            placed.append(Placement(setup, match.name))
            continue
        name = new_login_name(names, setup)
        names.append(SavedPassword(name, ""))
        placed.append(Placement(setup, name, is_new=True))
    return placed


def with_placed(items: list[SavedPassword], placed: list[Placement], now: str | None = None) -> list[SavedPassword]:
    """Items with every code from place_all saved."""
    now = now or utc_now()
    result = list(items)
    for place in placed:
        if not place.already:
            result, _name = with_code(result, place.setup, None if place.is_new else place.name, now)
    return result


def code_logins(items: list[SavedPassword], query: str = "") -> list[SavedPassword]:
    """The logins the Codes view lists: not archived, with a code this version can show, by name."""
    from vault_entries import entry_matches

    found = [item for item in items if not item.archived and entry_totp(item.extras) is not None and entry_matches(item, query)]
    return sorted(found, key=lambda item: (name_key(item.name), item.name))
