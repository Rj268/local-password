"""Lets the browser host ask the running desktop app for a login.

The browser's native host is started fresh for every request, so it cannot keep a
vault unlocked between fills. When the desktop app is running, the host hands the
request to it over a local channel instead: a Unix socket (or a named pipe on
Windows) inside the user's private vault folder. Both sides prove they hold a
random key that the app writes there on every start (0600) and removes on exit.

The app still shows every request and asks the user to approve one login, and the
form is never submitted. What changes is the unlock: one passphrase entry starts a
browser session that lasts BROWSER_SESSION_SECONDS, or until the app locks, so a
second fill during that time needs only the approval.

Safari has no helper program. Its extension lives inside the Mac app and is sandboxed:
it can reach only its app group folder. So when the Mac app carries that extension, the
app also listens there (see safari_folder), with its own key and the same protocol.
"""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import secrets
import sys
import threading
import time
from multiprocessing.connection import Client, Listener, answer_challenge, deliver_challenge
from pathlib import Path
from typing import Any, cast

BROWSER_SESSION_SECONDS = 10 * 60
REQUEST_SECONDS = 125
MAX_REQUEST = 16 * 1024
MAX_RESPONSE = 1024 * 1024
# A client gets this long to prove it holds the key.
HANDSHAKE_SECONDS = 5.0
KEY_NAME = ".browser-bridge.key"
SOCKET_NAME = ".browser-bridge.sock"
# sockaddr_un.sun_path is 108 bytes on Linux and 104 on macOS.
MAX_SOCKET_PATH = 100
# The Safari extension inside the Mac app, and the Info.plist key that names the app group
# it shares with the app. packaging/macos/safari/build.sh writes both.
SAFARI_EXTENSION = "LocalPasswordSafari.appex"
APP_GROUP_KEY = "LocalPasswordAppGroup"
APP_GROUP = re.compile(r"[A-Z0-9]{10}\.app\.localpassword")
ERRORS = ("cancelled", "no_matching_login", "unlock_failed", "busy", "request_failed", "timed_out")


class BrowserSession:
    """When a browser fill may skip the passphrase: within the window after one was entered."""

    def __init__(self, seconds: int = BROWSER_SESSION_SECONDS, clock=time.monotonic) -> None:
        self.seconds = seconds
        self.clock = clock
        self._until = 0.0

    def start(self) -> None:
        self._until = self.clock() + self.seconds

    def end(self) -> None:
        self._until = 0.0

    @property
    def active(self) -> bool:
        return self.clock() < self._until

    @property
    def seconds_left(self) -> int:
        return max(0, int(self._until - self.clock() + 0.999))


def _family() -> str:
    return "AF_PIPE" if sys.platform == "win32" else "AF_UNIX"


def address(folder: Path) -> str | None:
    """Where the app listens for the vault in [folder]; None when no private address fits."""
    if sys.platform == "win32":
        user = os.environ.get("USERNAME", "")
        digest = hashlib.sha256(f"{user}\0{folder.resolve()}".encode()).hexdigest()[:24]
        return rf"\\.\pipe\local-password-{digest}"
    path = folder / SOCKET_NAME
    if len(os.fsencode(str(path))) <= MAX_SOCKET_PATH:
        return str(path)
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    if runtime and Path(runtime).is_dir():
        digest = hashlib.sha256(str(folder.resolve()).encode("utf-8")).hexdigest()[:16]
        path = Path(runtime) / f"local-password-{digest}.sock"
        if len(os.fsencode(str(path))) <= MAX_SOCKET_PATH:
            return str(path)
    return None


def safari_folder(contents: Path, home: Path | None = None) -> Path | None:
    """The app group folder the Safari extension reads, or None when this app carries no extension.

    [contents] is the app bundle's Contents folder.
    """
    if not (contents / "PlugIns" / SAFARI_EXTENSION).is_dir():
        return None
    try:
        with (contents / "Info.plist").open("rb") as stream:
            group = plistlib.load(stream).get(APP_GROUP_KEY)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    if not isinstance(group, str) or not APP_GROUP.fullmatch(group):
        return None
    return (home or Path.home()) / "Library" / "Group Containers" / group


def running_app_safari_folder() -> Path | None:
    """safari_folder for this process, when it runs from a Mac app bundle."""
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return None
    return safari_folder(Path(sys.executable).resolve().parents[1])


def _encode(message: dict, limit: int) -> bytes:
    payload = json.dumps(message, ensure_ascii=True).encode("utf-8")
    if len(payload) > limit:
        raise ValueError("Message too large")
    return payload


def parse_request(payload: bytes) -> str:
    """The canonical HTTPS origin a request asks to fill. Raises ValueError otherwise."""
    from browser_native import https_origin

    message = json.loads(payload)
    if not isinstance(message, dict) or set(message) != {"version", "action", "origin"}:
        raise ValueError("Invalid message")
    if type(message["version"]) is not int or message["version"] != 1 or message["action"] != "fill":
        raise ValueError("Unsupported request")
    origin = https_origin(message["origin"])
    if message["origin"] != origin:
        raise ValueError("Expected a canonical origin")
    return origin


def check_response(response: object, origin: str) -> dict:
    """A reply the extension can trust the shape of; anything else becomes request_failed."""
    if isinstance(response, dict) and response.get("ok") is True:
        if (
            set(response) == {"ok", "origin", "username", "password"}
            and response["origin"] == origin
            and isinstance(response["username"], str)
            and isinstance(response["password"], str)
            and response["password"]
        ):
            return response
    elif isinstance(response, dict) and response.get("ok") is False and response.get("error") in ERRORS:
        return {"ok": False, "error": response["error"]}
    return {"ok": False, "error": "request_failed"}


