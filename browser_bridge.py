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

The Mac app's AutoFill extension (packaging/macos/autofill) uses that folder too. macOS
hands it passkey requests from Safari and other apps after checking the website itself, so
those requests name the site (rp_id) and the hash of the client data macOS made, instead of
an origin and WebAuthn options. Only the app group listener accepts them (system=True).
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
from dataclasses import dataclass
from multiprocessing.connection import Client, Listener, answer_challenge, deliver_challenge
from pathlib import Path
from typing import Any, cast

import macos_objc

BROWSER_SESSION_SECONDS = 10 * 60
REQUEST_SECONDS = 125
# A passkey request carries the site's options, with lists of credential IDs.
MAX_REQUEST = 64 * 1024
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
AUTOFILL_EXTENSION = "LocalPasswordAutoFill.appex"
APP_GROUP_KEY = "LocalPasswordAppGroup"
APP_GROUP = re.compile(r"[A-Z0-9]{10}\.app\.localpassword")
ERRORS = ("cancelled", "no_matching_login", "unlock_failed", "busy", "request_failed", "timed_out")
# Version 2 of the message format adds passkeys (docs/PASSKEYS.md). Fill stays version 1.
PASSKEY_ACTIONS = ("passkey-create", "passkey-get")
PASSKEY_ERRORS = ("passkey_exists", "no_matching_passkey", "passkey_refused")
# Version 3: passkey requests from macOS through the AutoFill extension (docs/PASSKEYS.md).
SYSTEM_ACTIONS = ("system-passkey-create", "system-passkey-get")
SYSTEM_GET_KEYS = {"version", "action", "rp_id", "client_data_hash", "allow", "user_verification"}
SYSTEM_CREATE_KEYS = {"version", "action", "rp_id", "client_data_hash", "exclude", "user_verification",
                      "user_name", "user_handle"}
MAX_SYSTEM_TEXT = 256
MAX_LISTED_IDS = 100


@dataclass(frozen=True)
class PasskeyRequest:
    """A page asking to create a passkey or sign in with one.

    [origin] is the page's origin as the browser reported it, never as the page claimed;
    [options] are the WebAuthn options as JSON, which the app checks before using.
    """

    action: str
    origin: str
    options: dict


@dataclass(frozen=True)
class SetupLink:
    """A website's set-up link, from a second copy of the app that was started to open it (setup_links)."""

    link: str


@dataclass(frozen=True)
class SystemPasskeyRequest:
    """macOS asking, through the AutoFill extension, to create a passkey or sign in with one.

    macOS has already checked that the website may use [rp_id], and made the client data
    itself: the app signs [client_data_hash] and never sees the page. [credential_ids] are
    the IDs the site allows (sign-in) or already has (create), base64url.
    """

    action: str
    rp_id: str
    client_data_hash: bytes
    user_verification: str
    credential_ids: frozenset[str]
    user_name: str = ""
    user_handle: bytes = b""

    @property
    def origin(self) -> str:
        return f"https://{self.rp_id}"


def _b64url_bytes(value: object, *, low: int, high: int) -> bytes:
    import base64
    import binascii

    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", value) or len(value) > 4 * high:
        raise ValueError("Expected base64url")
    try:
        data = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Expected base64url") from exc
    if not low <= len(data) <= high:
        raise ValueError("Unexpected length")
    return data


def system_rp_id(value: object) -> str:
    """[value] when it names a website that may have passkeys: a lowercase domain, not a public suffix."""
    import passkey_requests
    import passkey_sites

    if not isinstance(value, str) or not value or len(value) > 253 or value != value.lower():
        raise ValueError("Invalid rp_id")
    rules = passkey_requests.suffix_rules()
    if not passkey_sites.rp_id_allowed(value, f"https://{value}", rules):
        raise ValueError("Invalid rp_id")
    # A site's own host is always allowed above; a whole suffix such as "com" never is.
    if value != "localhost" and passkey_sites.public_suffix(value, rules) == value:
        raise ValueError("Invalid rp_id")
    return value


