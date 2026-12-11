"""Passkeys saved with a login: how they are stored, checked and merged. No I/O.

A login keeps its passkeys in a "passkeys" list and the ones the user deleted in
"passkeys_deleted", so a deletion made on one device wins over a copy that
still has the passkey on another (see docs/PASSKEYS.md). Older versions keep
both lists untouched as extras. A login may have an empty password when it
has at least one passkey; a vault or sync file with such a login is written
with a higher version number so older versions ask to update instead of
reading it as damaged. Android has the same rules in Passkeys.kt, and
android/vault/src/test/resources/passkey_format_vectors.json pins them for both.
"""

from __future__ import annotations

import re

PASSKEYS_KEY = "passkeys"
DELETED_KEY = "passkeys_deleted"
ES256 = -7
MAX_PASSKEYS = 50
MAX_DELETED = 100
MAX_TEXT_LENGTH = 200
MAX_RP_ID_LENGTH = 253
MAX_ID_LENGTH = 1366
MAX_KEY_LENGTH = 4096
_BASE64URL = re.compile(r"[A-Za-z0-9_-]+")
_TEXT_FIELDS = ("rp_name", "user_name", "user_display_name", "created", "last_used")


def _is_base64url(value: object, limit: int) -> bool:
    return isinstance(value, str) and 0 < len(value) <= limit and _BASE64URL.fullmatch(value) is not None


def is_valid(passkey: object) -> bool:
    """True for a passkey this version can list; a malformed one is ignored, not an error."""
    if not isinstance(passkey, dict):
        return False
    if not _is_base64url(passkey.get("credential_id"), MAX_ID_LENGTH):
        return False
    if not _is_base64url(passkey.get("private_key"), MAX_KEY_LENGTH):
        return False
    rp_id = passkey.get("rp_id")
    if not isinstance(rp_id, str) or not rp_id or len(rp_id) > MAX_RP_ID_LENGTH or rp_id != rp_id.lower():
        return False
    if any(character.isspace() or character in "/:" for character in rp_id):
        return False
    algorithm = passkey.get("algorithm")
    if not isinstance(algorithm, int) or isinstance(algorithm, bool):
        return False
    handle = passkey.get("user_handle", "")
    if handle != "" and not _is_base64url(handle, MAX_ID_LENGTH):
        return False
    for key in _TEXT_FIELDS:
        value = passkey.get(key, "")
        if not isinstance(value, str) or len(value) > MAX_TEXT_LENGTH or "\n" in value or "\r" in value:
            return False
    return True


def passkeys_of(extras: dict) -> list[dict]:
    """The valid passkeys in an entry's extras, first one per credential_id."""
    value = extras.get(PASSKEYS_KEY)
    if not isinstance(value, list):
        return []
    found: list[dict] = []
    seen: set[str] = set()
    for passkey in value:
        if is_valid(passkey) and passkey["credential_id"] not in seen:
            seen.add(passkey["credential_id"])
            found.append(passkey)
    return found


def has_passkeys(extras: dict) -> bool:
    return bool(passkeys_of(extras))


def is_passkey_only(item) -> bool:
    """A login with no password, only passkeys."""
    return not item.password and has_passkeys(item.extras)


def entry_is_passkey_only(entry: dict) -> bool:
    """is_passkey_only for an entry as stored (a JSON object)."""
    return entry.get("password") == "" and has_passkeys(entry)


def deletions_of(extras: dict) -> dict[str, str]:
    """credential_id -> when it was deleted, from the entry's deletion records."""
    value = extras.get(DELETED_KEY)
    found: dict[str, str] = {}
    if not isinstance(value, list):
        return found
    for row in value:
        if not isinstance(row, dict):
            continue
        credential = row.get("credential_id")
        when = row.get("deleted_at", "")
        if isinstance(credential, str) and _is_base64url(credential, MAX_ID_LENGTH) and isinstance(when, str):
            found[credential] = max(found.get(credential, ""), when)
    return found


def _deletion_rows(deleted: dict[str, str]) -> list[dict]:
    newest = sorted(deleted.items(), key=lambda pair: (pair[1], pair[0]), reverse=True)[:MAX_DELETED]
    return [{"credential_id": credential, "deleted_at": when} for credential, when in newest]


def merge_extras(versions: list[dict]) -> dict:
    """The passkey parts of one login merged from several versions, best version first.

    Returns {"passkeys": [...], "passkeys_deleted": [...]} with each key present
    only when its list is not empty. Passkeys are the union by credential_id,
    taken from the first version that has them, with the latest last_used; a
    deleted credential_id is left out. The result is ordered by created, then
    credential_id, so every device writes the same list.
    """
    deleted: dict[str, str] = {}
    chosen: dict[str, dict] = {}
    for version in versions:
        for credential, when in deletions_of(version).items():
            deleted[credential] = max(deleted.get(credential, ""), when)
        for passkey in passkeys_of(version):
            credential = passkey["credential_id"]
            kept = chosen.get(credential)
            if kept is None:
                chosen[credential] = dict(passkey)
            elif passkey.get("last_used", "") > kept.get("last_used", ""):
                kept["last_used"] = passkey["last_used"]
    keys = [passkey for credential, passkey in chosen.items() if credential not in deleted]
    keys.sort(key=lambda passkey: (passkey.get("created", ""), passkey["credential_id"]))
    merged: dict = {}
    if keys:
        merged[PASSKEYS_KEY] = keys[:MAX_PASSKEYS]
    if deleted:
        merged[DELETED_KEY] = _deletion_rows(deleted)
    return merged


def with_merged(extras: dict, versions: list[dict]) -> dict:
    """extras with its passkey lists replaced by merge_extras(versions)."""
    if not any(PASSKEYS_KEY in version or DELETED_KEY in version for version in versions):
        return dict(extras)
    result = {key: value for key, value in extras.items() if key not in (PASSKEYS_KEY, DELETED_KEY)}
    result.update(merge_extras(versions))
    return result


def without_passkey(extras: dict, credential_id: str, now: str) -> dict:
    """extras after the user deletes one passkey, recording the deletion."""
    deleted = deletions_of(extras)
    deleted[credential_id] = max(deleted.get(credential_id, ""), now)
    remaining = [passkey for passkey in passkeys_of(extras) if passkey["credential_id"] != credential_id]
    result = {key: value for key, value in extras.items() if key not in (PASSKEYS_KEY, DELETED_KEY)}
    if remaining:
        result[PASSKEYS_KEY] = remaining
    result[DELETED_KEY] = _deletion_rows(deleted)
    return result
