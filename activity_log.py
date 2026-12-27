"""Opt-in local activity log: what sync, imports and transfers did, as counts and times only.

Support questions such as "a login I deleted came back" or "where did this
(other device) copy come from?" otherwise leave nothing to look at. When the
user turns this on, each sync, import and vault transfer adds one line: when it
happened, what kind of event it was, and how many logins it added, changed,
removed, renamed or skipped. Never a name, username, address, password or
file path. Lines stay in one owner-only file beside the diagnostics until the
user exports them with the diagnostics or turns the log off, which deletes it.
Android keeps the same events and counts (ActivityLog.kt).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import crash_log

MAX_RECORDS = 200

# What can happen, and the counts each event may carry. Nothing else is written.
EVENTS = frozenset({"sync", "import_vault", "import_csv", "receive_vault", "send_vault", "import_app", "export_app"})
COUNTS = frozenset({
    "added", "updated", "removed", "matched", "renamed", "skipped", "conflicts", "kept",
    "devices", "other_passphrase", "unreadable", "entries",
})


def entry(event: str, counts: dict[str, int], *, now: datetime | None = None) -> dict:
    """One line of the log. Refuses events and counts it does not know, so nothing else can slip in."""
    if event not in EVENTS:
        raise ValueError(f"unknown activity event: {event}")
    unknown = set(counts) - COUNTS
    if unknown:
        raise ValueError(f"unknown activity counts: {sorted(unknown)}")
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    record: dict = {"time": moment.isoformat().replace("+00:00", "Z"), "event": event}
    for key in sorted(counts):
        value = counts[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"activity count {key} must be a whole number")
        if value:
            record[key] = value
    return record


def note(path: Path, event: str, **counts: int) -> None:
    """Add one line. A logging failure never interrupts what was being logged."""
    try:
        crash_log.append_record(path, entry(event, counts), MAX_RECORDS)
    except OSError:
        pass


def read(path: Path) -> list[dict]:
    return crash_log.read_records(path, MAX_RECORDS)


def clear(path: Path) -> None:
    crash_log.clear(path)