def _system_request(message: dict) -> SystemPasskeyRequest:
    action = message["action"]
    if set(message) != (SYSTEM_GET_KEYS if action == "system-passkey-get" else SYSTEM_CREATE_KEYS):
        raise ValueError("Invalid message")
    listed = message["allow" if action == "system-passkey-get" else "exclude"]
    if not isinstance(listed, list) or len(listed) > MAX_LISTED_IDS:
        raise ValueError("Invalid credential list")
    ids = frozenset(b64url(_b64url_bytes(entry, low=1, high=1023)) for entry in listed)
    if message["user_verification"] not in ("required", "preferred", "discouraged"):
        raise ValueError("Invalid user verification")
    request = SystemPasskeyRequest(
        action=action,
        rp_id=system_rp_id(message["rp_id"]),
        client_data_hash=_b64url_bytes(message["client_data_hash"], low=32, high=32),
        user_verification=message["user_verification"],
        credential_ids=ids,
    )
    if action == "system-passkey-create":
        name = message["user_name"]
        if not isinstance(name, str) or len(name) > MAX_SYSTEM_TEXT:
            raise ValueError("Invalid user name")
        handle = _b64url_bytes(message["user_handle"], low=1, high=64)
        request = SystemPasskeyRequest(action, request.rp_id, request.client_data_hash, request.user_verification,
                                       ids, name, handle)
    return request


def passkey_origin(value: object) -> str:
    """[value] when it is a canonical origin that may use passkeys: https, or http on localhost."""
    from passkey_sites import is_secure, parse_origin

    if not isinstance(value, str) or len(value) > 300:
        raise ValueError("Invalid origin")
    parsed = parse_origin(value)
    if parsed is None or not is_secure(parsed):
        raise ValueError("Passkeys need a secure origin")
    default = 443 if parsed.scheme == "https" else 80
    if parsed.port == default:
        raise ValueError("Expected a canonical origin")
    return value


def parse_message(message: object, *, system: bool = False,
                  links: bool = False) -> str | PasskeyRequest | SystemPasskeyRequest | SetupLink:
    """The origin a fill request asks for, or the passkey request. Raises ValueError otherwise.

    Requests from macOS's AutoFill extension (version 3) are accepted only when [system] is
    set, which only the app group listener does. Set-up links (version 4) are accepted only when
    [links] is set: the app takes them from another copy of itself, never from a browser.
    """
    from browser_native import https_origin

    if not isinstance(message, dict) or type(message.get("version")) is not int:
        raise ValueError("Invalid message")
    if message["version"] == 3 and message.get("action") in SYSTEM_ACTIONS:
        if not system:
            raise ValueError("Unsupported request")
        return _system_request(message)
    if links and message["version"] == 4 and message.get("action") == "setup-link":
        from setup_links import is_setup_link

        if set(message) != {"version", "action", "link"} or not isinstance(message["link"], str):
            raise ValueError("Invalid message")
        if not is_setup_link(message["link"]):
            raise ValueError("Invalid link")
        return SetupLink(message["link"])
    if message["version"] == 2 and message.get("action") in PASSKEY_ACTIONS:
        if set(message) != {"version", "action", "origin", "options"} or not isinstance(message["options"], dict):
            raise ValueError("Invalid message")
        return PasskeyRequest(message["action"], passkey_origin(message["origin"]), message["options"])
    if set(message) != {"version", "action", "origin"}:
        raise ValueError("Invalid message")
    if message["version"] != 1 or message["action"] != "fill":
        raise ValueError("Unsupported request")
    origin = https_origin(message["origin"])
    if message["origin"] != origin:
        raise ValueError("Expected a canonical origin")
    return origin


