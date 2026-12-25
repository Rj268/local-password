"""Mac only: moving logins and passkeys to and from other password managers on the same Mac.

macOS 26 passes them from one app to the other with Apple's credential exchange, as iOS 26 does
on the iPhone. Apple offers it to Swift only, so the Mac app carries a small library
(packaging/macos/transfer) and this module calls it with ctypes. The rules for reading and
writing the data are in credential_exchange.py. Nothing here touches the network.

Every call is made on the main thread. Each answer arrives inside macOS's part of the event
loop, so callers hand the work on to the GTK main loop (GLib.idle_add).
"""

from __future__ import annotations

import ctypes
import json
import platform
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import system_logins

TRANSFER_BUNDLE = "LocalPasswordTransfer.bundle"
# macOS 26 is Darwin 25. The kernel's number is the one to ask for: macOS tells an app built
# with an older SDK that it is "16".
FIRST_DARWIN = 25

DONE = 0
CANCELLED = 1
FAILED = 2

_TOKEN_HANDLER = ctypes.CFUNCTYPE(None, ctypes.c_char_p)
_QUIT_HANDLER = ctypes.CFUNCTYPE(None)
_REPLY_HANDLER = ctypes.CFUNCTYPE(None, ctypes.c_int32, ctypes.c_void_p, ctypes.c_ssize_t)

Reply = Callable[[int, str], None]


def _darwin_version() -> int:
    try:
        return int(platform.release().split(".", 1)[0])
    except ValueError:
        return 0


def library_path() -> Path | None:
    """The library in the Mac app on macOS 26 or later, or None where there is no exchange.

    macOS knows Local Password as a password manager by its AutoFill extension, so a copy
    without the extension cannot take part.
    """
    if sys.platform != "darwin" or _darwin_version() < FIRST_DARWIN or not system_logins.available():
        return None
    contents = Path(sys.executable).resolve().parents[1]
    path = contents / "PlugIns" / TRANSFER_BUNDLE / "Contents" / "MacOS" / "LocalPasswordTransfer"
    return path if path.is_file() else None


def load() -> AppTransfer | None:
    """The exchange, or None when this computer has none or it cannot be loaded."""
    path = library_path()
    if path is None:
        return None
    try:
        return AppTransfer(ctypes.CDLL(str(path)))
    except (OSError, AttributeError):
        return None


class AppTransfer:
    """The library's functions. A reply is one of the codes above and a text."""

    def __init__(self, library: Any) -> None:
        self._library = library
        library.lp_transfer_listen.argtypes = [_TOKEN_HANDLER, _QUIT_HANDLER, _TOKEN_HANDLER]
        library.lp_transfer_listen.restype = ctypes.c_bool
        library.lp_transfer_receive.argtypes = [ctypes.c_char_p, _REPLY_HANDLER]
        library.lp_transfer_receive.restype = None
        library.lp_transfer_choose.argtypes = [ctypes.c_char_p, _REPLY_HANDLER]
        library.lp_transfer_choose.restype = None
        library.lp_transfer_send.argtypes = [ctypes.c_char_p, ctypes.c_ssize_t, _REPLY_HANDLER]
        library.lp_transfer_send.restype = None
        library.lp_transfer_forget.argtypes = []
        library.lp_transfer_forget.restype = None
        # Swift calls these later, so they must not be freed before then.
        self._listening: tuple[Any, ...] = ()
        self._waiting: dict[int, Any] = {}
        self._answered: list[Any] = []
        self._next = 0

    def _reply(self, done: Reply) -> Any:
        self._next += 1
        number = self._next

        def answered(code: int, address: int | None, length: int) -> None:
            # Still running, so it is freed only when a later call is made.
            self._answered.append(self._waiting.pop(number, None))
            text = ctypes.string_at(address, length).decode("utf-8", "replace") if address and length > 0 else ""
            done(code, text)

        self._answered.clear()
        self._waiting[number] = _REPLY_HANDLER(answered)
        return self._waiting[number]

    def listen(self, received: Callable[[str], None], quitting: Callable[[], None],
               opened: Callable[[str], None]) -> bool:
        """Have macOS hand over the token of each transfer another app sends here, and opened links.

        From then on macOS can also end the app (Quit in the Dock, logging out). It calls
        [quitting] first, and the process ends when that returns.
        """

        def handle(token: bytes | None) -> None:
            if token:
                received(token.decode("ascii", "replace"))

        def handle_link(link: bytes | None) -> None:
            if link:
                opened(link.decode("utf-8", "replace"))

        handlers = (_TOKEN_HANDLER(handle), _QUIT_HANDLER(quitting), _TOKEN_HANDLER(handle_link))
        if not self._library.lp_transfer_listen(*handlers):
            return False
        self._listening = handlers
        return True

    def receive(self, token: str, done: Reply) -> None:
        """Fetch what the other app sent, as Credential Exchange JSON. A token works once."""
        self._library.lp_transfer_receive(token.encode("ascii", "replace"), self._reply(done))

    def choose(self, reason: str, done: Reply) -> None:
        """Ask for Touch ID or the Mac's password, then which app to send to. Sends nothing yet."""
        self._library.lp_transfer_choose(reason.encode("utf-8"), self._reply(done))

    def send(self, header: dict, done: Reply) -> None:
        """Hand the logins in [header] (credential_exchange.export_header) to the chosen app."""
        data = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._library.lp_transfer_send(data, len(data), self._reply(done))

    def forget(self) -> None:
        """Drop the chosen app without sending."""
        self._library.lp_transfer_forget()
