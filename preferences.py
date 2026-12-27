"""This computer's settings: appearance, onboarding, and the Settings page choices.

They hold no passwords. password_app re-exports these names for older callers.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from i18n import _
from vault_store import data_directory, fsync_directory

DEFAULT_CLIPBOARD_CLEAR_SECONDS = 30
DEFAULT_AUTO_LOCK_SECONDS = 300
CLIPBOARD_CLEAR_OPTIONS = (
    (0, _("Off")),
    (15, _("15 seconds")),
    (30, _("30 seconds")),
    (60, _("1 minute")),
)
AUTO_LOCK_OPTIONS = (
    (0, _("Off")),
    (60, _("1 minute")),
    (300, _("5 minutes")),
    (900, _("15 minutes")),
)
THEME_LIGHT = "light"
THEME_DARK = "dark"
THEME_SYSTEM = "system"
THEME_OPTIONS = (THEME_LIGHT, THEME_DARK, THEME_SYSTEM)


def appearance_path() -> Path:
    """This computer's light, dark, or system theme choice. It holds no passwords."""
    return data_directory() / "local-password" / "appearance"


def onboarding_path() -> Path:
    """Marks that the short first-run tour was finished or skipped."""
    return data_directory() / "local-password" / "onboarding"


def load_onboarding_done(path: Path | None = None) -> bool:
    path = onboarding_path() if path is None else path
    if path.is_symlink() or not path.is_file():
        return False
    return _setting_text(path).strip().casefold() == "done"


def clear_onboarding_done(path: Path | None = None) -> None:
    """Show the first-run tour again the next time the app opens."""
    (onboarding_path() if path is None else path).unlink(missing_ok=True)


def store_onboarding_done(path: Path | None = None) -> None:
    path = onboarding_path() if path is None else path
    write_private_setting(path, b"done\n", _("The onboarding file is a link."))


def write_private_setting(path: Path, payload: bytes, link_problem: str) -> None:
    """Replace a small settings file in one step, private (0600) from creation.

    A crash or full disk leaves the old file or the new one, never a half-written
    one, and the folder entry is flushed so the change survives a power cut.
    """
    if path.is_symlink():
        raise ValueError(link_problem)
    directory = path.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        # Recheck before replacement, including dangling symbolic links.
        if path.is_symlink():
            raise ValueError(link_problem)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    fsync_directory(directory)


