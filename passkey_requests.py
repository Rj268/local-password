"""What a website asks for when it creates or uses a passkey, and where a new passkey is saved.

The browser extension passes the page's WebAuthn options as JSON (the same shape as
PublicKeyCredentialCreationOptionsJSON and PublicKeyCredentialRequestOptionsJSON), and
the browser, not the page, tells it the page's origin. The desktop app uses these to
answer; Android's PasskeyRequests.kt does the same for Credential Manager. Nothing here
opens a network connection (see docs/PASSKEYS.md).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass, replace
from pathlib import Path

import passkey_signing
import passkey_sites
import passkeys
from passkey_signing import PasskeyError
from vault_model import SavedPassword, name_key, numbered_name, utc_now

MAX_TEXT_LENGTH = 200
MAX_LISTED_CREDENTIALS = 100
_BASE64 = re.compile(r"[A-Za-z0-9_-]+")
_RULES: passkey_sites.SuffixRules | None = None


@dataclass(frozen=True)
class Create:
    """A website asking to create a passkey."""

    rp_id: str
    rp_name: str
    user_handle: bytes
    user_name: str
    user_display_name: str
    challenge: bytes
    excluded: frozenset[str]
    user_verification: str


@dataclass(frozen=True)
class Get:
    """A website asking to sign in with a passkey. [allowed] is empty when any of the site's passkeys will do."""

    rp_id: str
    challenge: bytes
    allowed: frozenset[str]
    user_verification: str


@dataclass(frozen=True)
class Match:
    """A saved passkey that can answer a sign-in, and the login it belongs to."""

    item_name: str
    passkey: dict


def suffix_rules() -> passkey_sites.SuffixRules:
    """The bundled Public Suffix List, read once."""
    global _RULES
    if _RULES is None:
        from random_password_generator import app_root

        candidates = (app_root() / "public_suffixes.txt", Path(__file__).resolve().parent / "public_suffixes.txt")
        path = next((candidate for candidate in candidates if candidate.is_file()), candidates[-1])
        _RULES = passkey_sites.parse_rules(path.read_text(encoding="utf-8"))
    return _RULES


def decode(text: object) -> bytes:
    """Bytes of a base64url field from a website. Padding and plain base64 are accepted too."""
    if not isinstance(text, str):
        raise PasskeyError("the website sent a value that is not base64url")
    cleaned = text.strip().rstrip("=").replace("+", "-").replace("/", "_")
    if not cleaned or not _BASE64.fullmatch(cleaned):
        raise PasskeyError("the website sent a value that is not base64url")
    try:
        return base64.urlsafe_b64decode(cleaned + "=" * (-len(cleaned) % 4))
    except (binascii.Error, ValueError) as exc:
        raise PasskeyError("the website sent a value that is not base64url") from exc


def _text(value: object) -> str:
    return value[: MAX_TEXT_LENGTH * 2] if isinstance(value, str) else ""


def _credential_ids(listed: object) -> frozenset[str]:
    if not isinstance(listed, list):
        return frozenset()
    ids = set()
    for entry in listed[:MAX_LISTED_CREDENTIALS]:
        if not isinstance(entry, dict) or entry.get("type", "public-key") != "public-key":
            continue
        try:
            ids.add(passkey_signing.b64url(decode(entry.get("id"))))
        except PasskeyError:
            continue  # An unreadable ID cannot match a saved passkey.
    return frozenset(ids)


def _user_verification(value: object) -> str:
    return value if value in ("required", "preferred", "discouraged") else "preferred"


def _checked_rp_id(given: object, origin: str, rules: passkey_sites.SuffixRules) -> str:
    """The site's rp_id ([given], or the origin's own host), checked against [origin]."""
    rp_id = given if isinstance(given, str) and given else passkey_sites.default_rp_id(origin)
    if not rp_id:
        raise PasskeyError("passkeys work only on secure (https) websites")
    if not passkey_sites.rp_id_allowed(rp_id, origin, rules):
        raise PasskeyError(f"this page may not use passkeys for {rp_id}")
    return rp_id


