"""Get set up and Security checkup: what the dashboard suggests next, worked out on this computer.

Nothing here goes online. The checkup reads four things the app already knows: the day the
vault last left this computer (an export, or a sync that reached the folder), whether a sync
folder is chosen, the local password-health counts, and how many passkeys are saved. The Android app shows the same steps
and lines (Checkup.kt).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from i18n import _, ngettext

# A copy older than this is flagged: a lost or broken computer would lose the changes since.
COPY_REMINDER_DAYS = 30

STEP_RECOVERY_KEY = "recovery_key"
STEP_COPY = "copy"
STEP_UPDATES = "updates"
STEP_AUTOFILL = "autofill"  # Mac only.


@dataclass(frozen=True)
class CheckupLine:
    text: str
    needs_attention: bool


def copy_age_days(last_copy: str, today: date) -> int | None:
    """Days since the vault last left this computer, or None when it never has."""
    if not last_copy:
        return None
    try:
        day = date.fromisoformat(last_copy)
    except ValueError:
        return None
    return max((today - day).days, 0)


def copy_recorded(last_copy: str, today: date) -> str | None:
    """The new last_copy value when today is not stored yet; None when nothing needs saving.

    Sync runs every 45 seconds, so the preference is written at most once a day.
    """
    stamp = today.isoformat()
    return None if last_copy == stamp else stamp


def setup_steps(
    *, has_recovery_key: bool, last_copy: str, sync_on: bool, updates_on: bool, store_updates: bool = False,
    autofill_on: bool | None = None,
) -> list[tuple[str, bool]]:
    """The Get set up steps, in order, each with whether it is done.

    The Microsoft Store copy gets its updates from the Store, so it has no update step.
    [autofill_on] is None where the system has no AutoFill switch for the app: only the Mac app has one.
    """
    steps = [
        (STEP_RECOVERY_KEY, has_recovery_key),
        (STEP_COPY, sync_on or bool(last_copy)),
    ]
    if autofill_on is not None:
        steps.append((STEP_AUTOFILL, autofill_on))
    if not store_updates:
        steps.append((STEP_UPDATES, updates_on))
    return steps


def copy_line(last_copy: str, today: date) -> CheckupLine:
    days = copy_age_days(last_copy, today)
    if days is None:
        return CheckupLine(
            _("No copy of the vault is off this computer yet. Export it or choose a sync folder."), True
        )
    if days == 0:
        return CheckupLine(_("The vault last left this computer today."), False)
    return CheckupLine(
        ngettext(
            "The vault last left this computer {days} day ago.",
            "The vault last left this computer {days} days ago.",
            days,
        ).format(days=days),
        days > COPY_REMINDER_DAYS,
    )


def sync_line(sync_on: bool) -> CheckupLine:
    if sync_on:
        return CheckupLine(_("Sync folder: on. Each change is copied there, encrypted."), False)
    return CheckupLine(_("Sync folder: off."), False)


def password_line(weak: int, reused: int) -> CheckupLine:
    if not weak and not reused:
        return CheckupLine(_("Passwords: none weak or reused."), False)
    return CheckupLine(
        _("Passwords: {weak} weak, {reused} reused. Open Vault to review them.").format(weak=weak, reused=reused),
        True,
    )


def passkey_counts(items) -> tuple[int, int]:
    """(passkeys, logins holding them) among logins that are not archived."""
    from passkeys import passkeys_of

    passkeys = logins = 0
    for item in items:
        if item.archived:
            continue
        found = len(passkeys_of(item.extras))
        passkeys += found
        logins += found > 0
    return passkeys, logins


def passkey_line(passkeys: int, logins: int) -> CheckupLine:
    if not passkeys:
        return CheckupLine(_("Passkeys: none saved yet."), False)
    return CheckupLine(
        ngettext(
            "Passkeys: {passkeys} saved, on {logins} login.",
            "Passkeys: {passkeys} saved, on {logins} logins.",
            logins,
        ).format(passkeys=passkeys, logins=logins),
        False,
    )


def checkup_lines(
    *, last_copy: str, sync_on: bool, weak: int, reused: int, today: date, passkeys: tuple[int, int] = (0, 0)
) -> list[CheckupLine]:
    return [copy_line(last_copy, today), sync_line(sync_on), password_line(weak, reused), passkey_line(*passkeys)]