def b64url(data: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def message_for(request: str | PasskeyRequest | SystemPasskeyRequest | SetupLink) -> dict:
    """The message that carries [request]: the inverse of parse_message."""
    if isinstance(request, SetupLink):
        return {"version": 4, "action": "setup-link", "link": request.link}
    if isinstance(request, SystemPasskeyRequest):
        message = {"version": 3, "action": request.action, "rp_id": request.rp_id,
                   "client_data_hash": b64url(request.client_data_hash),
                   "user_verification": request.user_verification}
        if request.action == "system-passkey-get":
            message["allow"] = sorted(request.credential_ids)
        else:
            message.update(exclude=sorted(request.credential_ids), user_name=request.user_name,
                           user_handle=b64url(request.user_handle))
        return message
    if isinstance(request, PasskeyRequest):
        return {"version": 2, "action": request.action, "origin": request.origin, "options": request.options}
    return {"version": 1, "action": "fill", "origin": request}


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
    """The app group folder the Safari and AutoFill extensions read, or None when this app carries neither.

    [contents] is the app bundle's Contents folder.
    """
    group = safari_group(contents)
    return None if group is None else (home or Path.home()) / "Library" / "Group Containers" / group


def safari_group(contents: Path) -> str | None:
    """The app group the Safari and AutoFill extensions share with the app, or None when it carries neither."""
    if not any((contents / "PlugIns" / name).is_dir() for name in (SAFARI_EXTENSION, AUTOFILL_EXTENSION)):
        return None
    try:
        with (contents / "Info.plist").open("rb") as stream:
            group = plistlib.load(stream).get(APP_GROUP_KEY)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    if not isinstance(group, str) or not APP_GROUP.fullmatch(group):
        return None
    return group


def foundation_group_folder(group: str) -> Path | None:
    """Ask macOS (NSFileManager) for the app group folder; None when it cannot be asked.

    From macOS 15 an app may use its app group folder only if it gets the path from
    FileManager's containerURL(forSecurityApplicationGroupIdentifier:): a path built by
    hand is refused with "Operation not permitted".
    """
    objc = macos_objc.load()
    if objc is None:
        return None
    with objc.pool():
        manager = objc.send(objc.cls("NSFileManager"), "defaultManager")
        name = objc.string(group)
        if not name:
            return None
        url = objc.send(manager, "containerURLForSecurityApplicationGroupIdentifier:", name, argtypes=[macos_objc.pointer])
        text = objc.text(objc.send(url, "path"))
        return Path(text) if text else None


def running_app_safari_folder() -> Path | None:
    """The app group folder for this process, when it runs from a Mac app bundle with an extension.

    Asks macOS for it first (the only way macOS 15 lets the app write there); the path
    built by hand is only a fallback for when the runtime cannot be reached.
    """
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return None
    contents = Path(sys.executable).resolve().parents[1]
    group = safari_group(contents)
    if group is None:
        return None
    return foundation_group_folder(group) or safari_folder(contents)


def _encode(message: dict, limit: int) -> bytes:
    payload = json.dumps(message, ensure_ascii=True).encode("utf-8")
    if len(payload) > limit:
        raise ValueError("Message too large")
    return payload


def parse_request(payload: bytes, *, system: bool = False,
                  links: bool = False) -> str | PasskeyRequest | SystemPasskeyRequest | SetupLink:
    """The canonical HTTPS origin a fill request asks for, or a passkey request. Raises ValueError otherwise."""
    return parse_message(json.loads(payload), system=system, links=links)


def _is_b64url(value: object, *, empty: bool = False) -> bool:
    return isinstance(value, str) and (empty or bool(value)) and re.fullmatch(r"[A-Za-z0-9_-]*", value) is not None


def _is_credential(value: object) -> bool:
    """The rough shape of a PublicKeyCredential as JSON: what the extension hands to the page."""
    if not isinstance(value, dict) or value.get("type") != "public-key":
        return False
    response = value.get("response")
    return (isinstance(value.get("id"), str) and value.get("rawId") == value["id"] and isinstance(response, dict)
            and isinstance(response.get("clientDataJSON"), str))


def check_response(response: object, request: str | PasskeyRequest | SystemPasskeyRequest | SetupLink) -> dict:
    """A reply the extension can trust the shape of; anything else becomes request_failed."""
    if isinstance(request, SetupLink):
        return {"ok": True} if response == {"ok": True} else {"ok": False, "error": "request_failed"}
    if isinstance(request, SystemPasskeyRequest):
        if isinstance(response, dict) and response.get("ok") is True:
            if request.action == "system-passkey-get":
                fields = {"ok", "rp_id", "credential_id", "user_handle", "authenticator_data", "signature"}
                parts: tuple[str, ...] = ("credential_id", "authenticator_data", "signature")
            else:
                fields = {"ok", "rp_id", "credential_id", "attestation_object"}
                parts = ("credential_id", "attestation_object")
            if (set(response) == fields and response["rp_id"] == request.rp_id
                    and all(_is_b64url(response[part]) for part in parts)
                    and (request.action != "system-passkey-get" or _is_b64url(response["user_handle"], empty=True))):
                return response
        elif isinstance(response, dict) and response.get("ok") is False and response.get("error") in ERRORS + PASSKEY_ERRORS:
            return {"ok": False, "error": response["error"]}
        return {"ok": False, "error": "request_failed"}
    if isinstance(request, PasskeyRequest):
        if isinstance(response, dict) and response.get("ok") is True:
            if (set(response) == {"ok", "origin", "credential"} and response["origin"] == request.origin
                    and _is_credential(response["credential"])):
                return response
        elif isinstance(response, dict) and response.get("ok") is False and response.get("error") in ERRORS + PASSKEY_ERRORS:
            return {"ok": False, "error": response["error"]}
        return {"ok": False, "error": "request_failed"}
    origin = request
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

    [handle] receives the origin to fill (a string) or a PasskeyRequest and returns the reply. It is called on the listener's
    thread, so the app passes a function that runs its dialogs on the GTK main loop.
    Servers that pass the same [busy] lock answer one request at a time between them.
    Only a server started with [system] accepts passkey requests from macOS (SystemPasskeyRequest).
    """

    def __init__(self, folder: Path, handle, busy: threading.Lock | None = None, *, system: bool = False) -> None:
        self.folder = folder
        self.handle = handle
        self._caller = None
        self.system = system
        self.address = address(folder)
        self._listener: Listener | None = None
        self._thread: threading.Thread | None = None
        self._busy = busy or threading.Lock()
        self._stopping = False
        self._key = b""
        # Why start() failed, for Settings (never a secret): the step and the system's reason.
        self.problem = ""

    @property
    def key_path(self) -> Path:
        return self.folder / KEY_NAME

    def start(self) -> bool:
        if self.address is None:
            self.problem = "socket path too long"
            return False
        key = secrets.token_bytes(32)
        step = "folder"
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            if _family() == "AF_UNIX":
                step = "old socket"
                try:
                    os.unlink(self.address)
                except FileNotFoundError:
                    pass
            step = "socket"
            previous = os.umask(0o077)
            try:
                # No authkey here: Listener.accept() would run the key check on the
                # accepting thread with no time limit, so one client that never
                # answers would stall every later fill. Each connection's own
                # thread runs it instead, with a deadline.
                self._listener = self._listen(self.address)
            finally:
                os.umask(previous)
            self._key = key
            step = "key"
            descriptor = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="ascii") as stream:
                stream.write(key.hex())
            if sys.platform != "win32":
                os.chmod(self.key_path, 0o600)
        except OSError as exc:
            self.problem = f"{step}: {exc.strerror or type(exc).__name__}"
            self.stop()
            return False
        self.problem = ""
        self._thread = threading.Thread(target=self._serve, name="browser-bridge", daemon=True)
        self._thread.start()
        return True

    @staticmethod
    def _listen(address: str) -> Listener:
        # On Windows the pipe of a listener that was just stopped can take a moment to go,
        # and making a new one with its name fails until then (restarting browser fill).
        attempts = 20 if _family() == "AF_PIPE" else 1
        for attempt in range(attempts):
            try:
                return Listener(address, family=_family())
            except OSError:
                if attempt == attempts - 1:
                    raise
                time.sleep(0.05)
        raise AssertionError("unreachable")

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
                request = parse_request(connection.recv_bytes(MAX_REQUEST), system=self.system, links=not self.system)
            except Exception:
                self._send(connection, {"ok": False, "error": "request_failed"})
                return
            if isinstance(request, SetupLink):
                # Answered at once: the app shows the link when no other question is open.
                try:
                    self._send(connection, check_response(self.handle(request), request))
                except Exception:
                    self._send(connection, {"ok": False, "error": "request_failed"})
                return
            if not self._busy.acquire(blocking=False):
                self._send(connection, {"ok": False, "error": "busy"})
                return
            self._caller = connection
            try:
                reply = check_response(self.handle(request), request)
            except Exception:
                reply = {"ok": False, "error": "request_failed"}
            finally:
                # Before the answer goes out: whoever gets it may ask again at once.
                self._caller = None
                self._busy.release()
            self._send(connection, reply)

    def waiting(self) -> bool:
        """Whether the caller of the request now being handled still waits for the answer.

        A caller sends nothing after its request, so anything to read means that it closed the connection.
        """
        caller = self._caller
        try:
            return caller is None or not caller.poll(0)
        except (OSError, EOFError):
            return False

    @staticmethod
    def _send(connection, message: dict) -> None:
        try:
            connection.send_bytes(_encode(message, MAX_RESPONSE))
        except (OSError, ValueError, EOFError):
            pass


def request_fill(folder: Path, origin: str, wait_seconds: int = REQUEST_SECONDS) -> dict | None:
    """Ask the running app to fill [origin]. None when no app is listening for this vault."""
    return request_app(folder, origin, wait_seconds)


def request_app(folder: Path, request: str | PasskeyRequest | SystemPasskeyRequest | SetupLink,
                wait_seconds: int = REQUEST_SECONDS) -> dict | None:
    """Hand [request] to the running app. None when no app is listening for this vault."""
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
            connection.send_bytes(_encode(message_for(request), MAX_REQUEST))
            if not connection.poll(wait_seconds):
                return {"ok": False, "error": "timed_out"}
            return check_response(json.loads(connection.recv_bytes(MAX_RESPONSE)), request)
        except (OSError, EOFError, ValueError):
            return {"ok": False, "error": "request_failed"}
