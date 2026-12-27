"""Run the Mac AutoFill extension's Swift bridge code against the real Python bridge.

Usage: python tools/check_autofill_bridge.py PATH_TO_CHECK_BINARY

The binary is packaging/macos/autofill/check/main.swift built with BridgeClient.swift,
SystemRequests.swift and Texts.swift (packaging/macos/autofill/build.sh does that). Each case
uses a fresh temporary folder and synthetic passkeys. Exits non-zero on the first difference.
"""
from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import browser_bridge  # noqa: E402

HASH = hashlib.sha256(b"client data made by macOS").digest()
REFUSED = {"ok": False, "error": "request_failed"}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def run(binary: Path, folder: object, *arguments: str, fields: dict | None = None) -> object:
    stdin = json.dumps(fields).encode() if fields is not None else None
    result = subprocess.run([str(binary), str(folder), *arguments], input=stdin, capture_output=True, timeout=60)
    if result.returncode not in (0, 1):
        raise SystemExit(f"{arguments}: the check program failed: {result.stderr.decode()}")
    return json.loads(result.stdout)


def expect(name: str, actual: object, expected: object) -> None:
    if actual != expected:
        raise SystemExit(f"{name}: expected {expected!r}, got {actual!r}")
    print(f"ok - {name}")


def serve(folder: Path, handle, *, system: bool = True) -> browser_bridge.BridgeServer:
    server = browser_bridge.BridgeServer(folder, handle, system=system)
    if not server.start():
        raise SystemExit("The Python bridge did not start")
    return server


def main(binary: Path) -> None:
    get = {"rp_id": "example.com", "client_data_hash": b64(HASH), "allow": [b64(b"\x01\x02\x03")],
           "user_verification": "preferred"}
    create = {"rp_id": "example.com", "client_data_hash": b64(HASH), "exclude": [], "user_verification": "required",
              "user_name": "ana@example.com", "user_handle": b64(b"user-1")}
    signed = {"ok": True, "rp_id": "example.com", "credential_id": "AQID", "user_handle": "dXNlci0x",
              "authenticator_data": "AAAA", "signature": "MEUCIQ"}
    made = {"ok": True, "rp_id": "example.com", "credential_id": "AQID", "attestation_object": "o2NmbXQ"}

    texts = run(binary, "-", "texts")
    expect("every text has Spanish", texts["missing"], [])
    expect("Spanish for a Spanish Mac", texts["es"], "Confirma con Touch ID o en la app Local Password.")

    for kind, identifier, origin in (
        ("url", "https://Login.Example.com/sign-in?next=1", "https://login.example.com"),
        ("url", "https://example.com:443/", "https://example.com"),
        ("url", "https://example.com:8443/", "https://example.com:8443"),
        ("url", "http://example.com/", None),
        ("url", "not a url", None),
        ("domain", "Example.COM", "https://example.com"),
        ("domain", "example.com.", None),
        ("domain", "exa mple.com", None),
    ):
        expect(f"the fill origin for {identifier}", run(binary, "-", "origin", kind, identifier), origin)
        if origin is not None:
            expect(f"the app accepts {origin}", browser_bridge.parse_message(
                {"version": 1, "action": "fill", "origin": origin}), origin)

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        expect("no app running", run(binary, folder, "get", fields=get), {"ok": False, "error": "app_not_running"})
        calls: list = []
        server = serve(folder, lambda request: calls.append(request) or dict(signed))
        try:
            expect("a sign-in the app approved", run(binary, folder, "get", fields=get), signed)
            request = calls[-1]
            expect("the app got the site", request.rp_id, "example.com")
            expect("the app got the client data hash", request.client_data_hash, HASH)
            expect("the app got the allowed IDs", request.credential_ids, frozenset({"AQID"}))
        finally:
            server.stop()
        calls.clear()
        server = serve(folder, lambda request: calls.append(request) or dict(made))
        try:
            expect("a passkey the app made", run(binary, folder, "create", fields=create), made)
            request = calls[-1]
            expect("the app got the account", (request.user_name, request.user_handle), ("ana@example.com", b"user-1"))
            expect("the app got the verification wanted", request.user_verification, "required")
            expect("a public suffix is refused by the app",
                   run(binary, folder, "create", fields=dict(create, rp_id="co.uk")), REFUSED)
            expect("the app was not asked for it", len(calls), 1)
        finally:
            server.stop()
        waits: list = []

        def watch(_request) -> dict:
            waits.append(server.waiting())
            deadline = time.monotonic() + 20
            while server.waiting() and time.monotonic() < deadline:
                time.sleep(0.05)
            waits.append(server.waiting())
            return {"ok": False, "error": "timed_out"}

        server = serve(folder, watch)
        try:
            expect("a request the person cancelled", run(binary, folder, "leave", fields=create), REFUSED)
            for _ in range(200):  # The app's side ends a moment after the extension's.
                if len(waits) == 2:
                    break
                time.sleep(0.05)
            expect("the app saw that nobody waits any more", waits, [True, False])
        finally:
            server.stop()

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        server = serve(folder, lambda request: dict(signed))
        try:
            expect("a sign-in for another site is dropped",
                   run(binary, folder, "get", fields=dict(get, rp_id="other.example")), REFUSED)
        finally:
            server.stop()
        for error in ("no_matching_passkey", "cancelled", "passkey_exists", "unlock_failed"):
            server = serve(folder, lambda request, error=error: {"ok": False, "error": error})
            try:
                expect(f"the app's {error}", run(binary, folder, "get", fields=get), {"ok": False, "error": error})
            finally:
                server.stop()
        server = serve(folder, lambda request: {"ok": True, "origin": "https://example.com", "credential": {}})
        try:
            expect("a browser-style reply is dropped", run(binary, folder, "get", fields=get), REFUSED)
        finally:
            server.stop()

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        calls = []
        server = serve(folder, lambda request: calls.append(request) or dict(signed), system=False)
        try:
            expect("the vault folder's listener refuses macOS requests", run(binary, folder, "get", fields=get), REFUSED)
            expect("and never asks the app", calls, [])
        finally:
            server.stop()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]))