def parse_create(options: object, origin: str, rules: passkey_sites.SuffixRules) -> Create:
    """A create request from [origin]; raises PasskeyError when it can't be answered."""
    if not isinstance(options, dict):
        raise PasskeyError("the website's request could not be read")
    rp, user = options.get("rp"), options.get("user")
    if not isinstance(rp, dict):
        raise PasskeyError("the website did not name itself")
    if not isinstance(user, dict):
        raise PasskeyError("the website did not name the account")
    params = options.get("pubKeyCredParams")
    es256 = not params or (isinstance(params, list) and any(
        isinstance(param, dict) and param.get("type", "public-key") == "public-key"
        and type(param.get("alg")) is int and param["alg"] == passkeys.ES256
        for param in params))
    if not es256:
        raise PasskeyError("the website asked for a kind of passkey Local Password can't make")
    rp_id = _checked_rp_id(rp.get("id"), origin, rules)
    if "id" not in user:
        raise PasskeyError("the website did not give an account ID")
    handle = decode(user["id"])
    if len(handle) > passkey_signing.MAX_USER_HANDLE_BYTES:
        raise PasskeyError("the user handle must be 1 to 64 bytes")
    if "challenge" not in options:
        raise PasskeyError("the request has no challenge")
    selection = options.get("authenticatorSelection")
    verification = selection.get("userVerification") if isinstance(selection, dict) else None
    return Create(
        rp_id=rp_id,
        rp_name=_text(rp.get("name")),
        user_handle=handle,
        user_name=_text(user.get("name")),
        user_display_name=_text(user.get("displayName")),
        challenge=decode(options["challenge"]),
        excluded=_credential_ids(options.get("excludeCredentials")),
        user_verification=_user_verification(verification),
    )


def parse_get(options: object, origin: str, rules: passkey_sites.SuffixRules) -> Get:
    """A sign-in request from [origin]; raises PasskeyError when it can't be answered."""
    if not isinstance(options, dict):
        raise PasskeyError("the website's request could not be read")
    rp_id = _checked_rp_id(options.get("rpId"), origin, rules)
    if "challenge" not in options:
        raise PasskeyError("the request has no challenge")
    return Get(rp_id, decode(options["challenge"]), _credential_ids(options.get("allowCredentials")),
               _user_verification(options.get("userVerification")))


def _active(items: list[SavedPassword]) -> list[SavedPassword]:
    return [item for item in items if not item.archived]


def matches(items: list[SavedPassword], request: Get) -> list[Match]:
    """Saved passkeys that can answer [request], in vault order."""
    return [
        Match(item.name, passkey)
        for item in _active(items)
        for passkey in passkeys.passkeys_of(item.extras)
        if passkey["rp_id"] == request.rp_id and (not request.allowed or passkey["credential_id"] in request.allowed)
    ]


def find(items: list[SavedPassword], rp_id: str, credential_id: str) -> Match | None:
    """The passkey [credential_id] for [rp_id], if it is still saved."""
    found = matches(items, Get(rp_id, b"", frozenset({credential_id}), "preferred"))
    return found[0] if found else None


def already_saved(items: list[SavedPassword], request: Create) -> bool:
    """True when the vault already has a passkey for this website that the website listed as one it knows."""
    return any(passkey["rp_id"] == request.rp_id and passkey["credential_id"] in request.excluded
               for item in _active(items) for passkey in passkeys.passkeys_of(item.extras))


def _site_host(value: str) -> str | None:
    """The host of a saved URL or an rp_id, with a leading www. dropped."""
    from browser_native import saved_origin, site_key

    try:
        return site_key(saved_origin(value)).split(":")[0]
    except (ValueError, UnicodeError):
        return None


def save_target(items: list[SavedPassword], passkey: dict) -> SavedPassword | None:
    """The login for the same site and user name that a new passkey joins, if there is one."""
    site = _site_host(passkey["rp_id"])
    user = passkey.get("user_name", "").strip().casefold()
    return next((item for item in _active(items)
                 if site is not None and _site_host(item.url) == site and item.username.strip().casefold() == user), None)


