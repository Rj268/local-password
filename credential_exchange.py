"""Logins and passkeys in the FIDO Credential Exchange Format (CXF), version 1. No I/O.

Phones move logins between password managers with this format: iOS and Android hand
the JSON from one app to the other on the device. This module is the reference the
Android (CredentialExchange.kt) and iPhone (CredentialExchange.swift) versions follow;
tools/make_credential_exchange_vectors.py writes the cases all three check. The rules
are in docs/CREDENTIAL_EXCHANGE.md.

Reading keeps what a vault entry can hold: one user name and password, two-step code,
notes, passkeys, favourite, first tag as category, and the website. Everything else
(cards, addresses, documents, extra logins in one item) is counted, not kept.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import passkeys
from i18n import _
from totp import TOTP_KEY, clean_totp, entry_totp
from vault_model import (
    MAX_NAME_LENGTH,
    SavedPassword,
    clean_category,
    clean_name,
    clean_notes,
    clean_url,
    clean_username,
    name_key,
    utc_now,
)

FORMAT_MAJOR = 1
FORMAT_MINOR = 0
EXPORTER_RP_ID = "localpassword.org"
EXPORTER_NAME = "Local Password"
MAX_ITEMS = 5000
MAX_JSON_BYTES = 32 * 1024 * 1024
# Deeper nesting than any real transfer has is refused before parsing.
MAX_DEPTH = 64
# A day of clock difference is allowed on item times; later ones become the import time.
FUTURE_SLACK_SECONDS = 24 * 60 * 60

SKIP_NO_PASSWORD = "no_password"
SKIP_MULTILINE_PASSWORD = "multiline_password"
SKIP_INVALID_FIELD = "invalid_field"
SKIP_NOTHING_TO_KEEP = "nothing_to_keep"


@dataclass(frozen=True)
class SkippedItem:
    """An item left out: its title (maybe empty) and why."""

    title: str
    reason: str
    detail: str = ""


@dataclass(frozen=True)
class ExchangeImport:
    items: list[SavedPassword]
    skipped: tuple[SkippedItem, ...] = ()
    renamed: tuple[tuple[str, str], ...] = ()
    # Credential type (such as "credit-card") to how many were not kept.
    not_kept: tuple[tuple[str, int], ...] = ()


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _from_b64url(text: str) -> bytes:
    if not isinstance(text, str) or not text or any(c not in _B64URL for c in text.rstrip("=")):
        raise ValueError("not base64url")
    stripped = text.rstrip("=")
    return base64.urlsafe_b64decode(stripped + "=" * (-len(stripped) % 4))


_B64URL = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def _iso(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seconds(stamp: str) -> int | None:
    try:
        return int(datetime.strptime(stamp.strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        return None


def _too_deep(text: str) -> bool:
    """True when text nests arrays and objects deeper than MAX_DEPTH (outside strings)."""
    depth = 0
    in_string = escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif character in "]}":
            depth -= 1
    return False


def _item_time(value: object, now: str) -> str:
    """An item's time as stored: its own when it is a sane UNIX time, otherwise the import time."""
    limit = _seconds(now)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or limit is None:
        return now
    if value > limit + FUTURE_SLACK_SECONDS:
        return now
    return _iso(value)


# ---------------------------------------------------------------- export


def _field(value: str, field_type: str) -> dict:
    return {"fieldType": field_type, "value": value}


def _totp_credential(item: SavedPassword) -> dict | None:
    config = entry_totp(item.extras)
    if config is None:
        return None
    return {
        "type": "totp",
        "secret": base64.b32encode(config.secret).decode("ascii").rstrip("="),
        "period": config.period,
        "digits": config.digits,
        "algorithm": config.algorithm.lower(),
    }


def _export_item(item: SavedPassword) -> dict:
    credentials: list[dict] = []
    if item.username or item.password:
        basic: dict = {"type": "basic-auth"}
        if item.username:
            basic["username"] = _field(item.username, "string")
        if item.password:
            basic["password"] = _field(item.password, "concealed-string")
        credentials.append(basic)
    code = _totp_credential(item)
    if code is not None:
        credentials.append(code)
    if item.notes:
        credentials.append({"type": "note", "content": _field(item.notes, "string")})
    for passkey in passkeys.passkeys_of(item.extras):
        credentials.append(
            {
                "type": "passkey",
                "credentialId": passkey["credential_id"],
                "rpId": passkey["rp_id"],
                "username": passkey.get("user_name", ""),
                "userDisplayName": passkey.get("user_display_name", ""),
                "userHandle": passkey.get("user_handle", ""),
                "key": passkey["private_key"],
            }
        )
    out: dict = {
        "id": b64url(hashlib.sha256(item.name.encode("utf-8")).digest()[:16]),
        "title": item.name,
        "credentials": credentials,
    }
    created = _seconds(item.created)
    modified = _seconds(item.modified)
    if created is not None:
        out["creationAt"] = created
    if modified is not None:
        out["modifiedAt"] = modified
    if item.favorite:
        out["favorite"] = True
    if item.url:
        out["scope"] = {"urls": [item.url], "androidApps": []}
    if item.category:
        out["tags"] = [item.category]
    return out


