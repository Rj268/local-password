"""Run the Safari extension's Swift bridge client against the real Python bridge.

Usage: python tools/check_safari_bridge.py PATH_TO_CHECK_BINARY

The binary is packaging/macos/safari/check/main.swift built with BridgeClient.swift and
SafariWebExtensionHandler.swift (packaging/macos/safari/build.sh does that). Each case uses
a fresh temporary folder and synthetic logins. Exits non-zero on the first difference.
"""
from __future__ import annotations

import json
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import browser_bridge  # noqa: E402

ORIGIN = "https://example.com"
_last = [time.monotonic()]


def run(binary: Path, folder: Path, origin: str = ORIGIN, message: object | None = None) -> dict:
    arguments = [str(binary), str(folder), origin] + (["message"] if message is not None else [])
    stdin = json.dumps(message).encode() if message is not None else None
    for attempt in (1, 2):
        started = time.monotonic()
        result = subprocess.run(arguments, input=stdin, capture_output=True, timeout=60, check=True)
        seconds = time.monotonic() - started
        reply = json.loads(result.stdout)
        # A busy build machine can stall past the handshake limit, before the app sees the request: ask once more.
        if attempt == 2 or reply.get("error") != "request_failed" or seconds < browser_bridge.HANDSHAKE_SECONDS:
            break
        print(f"note - no handshake within {seconds:.1f} s; asking once more", flush=True)
    return reply


def expect(name: str, actual: object, expected: object) -> None:
    # Both sides give up on a stalled handshake after 5 seconds, so the time tells a slow machine from a bug.
    seconds = time.monotonic() - _last[0]
    _last[0] = time.monotonic()
    if actual != expected:
        raise SystemExit(f"{name}: expected {expected!r}, got {actual!r} after {seconds:.1f} seconds")
    print(f"ok - {name} ({seconds:.1f} s)", flush=True)


def serve(folder: Path, handle) -> browser_bridge.BridgeServer:
    server = browser_bridge.BridgeServer(folder, handle)
    if not server.start():
        raise SystemExit("The Python bridge did not start")
    return server


def impostor(path: str, seen: list[bytes]) -> socket.socket:
    """A listener that does not hold the key: it skips checking the client and then cannot answer."""
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(1)

    def frame(connection: socket.socket) -> bytes:
        header = connection.recv(4, socket.MSG_WAITALL)
        if len(header) < 4:
            return b""
        return connection.recv(struct.unpack("!i", header)[0], socket.MSG_WAITALL)

    def send(connection: socket.socket, data: bytes) -> None:
        connection.sendall(struct.pack("!i", len(data)) + data)

    def answer() -> None:
        connection, _ = listener.accept()
        with connection:
            send(connection, b"#CHALLENGE#{sha256}" + b"\x01" * 40)
            frame(connection)
            send(connection, b"#WELCOME#")
            frame(connection)
            send(connection, b"{sha256}" + b"\x00" * 32)
            while data := frame(connection):
                seen.append(data)

    threading.Thread(target=answer, daemon=True).start()
    return listener


def main(binary: Path) -> None:
    login = {"ok": True, "origin": ORIGIN, "username": "synthetic-user", "password": "synthetic-password"}
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        expect("no app running", run(binary, folder), {"ok": False, "error": "app_not_running"})

        calls: list[str] = []
        server = serve(folder, lambda origin: calls.append(origin) or dict(login))
        try:
            expect("an approved login", run(binary, folder), login)
            expect("the app saw the origin", calls, [ORIGIN])
            expect("a second fill", run(binary, folder), login)
            expect("a non-canonical origin is refused by the app",
                   run(binary, folder, "https://Example.com"), {"ok": False, "error": "request_failed"})
            expect("the app was not asked for it", calls, [ORIGIN, ORIGIN])
            key = (folder / browser_bridge.KEY_NAME).read_text()
            (folder / browser_bridge.KEY_NAME).write_text("00" * 32)
            expect("a wrong key fails the handshake", run(binary, folder), {"ok": False, "error": "request_failed"})
            expect("the app was not asked after a wrong key", len(calls), 2)
            (folder / browser_bridge.KEY_NAME).write_text(key)
        finally:
            server.stop()

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        server = serve(folder, lambda origin: {"ok": False, "error": "no_matching_login"})
        try:
            expect("an error from the app", run(binary, folder), {"ok": False, "error": "no_matching_login"})
        finally:
            server.stop()

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        server = serve(folder, lambda origin: {"ok": True, "origin": "https://other.example", "username": "u", "password": "p"})
        try:
            expect("a login for another site is dropped", run(binary, folder), {"ok": False, "error": "request_failed"})
        finally:
            server.stop()

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / browser_bridge.KEY_NAME).write_text("ab" * 32)
        seen: list[bytes] = []
        listener = impostor(str(folder / browser_bridge.SOCKET_NAME), seen)
        try:
            expect("a listener without the key is refused", run(binary, folder), {"ok": False, "error": "request_failed"})
            expect("it never receives the request", [data for data in seen if b"origin" in data], [])
        finally:
            listener.close()

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        refused = {"ok": False, "error": "request_failed"}
        for message in (None, "fill", {"version": 1, "action": "fill"},
                        {"version": 1, "action": "save", "origin": ORIGIN},
                        {"version": True, "action": "fill", "origin": ORIGIN},
                        {"version": 1, "action": "fill", "origin": "http://example.com"},
                        {"version": 1, "action": "fill", "origin": ORIGIN, "extra": 1}):
            expect(f"the handler refuses {message!r}", run(binary, folder, message=message if message is not None else 0), refused)
        # Outside the Mac app there is no app group, so a well-formed request finds no app.
        expect("the handler accepts a well-formed request",
               run(binary, folder, message={"version": 1, "action": "fill", "origin": ORIGIN}),
               {"ok": False, "error": "app_not_running"})


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]))