def with_passkey(items: list[SavedPassword], passkey: dict, now: str | None = None) -> tuple[list[SavedPassword], str]:
    """Items with [passkey] saved, and the name of the login it went into.

    That is the login for the same site and user name when there is one, otherwise a new
    login with only the passkey. The changed or new login comes first, as edits do.
    """
    now = now or utc_now()
    existing = save_target(items, passkey)
    if existing is not None:
        saved = passkeys.passkeys_of(existing.extras)
        if len(saved) >= passkeys.MAX_PASSKEYS:
            raise PasskeyError("this login already has the most passkeys it can keep")
        changed = replace(existing, extras={**existing.extras, passkeys.PASSKEYS_KEY: saved + [passkey]}, modified=now)
        return [changed] + [item for item in items if item is not existing], existing.name
    base = _site_host(passkey["rp_id"]) or passkey["rp_id"]
    keys = {name_key(item.name) for item in items}
    name = base if name_key(base) not in keys else numbered_name(base, keys)
    entry = SavedPassword(
        name=name, password="", username=passkey.get("user_name", ""), url=f"https://{passkey['rp_id']}",
        created=now, modified=now, extras={passkeys.PASSKEYS_KEY: [passkey]},
    )
    return [entry] + list(items), name


def with_last_used(items: list[SavedPassword], item_name: str, credential_id: str, now: str | None = None) -> list[SavedPassword]:
    """Items with the passkey's (and its login's) last use set to [now]."""
    now = now or utc_now()
    result = []
    for item in items:
        if item.name == item_name:
            updated = [{**passkey, "last_used": now} if passkey["credential_id"] == credential_id else passkey
                       for passkey in passkeys.passkeys_of(item.extras)]
            item = replace(item, extras={**item.extras, passkeys.PASSKEYS_KEY: updated}, last_used=now)
        result.append(item)
    return result


def new_passkey(request: Create, now: str | None = None) -> dict:
    """A fresh passkey for [request]."""
    return passkey_signing.new_passkey(request.rp_id, request.rp_name, request.user_handle, request.user_name,
                                       request.user_display_name, now or utc_now())


def registration(passkey: dict, request: Create, origin: str, *, user_verified: bool) -> dict:
    """The JSON answer to a create request: the new [passkey] for [request], sent from [origin]."""
    client_data = passkey_signing.client_data_json(passkey_signing.CREATE, request.challenge, origin)
    return passkey_signing.registration_response(passkey, client_data, user_verified=user_verified)


def sign_in(passkey: dict, request: Get, origin: str, *, user_verified: bool) -> dict:
    """The JSON answer to a sign-in from [origin]. The client data is made here, never by the page."""
    client_data = passkey_signing.client_data_json(passkey_signing.GET, request.challenge, origin)
    return passkey_signing.authentication_response(passkey, client_data, user_verified=user_verified)


def system_registration(passkey: dict, *, user_verified: bool) -> dict:
    """The answer to a create request from macOS: the new credential's ID and attestation object.

    macOS made the client data itself, so a create needs no signature here: it builds the
    browser's answer from these.
    """
    key = passkey_signing.private_key_of(passkey)
    auth_data = passkey_signing.authenticator_data(
        passkey["rp_id"], user_verified=user_verified,
        credential_id=passkey_signing.from_b64url(passkey["credential_id"]), public_key=key.public_key())
    return {"rp_id": passkey["rp_id"], "credential_id": passkey["credential_id"],
            "attestation_object": passkey_signing.b64url(passkey_signing.attestation_object(auth_data))}


def system_sign_in(passkey: dict, client_data_hash: bytes, *, user_verified: bool) -> dict:
    """The answer to a sign-in from macOS: the signature over its [client_data_hash]."""
    auth_data, signature = passkey_signing.assertion(passkey, client_data_hash, user_verified=user_verified)
    return {"rp_id": passkey["rp_id"], "credential_id": passkey["credential_id"],
            "user_handle": passkey.get("user_handle", ""),
            "authenticator_data": passkey_signing.b64url(auth_data), "signature": passkey_signing.b64url(signature)}


def client_data_hash(response: dict) -> bytes:
    """SHA-256 of the client data in an answer (for tests and checks)."""
    return hashlib.sha256(passkey_signing.from_b64url(response["response"]["clientDataJSON"])).digest()
