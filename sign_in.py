"""Which logins may be saved without a password, and what that does to the file versions. No I/O.

A login normally needs a password. From 1.38.0 a passkey is enough, and from
1.40.0 a website code (the "totp" field) is too: scanning a site's QR code
makes a login that holds only the code. Releases that do not know such a login
would call the vault damaged, so a file that holds one gets a higher version
number, which they refuse with "Update this app" and leave unchanged. Files
without one keep the old numbers. Android (SignIn.kt) and iPhone (SignIn.swift)
do the same, and code_vectors.json pins the cases for all three.
"""

from __future__ import annotations

from collections.abc import Iterable

from passkeys import has_passkeys
from totp import TOTP_KEY

ORDINARY = 0
PASSKEY_ONLY = 1
CODE_ONLY = 2


def has_code(extras: dict) -> bool:
    """A code is saved, even one this version cannot read: it must never make a vault look damaged."""
    value = extras.get(TOTP_KEY)
    return isinstance(value, str) and bool(value.strip())


def needs_no_password(extras: dict) -> bool:
    return has_passkeys(extras) or has_code(extras)


def is_code_only(item) -> bool:
    """A login with no password and no passkey, only a website code."""
    return not item.password and has_code(item.extras) and not has_passkeys(item.extras)


def file_level(entries: Iterable[dict]) -> int:
    """The newest kind of login among entries as stored (JSON objects)."""
    level = ORDINARY
    for entry in entries:
        if entry.get("password") == "":
            level = max(level, PASSKEY_ONLY if has_passkeys(entry) else CODE_ONLY)
    return level