def _setting_text(path: Path) -> str:
    """A settings file's text. A damaged file must never stop the app: only what cannot be read is lost."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def system_prefers_dark() -> bool:
    """Best-effort read of the desktop or Windows app theme."""
    if sys.platform == "darwin":
        try:
            theme = subprocess.run(
                ["/usr/bin/defaults", "read", "-g", "AppleInterfaceStyle"],
                check=False, capture_output=True, text=True, timeout=1,
            )
            return theme.returncode == 0 and theme.stdout.strip().casefold() == "dark"
        except (OSError, subprocess.SubprocessError):
            return False
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
        except Exception:
            return False
    try:
        scheme = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
        if scheme.returncode == 0 and "dark" in scheme.stdout.casefold():
            return True
        theme = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
        if theme.returncode == 0 and "dark" in theme.stdout.casefold():
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def load_appearance_mode(path: Path | None = None) -> str:
    path = appearance_path() if path is None else path
    if path.is_symlink() or not path.is_file():
        return THEME_LIGHT
    text = _setting_text(path).strip().casefold()
    if text in THEME_OPTIONS:
        return text
    return THEME_LIGHT


def resolve_dark_mode(mode: str | None = None) -> bool:
    chosen = load_appearance_mode() if mode is None else mode
    if chosen == THEME_DARK:
        return True
    if chosen == THEME_SYSTEM:
        return system_prefers_dark()
    return False


def store_appearance_mode(mode: str, path: Path | None = None) -> None:
    """Remember light, dark, or system on this computer. The file holds no passwords."""
    chosen = mode.casefold().strip()
    if chosen not in THEME_OPTIONS:
        raise ValueError(_("Choose light, dark, or system."))
    path = appearance_path() if path is None else path
    write_private_setting(path, f"{chosen}\n".encode(), _("The appearance file is a link."))


@dataclass(frozen=True)
class Preferences:
    """Security choices that stay on this computer. They hold no passwords."""

    clipboard_clear_seconds: int = DEFAULT_CLIPBOARD_CLEAR_SECONDS
    auto_lock_seconds: int = DEFAULT_AUTO_LOCK_SECONDS
    confirm_before_reveal: bool = False
    lock_on_open: bool = False
    check_updates_weekly: bool = False
    last_update_check: str = ""
    crash_diagnostics: bool = False
    activity_log: bool = False
    # The day the vault last left this computer: an export, or a sync that wrote or read the folder.
    last_copy: str = ""
    # The dashboard's Get set up card was hidden by the user.
    setup_hidden: bool = False
    # Mac: let macOS list each login's site and username (and each passkey's) in Safari's AutoFill.
    list_in_system: bool = True
    # Touch ID or Windows Hello: passphrase unlocks counted for the one-time reminder, and
    # whether it was shown. Whether biometric unlock is on is the stored item itself.
    passphrase_unlocks: int = 0
    biometric_reminder_shown: bool = False
    # Lock the vault when the computer sleeps or its screen locks.
    lock_on_sleep: bool = True


def preferences_path() -> Path:
    return data_directory() / "local-password" / "preferences"


def diagnostics_path() -> Path:
    """Opt-in crash records (crash_log.py). Holds code locations only."""
    return data_directory() / "local-password" / "diagnostics.jsonl"


def activity_path() -> Path:
    """Opt-in activity log (activity_log.py). Holds event kinds, counts and times only."""
    return data_directory() / "local-password" / "activity.jsonl"


def _normalize_choice(value: int, options: tuple[tuple[int, str], ...], default: int) -> int:
    allowed = {item[0] for item in options}
    return value if value in allowed else default


def _preference_flag(text: str) -> bool:
    return text.casefold() in ("1", "true", "yes", "on")


def load_preferences(path: Path | None = None) -> Preferences:
    path = preferences_path() if path is None else path
    if path.is_symlink() or not path.is_file():
        return Preferences()
    clipboard = DEFAULT_CLIPBOARD_CLEAR_SECONDS
    auto_lock = DEFAULT_AUTO_LOCK_SECONDS
    confirm_reveal = False
    lock_on_open = False
    weekly = False
    last_check = ""
    activity = False
    diagnostics = False
    last_copy = ""
    setup_hidden = False
    list_in_system = True
    passphrase_unlocks = 0
    reminder_shown = False
    lock_on_sleep = True
    for raw in _setting_text(path).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, text = line.split("=", 1)
        key = key.strip()
        text = text.strip()
        if key == "confirm_before_reveal":
            confirm_reveal = _preference_flag(text)
            continue
        if key == "lock_on_open":
            lock_on_open = _preference_flag(text)
            continue
        if key == "check_updates_weekly":
            weekly = _preference_flag(text)
            continue
        if key == "crash_diagnostics":
            diagnostics = _preference_flag(text)
            continue
        if key == "activity_log":
            activity = _preference_flag(text)
            continue
        if key == "setup_hidden":
            setup_hidden = _preference_flag(text)
            continue
        if key == "list_in_system":
            list_in_system = _preference_flag(text)
            continue
        if key == "biometric_reminder_shown":
            reminder_shown = _preference_flag(text)
            continue
        if key == "lock_on_sleep":
            lock_on_sleep = _preference_flag(text)
            continue
        if key in ("last_update_check", "last_copy"):
            try:
                day = date.fromisoformat(text).isoformat()
            except ValueError:
                continue
            if key == "last_copy":
                last_copy = day
            else:
                last_check = day
            continue
        try:
            number = int(text)
        except ValueError:
            continue
        if key == "clipboard_clear_seconds":
            clipboard = number
        elif key == "auto_lock_seconds":
            auto_lock = number
        elif key == "passphrase_unlocks":
            passphrase_unlocks = max(0, min(number, 1000))
    return Preferences(
        clipboard_clear_seconds=_normalize_choice(
            clipboard, CLIPBOARD_CLEAR_OPTIONS, DEFAULT_CLIPBOARD_CLEAR_SECONDS
        ),
        auto_lock_seconds=_normalize_choice(
            auto_lock, AUTO_LOCK_OPTIONS, DEFAULT_AUTO_LOCK_SECONDS
        ),
        confirm_before_reveal=confirm_reveal,
        lock_on_open=lock_on_open,
        check_updates_weekly=weekly,
        last_update_check=last_check,
        crash_diagnostics=diagnostics,
        activity_log=activity,
        last_copy=last_copy,
        setup_hidden=setup_hidden,
        list_in_system=list_in_system,
        passphrase_unlocks=passphrase_unlocks,
        biometric_reminder_shown=reminder_shown,
        lock_on_sleep=lock_on_sleep,
    )


def store_preferences(prefs: Preferences, path: Path | None = None) -> None:
    """Remember clipboard, auto-lock, update, and diagnostics choices. Holds no passwords."""
    path = preferences_path() if path is None else path
    payload = (
        f"clipboard_clear_seconds={prefs.clipboard_clear_seconds}\n"
        f"auto_lock_seconds={prefs.auto_lock_seconds}\n"
        f"confirm_before_reveal={'1' if prefs.confirm_before_reveal else '0'}\n"
        f"lock_on_open={'1' if prefs.lock_on_open else '0'}\n"
        f"check_updates_weekly={'1' if prefs.check_updates_weekly else '0'}\n"
        f"last_update_check={prefs.last_update_check}\n"
        f"crash_diagnostics={'1' if prefs.crash_diagnostics else '0'}\n"
        f"activity_log={'1' if prefs.activity_log else '0'}\n"
        f"last_copy={prefs.last_copy}\n"
        f"setup_hidden={'1' if prefs.setup_hidden else '0'}\n"
        f"list_in_system={'1' if prefs.list_in_system else '0'}\n"
        f"passphrase_unlocks={prefs.passphrase_unlocks}\n"
        f"biometric_reminder_shown={'1' if prefs.biometric_reminder_shown else '0'}\n"
        f"lock_on_sleep={'1' if prefs.lock_on_sleep else '0'}\n"
    ).encode()
    write_private_setting(path, payload, _("The preferences file is a link."))
