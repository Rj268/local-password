"""Time-based one-time codes (RFC 6238) for saved entries. No I/O.

The setup key is stored in the entry's "totp" field as either a base32 key or
the otpauth:// link a site shows during two-factor setup. Android reads the
same field (Totp.kt), and older versions keep it untouched as an extra field.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import struct
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from i18n import _

TOTP_KEY = "totp"
MAX_TOTP_LENGTH = 500
# 80 bits, the shortest key in common use.
MIN_SECRET_BYTES = 10
_ALGORITHMS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}


@dataclass(frozen=True)
class TotpConfig:
    secret: bytes
    algorithm: str = "SHA1"
    digits: int = 6
    period: int = 30


def _invalid() -> ValueError:
    return ValueError(
        _("That two-factor key was not recognized. Paste the setup key or the otpauth:// link the site shows.")
    )


def _decode_secret(text: str) -> bytes:
    cleaned = "".join(text.split()).replace("-", "").upper().rstrip("=")
    if not cleaned:
        raise _invalid()
    try:
        secret = base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))
    except (binascii.Error, ValueError) as exc:
        raise _invalid() from exc
    if len(secret) < MIN_SECRET_BYTES:
        raise _invalid()
    return secret


def parse_totp(text: str) -> TotpConfig:
    """Read a base32 setup key or an otpauth://totp/ link. Raises ValueError otherwise."""
    value = text.strip()
    if not value or len(value) > MAX_TOTP_LENGTH:
        raise _invalid()
    if not value.lower().startswith("otpauth:"):
        return TotpConfig(_decode_secret(value))
    parts = urlsplit(value)
    if parts.scheme.lower() != "otpauth" or parts.netloc.lower() != "totp":
        raise _invalid()
    query = {key.lower(): values[-1] for key, values in parse_qs(parts.query).items()}
    algorithm = query.get("algorithm", "SHA1").upper()
    if algorithm not in _ALGORITHMS:
        raise _invalid()
    try:
        digits = int(query.get("digits", "6"))
        period = int(query.get("period", "30"))
    except ValueError as exc:
        raise _invalid() from exc
    if not 6 <= digits <= 8 or not 1 <= period <= 300:
        raise _invalid()
    return TotpConfig(_decode_secret(query.get("secret", "")), algorithm, digits, period)


def clean_totp(text: str) -> str:
    """The stored form: empty, a validated otpauth link, or the key in uppercase base32."""
    value = text.strip()
    if not value:
        return ""
    parse_totp(value)
    if value.lower().startswith("otpauth:"):
        return value
    return "".join(value.split()).replace("-", "").upper().rstrip("=")


def totp_code(config: TotpConfig, at: float | None = None) -> tuple[str, int]:
    """The code for this moment and the whole seconds until it changes."""
    moment = time.time() if at is None else at
    counter, elapsed = divmod(int(moment), config.period)
    digest = hmac.new(config.secret, struct.pack(">Q", counter), _ALGORITHMS[config.algorithm]).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**config.digits).zfill(config.digits), config.period - elapsed


def entry_totp(extras: dict[str, object]) -> TotpConfig | None:
    """The entry's one-time code settings, or None when it has none or the stored value is unusable."""
    value = extras.get(TOTP_KEY)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return parse_totp(value)
    except ValueError:
        return None


def grouped_code(code: str) -> str:
    """123 456 or 1234 5678, easier to read aloud and type."""
    half = len(code) // 2
    return f"{code[:half]} {code[half:]}"
