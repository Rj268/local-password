"""Have I Been Pwned range checks. The only desktop module that calls the breach service.

Only the first five hex characters of a password's SHA-1 leave the computer.
"""

from __future__ import annotations

import hashlib
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from i18n import _, ngettext

HIBP_RANGE_URL = "https://api.pwnedpasswords.com/range/{prefix}"
HIBP_TIMEOUT_SECONDS = 15.0
HIBP_USER_AGENT = "LocalPassword"
# A padded range is about 40 KB. Anything far larger is not a range response.
MAX_RANGE_BYTES = 2 * 1024 * 1024
# Range requests in flight at once: quicker for a large vault, still gentle on the service.
BREACH_WORKERS = 4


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


@dataclass(frozen=True)
class BreachResults:
    """Breach counts by password SHA-1, and the distinct passwords that could not be checked."""

    counts: dict[str, int] = field(default_factory=dict)
    failed: int = 0
    problem: str = ""


def check_breaches(
    passwords: list[str],
    *,
    fetch_range=fetch_hibp_range,
    workers: int = BREACH_WORKERS,
) -> BreachResults:
    """Check each distinct password, [workers] range requests at a time.

    A range that cannot be fetched does not stop the others: its passwords are
    counted in ``failed``, the first reason is kept in ``problem``, and the counts
    found so far are returned.
    """
    digests = list(dict.fromkeys(password_sha1_hex(password) for password in passwords))
    # One range request per distinct prefix, then match each suffix locally.
    by_prefix: dict[str, list[str]] = {}
    for digest in digests:
        by_prefix.setdefault(digest[:5], []).append(digest)
    counts: dict[str, int] = {}
    failed = 0
    problems: list[str] = []
    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="breach") as pool:
        futures = {pool.submit(fetch_range, prefix): prefix for prefix in by_prefix}
        for future in as_completed(futures):
            prefix = futures[future]
            try:
                body = future.result()
            except Exception as exc:  # noqa: BLE001 - one range failing must not lose the rest
                failed += len(by_prefix[prefix])
                problems.append(str(exc) if isinstance(exc, ValueError) else _("Could not finish the breach check."))
                continue
            for digest in by_prefix[prefix]:
                counts[digest] = match_hibp_range(body, digest[5:])
    ordered = {digest: counts[digest] for digest in digests if digest in counts}
    return BreachResults(ordered, failed, problems[0] if problems else "")


def check_passwords_pwned(
    passwords: list[str],
    *,
    fetch_range=fetch_hibp_range,
) -> dict[str, int]:
    """Map password SHA-1 hex → breach count for each distinct password. Raises if any range fails."""
    results = check_breaches(passwords, fetch_range=fetch_range)
    if results.failed:
        raise ValueError(results.problem)
    return results.counts


def breach_warning_for(count: int) -> str:
    """Short note when a password was found in known breaches."""
    if count <= 0:
        return ""
    return ngettext(
        "Found in {count:,} known breach. Replace it.", "Found in {count:,} known breaches. Replace it.", count
    ).format(count=count)
