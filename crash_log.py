"""Opt-in local crash diagnostics. Nothing here touches the network.

When turned on, an unexpected error records where it happened: the exception
class and each frame's file name, line, and function. The error message,
variable values, and full paths are never recorded, because they can hold
passwords, entry names, or the user's name. Records stay in one owner-only
file until the user exports them or turns diagnostics off.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType
from collections.abc import Callable

MAX_RECORDS = 20
MAX_FRAMES = 30
_IGNORED = (KeyboardInterrupt, SystemExit)
_lock = threading.Lock()


def describe(exc_type: type[BaseException], tb: TracebackType | None, *, version: str, now: datetime | None = None) -> dict:
    """The record kept for one error. It holds code locations only."""
    frames = traceback.extract_tb(tb)[-MAX_FRAMES:]
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    return {
        "time": moment.isoformat().replace("+00:00", "Z"),
        "version": version,
        "platform": sys.platform,
        "python": "{}.{}.{}".format(*sys.version_info[:3]),
        "error": exc_type.__qualname__,
        "frames": [[Path(frame.filename).name, frame.lineno or 0, frame.name] for frame in frames],
    }


def support_info(version: str, toolkit: str = "") -> str:
    """One line to paste into a bug report: version, system and toolkit. The same harmless facts as above."""
    if sys.platform == "win32":
        system = f"Windows {platform.release()}".strip()
    elif sys.platform == "darwin":
        system = f"macOS {platform.mac_ver()[0]}".strip()
    elif sys.platform.startswith("linux"):
        system = "Linux"
    else:
        system = sys.platform
    parts = [system, *([toolkit] if toolkit else []), "Python {}.{}.{}".format(*sys.version_info[:3])]
    return f"Local Password {version} ({', '.join(parts)})"


def _open_private(path: Path, flags: int):
    if path.is_symlink():
        raise OSError("The diagnostics file is a link.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    return os.open(path, flags, 0o600)


def read_records(path: Path, limit: int = MAX_RECORDS) -> list[dict]:
    if path.is_symlink() or not path.is_file():
        return []
    records = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records[-limit:]


def append_record(path: Path, record: dict, limit: int = MAX_RECORDS) -> None:
    with _lock:
        records = [*read_records(path, limit), record][-limit:]
        payload = "".join(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n" for item in records)
        temporary = path.with_name(path.name + ".tmp")
        descriptor = _open_private(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        try:
            os.write(descriptor, payload.encode("utf-8"))
        finally:
            os.close(descriptor)
        os.replace(temporary, path)
        os.chmod(path, 0o600)


def clear(path: Path) -> None:
    with _lock:
        for candidate in (path, path.with_name(path.name + ".tmp")):
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass


def export_text(records: list[dict], activity: list[dict] | None = None) -> str:
    """Readable copy for a bug report. It is exactly what was recorded, plus the activity log when given."""
    content: dict[str, list[dict]] = {"local_password_diagnostics": records}
    if activity is not None:
        content["local_password_activity"] = activity
    return json.dumps(content, indent=2, ensure_ascii=False) + "\n"


def install(enabled: Callable[[], bool], path: Callable[[], Path], version: str) -> None:
    """Chain onto the interpreter's and threads' hooks; record only while `enabled()` is true."""
    previous_hook = sys.excepthook
    previous_thread_hook = threading.excepthook

    def note(exc_type, tb) -> None:
        if issubclass(exc_type, _IGNORED):
            return
        try:
            if enabled():
                append_record(path(), describe(exc_type, tb, version=version))
        except Exception:  # A diagnostics failure must never hide the original error.
            pass

    def hook(exc_type, exc, tb) -> None:
        note(exc_type, tb)
        previous_hook(exc_type, exc, tb)

    def thread_hook(args) -> None:
        note(args.exc_type, args.exc_traceback)
        previous_thread_hook(args)

    sys.excepthook = hook
    threading.excepthook = thread_hook