class _Deadline:
    """A connection whose reads give up at a deadline instead of waiting forever."""

    def __init__(self, connection, seconds: float, clock=time.monotonic) -> None:
        self._connection = connection
        self._clock = clock
        self._deadline = clock() + seconds

    def send_bytes(self, data: bytes) -> None:
        self._connection.send_bytes(data)

    def recv_bytes(self, maxlength: int | None = None) -> bytes:
        if not self._connection.poll(max(0.0, self._deadline - self._clock())):
            raise TimeoutError("the client did not answer in time")
        return self._connection.recv_bytes(maxlength)


def authenticate(connection, key: bytes, seconds: float = HANDSHAKE_SECONDS) -> None:
    """The handshake Listener.accept() runs, with a deadline on every read.

    Raises when the client does not prove it holds [key] within [seconds].
    """
    # Both only call send_bytes and recv_bytes, which _Deadline provides.
    bounded = cast(Any, _Deadline(connection, seconds))
    deliver_challenge(bounded, key)
    answer_challenge(bounded, key)


class BridgeServer:
    """Accepts fill requests from the browser host, one at a time, while the app runs.

    [handle] receives the origin and returns the reply. It is called on the listener's
    thread, so the app passes a function that runs its dialogs on the GTK main loop.
    Servers that pass the same [busy] lock answer one request at a time between them.
    """

    def __init__(self, folder: Path, handle, busy: threading.Lock | None = None) -> None:
        self.folder = folder
        self.handle = handle
        self.address = address(folder)
        self._listener: Listener | None = None
        self._thread: threading.Thread | None = None
        self._busy = busy or threading.Lock()
        self._stopping = False
        self._key = b""

    @property
    def key_path(self) -> Path:
        return self.folder / KEY_NAME

    def start(self) -> bool:
        if self.address is None:
            return False
        key = secrets.token_bytes(32)
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            if _family() == "AF_UNIX":
                try:
                    os.unlink(self.address)
                except FileNotFoundError:
                    pass
            previous = os.umask(0o077)
            try:
                # No authkey here: Listener.accept() would run the key check on the
                # accepting thread with no time limit, so one client that never
                # answers would stall every later fill. Each connection's own
                # thread runs it instead, with a deadline.
                self._listener = Listener(self.address, family=_family())
            finally:
                os.umask(previous)
            self._key = key
            descriptor = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="ascii") as stream:
                stream.write(key.hex())
            if sys.platform != "win32":
                os.chmod(self.key_path, 0o600)
        except OSError:
            self.stop()
            return False
        self._thread = threading.Thread(target=self._serve, name="browser-bridge", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stopping = True
        listener, self._listener = self._listener, None
        try:
            self.key_path.unlink()
        except OSError:
            pass
        if listener is not None:
            # Closing does not wake a thread blocked in accept(); a throwaway connection does.
            # It must not authenticate: if the listener thread has already exited, nothing
            # answers the handshake and stop() would wait forever.
            try:
                if self.address is not None:  # A listener exists only when an address did.
                    Client(self.address, family=_family()).close()
            except Exception:
                pass
            try:
                listener.close()
            except OSError:
                pass

    def _serve(self) -> None:
        while not self._stopping and self._listener is not None:
            try:
                connection = self._listener.accept()
            except Exception:
                if self._stopping or self._listener is None:
                    return
                continue
            threading.Thread(target=self._answer, args=(connection,), daemon=True).start()

    def _answer(self, connection) -> None:
        with connection:
            try:
                authenticate(connection, self._key, HANDSHAKE_SECONDS)
            except Exception:
                # A client without the key, or one that never answers, gets nothing.
                return
            try:
                if not connection.poll(10):
                    return
                origin = parse_request(connection.recv_bytes(MAX_REQUEST))
            except Exception:
                self._send(connection, {"ok": False, "error": "request_failed"})
                return
            if not self._busy.acquire(blocking=False):
                self._send(connection, {"ok": False, "error": "busy"})
                return
            try:
                try:
                    reply = check_response(self.handle(origin), origin)
                except Exception:
                    reply = {"ok": False, "error": "request_failed"}
                self._send(connection, reply)
            finally:
                self._busy.release()

    @staticmethod
    def _send(connection, message: dict) -> None:
        try:
            connection.send_bytes(_encode(message, MAX_RESPONSE))
        except (OSError, ValueError, EOFError):
            pass


def request_fill(folder: Path, origin: str, wait_seconds: int = REQUEST_SECONDS) -> dict | None:
    """Ask the running app to fill [origin]. None when no app is listening for this vault."""
    target = address(folder)
    try:
        key = bytes.fromhex((folder / KEY_NAME).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None
    if target is None or len(key) != 32:
        return None
    try:
        connection = Client(target, family=_family(), authkey=key)
    except Exception:
        return None
    with connection:
        try:
            connection.send_bytes(_encode({"version": 1, "action": "fill", "origin": origin}, MAX_REQUEST))
            if not connection.poll(wait_seconds):
                return {"ok": False, "error": "timed_out"}
            return check_response(json.loads(connection.recv_bytes(MAX_RESPONSE)), origin)
        except (OSError, EOFError, ValueError):
            return {"ok": False, "error": "request_failed"}
