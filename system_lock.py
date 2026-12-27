"""Notice when the computer slept or its screen is locked, so the app can lock the vault.

Polled every few seconds by the app; nothing here runs in the background on its own.

- Sleep: between two ticks, the wall clock keeps running while the computer sleeps but its
  "awake time" clock does not (time.monotonic on macOS and Linux; the unbiased interrupt
  time on Windows). When the wall clock moved much further than the awake clock, it slept.
  A busy app that simply missed its ticks does not count: both clocks moved together.
- Screen lock: macOS reports it in the login session's dictionary (CGSessionCopyCurrentDictionary);
  Windows reports it for the session (WTSQuerySessionInformation); on Linux the
  desktop's screen saver service says whether it is active.
"""

from __future__ import annotations

import ctypes
import sys
import time
from typing import Any

# Asleep for at least this long between two ticks counts as sleep.
SLEEP_GAP_SECONDS = 30.0


def awake_seconds() -> float:
    """A clock that stops while the computer sleeps."""
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
            ticks = ctypes.c_uint64()
            if kernel32.QueryUnbiasedInterruptTime(ctypes.byref(ticks)):
                return ticks.value / 10_000_000  # 100-nanosecond units
        except (AttributeError, OSError):
            pass
    return time.monotonic()  # mach_absolute_time on macOS, CLOCK_MONOTONIC on Linux


class SleepDetector:
    """Report when the computer slept between two ticks."""

    def __init__(self, gap: float = SLEEP_GAP_SECONDS) -> None:
        self._gap = gap
        self._last: tuple[float, float] | None = None

    def slept(self, wall: float | None = None, awake: float | None = None) -> bool:
        now = (time.time() if wall is None else wall, awake_seconds() if awake is None else awake)
        last, self._last = self._last, now
        if last is None:
            return False
        return (now[0] - last[0]) - (now[1] - last[1]) > self._gap


class ScreenLockWatch:
    """Report the moment the screen goes from unlocked to locked, once.

    Acting only on the change means a session that reads as locked from the start (some
    remote or service sessions do) never locks the vault over and over.
    """

    def __init__(self) -> None:
        self._was_locked: bool | None = None

    def just_locked(self, locked: bool) -> bool:
        before, self._was_locked = self._was_locked, locked
        return locked and before is False


def _mac_screen_locked() -> bool:
    try:
        graphics = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    except OSError:
        return False
    pointer = ctypes.c_void_p
    graphics.CGSessionCopyCurrentDictionary.restype = pointer
    cf.CFStringCreateWithCString.restype = pointer
    cf.CFStringCreateWithCString.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFDictionaryGetValue.restype = pointer
    cf.CFDictionaryGetValue.argtypes = [pointer, pointer]
    cf.CFBooleanGetValue.restype = ctypes.c_bool
    cf.CFBooleanGetValue.argtypes = [pointer]
    cf.CFRelease.argtypes = [pointer]
    session = graphics.CGSessionCopyCurrentDictionary()
    if not session:
        return False
    key = cf.CFStringCreateWithCString(None, b"CGSSessionScreenIsLocked", 0x08000100)
    try:
        value = cf.CFDictionaryGetValue(session, key) if key else None
        return bool(value) and bool(cf.CFBooleanGetValue(value))
    finally:
        if key:
            cf.CFRelease(key)
        cf.CFRelease(session)


def _windows_screen_locked() -> bool:
    # WTSQuerySessionInformation(WTSSessionInfoEx): WTSINFOEXW is Level (DWORD), then
    # WTSINFOEX_LEVEL1_W: SessionId, SessionState, SessionFlags. A UAC prompt is not a lock.
    try:
        wts = ctypes.WinDLL("wtsapi32")  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return False
    buffer = ctypes.c_void_p()
    size = ctypes.c_uint32()
    wts.WTSQuerySessionInformationW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32)]
    wts.WTSQuerySessionInformationW.restype = ctypes.c_bool
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    if not wts.WTSQuerySessionInformationW(None, 0xFFFFFFFF, 25, ctypes.byref(buffer), ctypes.byref(size)):
        return False
    try:
        if not buffer.value or size.value < 16:
            return False
        flags = ctypes.c_int32.from_address(buffer.value + 12).value
        return flags == 0  # WTS_SESSIONSTATE_LOCK
    finally:
        wts.WTSFreeMemory(buffer)


class _LinuxScreenSaver:
    """Asks the desktop's screen saver over D-Bus.

    A service that is missing or slow to answer is asked again the next time: it may start
    later, and a computer that is busy locking its screen can answer late.
    """

    SERVICES = (
        ("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver"),
        ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver"),
    )

    def __init__(self) -> None:
        self._bus: Any = None
        self._services: tuple[tuple[str, str, str], ...] = self.SERVICES

    def locked(self) -> bool:
        try:
            from gi.repository import Gio
        except ImportError:
            return False
        if self._bus is None:
            try:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            except Exception:
                self._services = ()  # No session bus: this computer has nothing to ask.
                return False
        for name, path, interface in self._services:
            try:
                reply = self._bus.call_sync(name, path, interface, "GetActive", None, None,
                                            Gio.DBusCallFlags.NO_AUTO_START, 300, None)
            except Exception:
                continue
            return bool(reply.unpack()[0])
        return False


_linux = _LinuxScreenSaver()


def screen_locked() -> bool:
    """True while this computer's lock screen shows. False when it cannot tell."""
    try:
        if sys.platform == "darwin":
            return _mac_screen_locked()
        if sys.platform == "win32":
            return _windows_screen_locked()
        return _linux.locked()
    except Exception:
        return False