def export_header(items: list[SavedPassword], account_id: bytes, now: str | None = None) -> dict:
    """Every entry, archived ones too, as one CXF account. Password history is not part of CXF."""
    moment = _seconds(now or utc_now()) or 0
    return {
        "version": {"major": FORMAT_MAJOR, "minor": FORMAT_MINOR},
        "exporterRpId": EXPORTER_RP_ID,
        "exporterDisplayName": EXPORTER_NAME,
        "timestamp": moment,
        "accounts": [
            {
                "id": b64url(account_id),
                "username": "",
                "email": "",
                "collections": [],
                "items": [_export_item(item) for item in items],
            }
        ],
    }


# ---------------------------------------------------------------- import


def _unreadable() -> ValueError:
    return ValueError(_("Those logins could not be read. Try the transfer again."))


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _field_value(credential: dict, key: str) -> str:
    field = credential.get(key)
    if isinstance(field, dict):
        return _text(field.get("value"))
    return ""


def _stored_totp(credential: dict) -> str:
    """The two-step code as Local Password stores it, or empty when it can't be used."""
    secret = _text(credential.get("secret")).strip().upper().rstrip("=")
    algorithm = _text(credential.get("algorithm")).upper() or "SHA1"
    digits = credential.get("digits", 6)
    period = credential.get("period", 30)
    if isinstance(digits, bool) or not isinstance(digits, int) or isinstance(period, bool) or not isinstance(period, int):
        return ""
    if algorithm == "SHA1" and digits == 6 and period == 30:
        text = secret
    else:
        text = f"otpauth://totp/?secret={secret}&algorithm={algorithm}&digits={digits}&period={period}"
    try:
        return clean_totp(text)
    except ValueError:
        return ""


def _p256_key(text: str) -> bool:
    try:
        key = serialization.load_der_private_key(_from_b64url(text), password=None)
    except (ValueError, TypeError, binascii.Error):
        return False
    return isinstance(key, ec.EllipticCurvePrivateKey) and isinstance(key.curve, ec.SECP256R1)


def _stored_passkey(credential: dict, created: str) -> dict | None:
    """The passkey as Local Password stores it, or None for one it can't use (only P-256 keys)."""
    try:
        credential_id = b64url(_from_b64url(_text(credential.get("credentialId"))))
        user_handle = b64url(_from_b64url(_text(credential.get("userHandle"))))
        key = b64url(_from_b64url(_text(credential.get("key"))))
    except (ValueError, binascii.Error):
        return None
    rp_id = _text(credential.get("rpId")).strip().lower()
    passkey = {
        "credential_id": credential_id,
        "rp_id": rp_id,
        "rp_name": rp_id,
        "user_handle": user_handle,
        "user_name": " ".join(_text(credential.get("username")).split()),
        "user_display_name": " ".join(_text(credential.get("userDisplayName")).split()),
        "algorithm": passkeys.ES256,
        "private_key": key,
        "created": created,
        "last_used": "",
    }
    if not passkeys.is_valid(passkey) or not _p256_key(key):
        return None
    return passkey


def _unique(label: str, used: set[str], renamed: list[tuple[str, str]]) -> str:
    if name_key(label) not in used:
        return label
    number = 2
    while True:
        suffix = f" ({number})"
        fresh = clean_name(label[: MAX_NAME_LENGTH - len(suffix)].rstrip() + suffix)
        if name_key(fresh) not in used:
            renamed.append((label, fresh))
            return fresh
        number += 1


