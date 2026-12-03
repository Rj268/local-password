"""Have I Been Pwned range checks. The only desktop module that calls the breach service.

Only the first five hex characters of a password's SHA-1 leave the computer.
"""

from __future__ import annotations

import hashlib
import urllib.error
import urllib.request

from i18n import _, ngettext

HIBP_RANGE_URL = "https://api.pwnedpasswords.com/range/{prefix}"
HIBP_TIMEOUT_SECONDS = 15.0
HIBP_USER_AGENT = "LocalPassword"
# A padded range is about 40 KB. Anything far larger is not a range response.
MAX_RANGE_BYTES = 2 * 1024 * 1024


def password_sha1_hex(password: str) -> str:
    """SHA-1 hex digest used only for HIBP k-anonymity range lookups."""
    return hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()


def match_hibp_range(body: str, suffix: str) -> int:
    """Return breach count for a SHA-1 suffix in an HIBP range response, or 0."""
    want = suffix.strip().upper()
    for raw in body.splitlines():
        line = raw.strip()
        if not line or ":" not in line:
            continue
        found, count_text = line.split(":", 1)
        if found.strip().upper() != want:
            continue
        try:
            return max(0, int(count_text.strip()))
        except ValueError:
            return 1
    return 0


def fetch_hibp_range(
    prefix: str,
    *,
    timeout: float = HIBP_TIMEOUT_SECONDS,
    user_agent: str = HIBP_USER_AGENT,
) -> str:
    """Fetch one HIBP password-hash range. Only a 5-character prefix is requested."""
    clean = prefix.strip().upper()
    if len(clean) != 5 or any(ch not in "0123456789ABCDEF" for ch in clean):
        raise ValueError(_("The hash prefix for a breach check is invalid."))
    url = HIBP_RANGE_URL.format(prefix=clean)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Add-Padding": "true",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_RANGE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ValueError(_("Breach list request failed ({code}).").format(code=exc.code)) from exc
    except urllib.error.URLError as exc:
        raise ValueError(_("Could not reach the breach list. Check the network and try again.")) from exc
    except TimeoutError as exc:
        raise ValueError(_("The breach list timed out. Try again.")) from exc
    if len(body) > MAX_RANGE_BYTES:
        raise ValueError(_("The breach list sent an unexpected answer. Try again later."))
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(_("The breach list sent an unexpected answer. Try again later.")) from exc


def check_passwords_pwned(
    passwords: list[str],
    *,
    fetch_range=fetch_hibp_range,
) -> dict[str, int]:
    """Map password SHA-1 hex → breach count for each distinct password."""
    counts: dict[str, int] = {}
    unique: dict[str, str] = {}
    for password in passwords:
        digest = password_sha1_hex(password)
        unique.setdefault(digest, password)
    # One range request per distinct prefix, then match each suffix locally.
    by_prefix: dict[str, list[str]] = {}
    for digest in unique:
        by_prefix.setdefault(digest[:5], []).append(digest)
    for prefix, digests in by_prefix.items():
        body = fetch_range(prefix)
        for digest in digests:
            counts[digest] = match_hibp_range(body, digest[5:])
    return counts


def breach_warning_for(count: int) -> str:
    """Short note when a password was found in known breaches."""
    if count <= 0:
        return ""
    return ngettext(
        "Found in {count:,} known breach. Replace it.", "Found in {count:,} known breaches. Replace it.", count
    ).format(count=count)