def read_exchange(text: str, now: str | None = None) -> ExchangeImport:
    """Read a CXF header (the JSON one password manager hands another) into vault entries."""
    moment = now or utc_now()
    if len(text.encode("utf-8")) > MAX_JSON_BYTES:
        raise ValueError(_("That transfer is too large to import."))
    if _too_deep(text):
        raise _unreadable()
    try:
        header = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise _unreadable() from exc
    if not isinstance(header, dict):
        raise _unreadable()
    version = header.get("version")
    if not isinstance(version, dict) or version.get("major") != FORMAT_MAJOR:
        raise ValueError(_("These logins use a newer transfer format. Update Local Password and try again."))
    accounts = header.get("accounts")
    if not isinstance(accounts, list):
        raise _unreadable()
    raw_items = [item for account in accounts for item in _list(_dict(account).get("items")) if isinstance(item, dict)]
    if len(raw_items) > MAX_ITEMS:
        raise ValueError(_("That transfer has more than {count} items.").format(count=MAX_ITEMS))
    items: list[SavedPassword] = []
    skipped: list[SkippedItem] = []
    renamed: list[tuple[str, str]] = []
    not_kept: dict[str, int] = {}
    used: set[str] = set()
    unnamed = 0
    for raw in raw_items:
        title = " ".join(_text(raw.get("title")).split())
        credentials = [c for c in _list(raw.get("credentials")) if isinstance(c, dict)]
        basics = [c for c in credentials if c.get("type") == "basic-auth"]
        codes = [c for c in credentials if c.get("type") == "totp"]
        notes = [c for c in credentials if c.get("type") == "note"]
        keys = [c for c in credentials if c.get("type") == "passkey"]
        for credential in credentials:
            kind = _text(credential.get("type")) or "unknown"
            if kind not in ("basic-auth", "totp", "note", "passkey"):
                not_kept[kind] = not_kept.get(kind, 0) + 1
        if len(basics) > 1:
            not_kept["basic-auth"] = not_kept.get("basic-auth", 0) + len(basics) - 1
        if len(codes) > 1:
            not_kept["totp"] = not_kept.get("totp", 0) + len(codes) - 1
        created = _item_time(raw.get("creationAt"), moment)
        modified = _item_time(raw.get("modifiedAt"), moment)
        saved_keys: list[dict] = []
        for credential in keys:
            passkey = _stored_passkey(credential, created)
            if passkey is None or len(saved_keys) >= passkeys.MAX_PASSKEYS:
                not_kept["passkey"] = not_kept.get("passkey", 0) + 1
            elif all(k["credential_id"] != passkey["credential_id"] for k in saved_keys):
                saved_keys.append(passkey)
        password = _field_value(basics[0], "password") if basics else ""
        if not password and not saved_keys and not any(map(_stored_totp, codes[:1])):
            reason = SKIP_NO_PASSWORD if basics or keys else SKIP_NOTHING_TO_KEEP
            skipped.append(SkippedItem(title, reason))
            continue
        if "\n" in password or "\r" in password:
            skipped.append(SkippedItem(title, SKIP_MULTILINE_PASSWORD))
            continue
        urls = [u for u in _list(_dict(raw.get("scope")).get("urls")) if isinstance(u, str) and u.strip()]
        url = urls[0] if urls else (f"https://{saved_keys[0]['rp_id']}" if saved_keys else "")
        username = _field_value(basics[0], "username") if basics else ""
        if not username and saved_keys:
            username = saved_keys[0]["user_name"]
        tags = [t for t in _list(raw.get("tags")) if isinstance(t, str) and t.strip()]
        extras: dict[str, object] = {}
        if codes:
            code = _stored_totp(codes[0])
            if code:
                extras[TOTP_KEY] = code
            else:
                not_kept["totp"] = not_kept.get("totp", 0) + 1
        if saved_keys:
            extras[passkeys.PASSKEYS_KEY] = saved_keys
        try:
            label = clean_name(title)
        except ValueError:
            try:
                label = clean_name(url) if url else ""
            except ValueError:
                label = ""
            if not label:
                unnamed += 1
                label = clean_name(_("Imported {unnamed}").format(unnamed=unnamed))
        try:
            entry = SavedPassword(
                label,
                password,
                username=clean_username(username),
                url=clean_url(url),
                notes=clean_notes("\n\n".join(_field_value(n, "content") for n in notes if _field_value(n, "content").strip())),
                category=clean_category(tags[0]) if tags else "",
                favorite=raw.get("favorite") is True,
                created=created,
                modified=modified,
                extras=extras,
            )
        except ValueError as exc:
            skipped.append(SkippedItem(title, SKIP_INVALID_FIELD, str(exc)))
            continue
        entry = replace(entry, name=_unique(entry.name, used, renamed))
        used.add(name_key(entry.name))
        items.append(entry)
    return ExchangeImport(items, tuple(skipped), tuple(renamed), tuple(sorted(not_kept.items())))
