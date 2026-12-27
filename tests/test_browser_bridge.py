import json
import os
import plistlib
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import browser_bridge as bridge

ROOT = Path(__file__).resolve().parents[1]


class BrowserSessionTests(unittest.TestCase):
    def test_a_session_lasts_its_window_and_ends_on_lock(self):
        now = [100.0]
        session = bridge.BrowserSession(seconds=600, clock=lambda: now[0])
        self.assertFalse(session.active)
        session.start()
        now[0] += 599
        self.assertTrue(session.active)
        self.assertEqual(session.seconds_left, 1)
        now[0] += 1
        self.assertFalse(session.active)
        session.start()
        session.end()
        self.assertFalse(session.active)

    def test_the_default_window_is_ten_minutes(self):
        self.assertEqual(bridge.BROWSER_SESSION_SECONDS, 600)


class ProtocolTests(unittest.TestCase):
    def test_requests_must_be_canonical_https_fills(self):
        good = json.dumps({"version": 1, "action": "fill", "origin": "https://example.com"}).encode()
        self.assertEqual(bridge.parse_request(good), "https://example.com")
        for message in (
            {"version": 1, "action": "fill", "origin": "http://example.com"},
            {"version": 1, "action": "fill", "origin": "https://Example.com"},
            {"version": 1, "action": "fill", "origin": "https://example.com/login"},
            {"version": 2, "action": "fill", "origin": "https://example.com"},
            {"version": 1, "action": "save", "origin": "https://example.com"},
            {"version": 1, "action": "fill", "origin": "https://example.com", "extra": 1},
            {"version": True, "action": "fill", "origin": "https://example.com"},
        ):
            with self.subTest(message=message), self.assertRaises(ValueError):
                bridge.parse_request(json.dumps(message).encode())

    def test_only_well_formed_replies_for_the_same_origin_pass(self):
        origin = "https://example.com"
        good = {"ok": True, "origin": origin, "username": "ana", "password": "pw"}
        self.assertEqual(bridge.check_response(good, origin), good)
        self.assertEqual(bridge.check_response({"ok": False, "error": "cancelled"}, origin), {"ok": False, "error": "cancelled"})
        for reply in (
            dict(good, origin="https://evil.example"),
            dict(good, password=""),
            dict(good, extra=1),
            {"ok": False, "error": "something else"},
            "not a dict",
        ):
            with self.subTest(reply=reply):
                self.assertEqual(bridge.check_response(reply, origin), {"ok": False, "error": "request_failed"})

    def test_passkey_requests_are_version_two_with_a_secure_origin(self):
        options = {"challenge": "AAEC", "rpId": "example.com"}
        for action in bridge.PASSKEY_ACTIONS:
            for origin in ("https://example.com", "https://login.example.com:8443", "http://localhost:8080"):
                message = {"version": 2, "action": action, "origin": origin, "options": options}
                request = bridge.parse_request(json.dumps(message).encode())
                self.assertEqual(request, bridge.PasskeyRequest(action, origin, options))
                self.assertEqual(bridge.message_for(request), message)
        for message in (
            {"version": 1, "action": "passkey-get", "origin": "https://example.com", "options": options},
            {"version": 2, "action": "passkey-get", "origin": "http://example.com", "options": options},
            {"version": 2, "action": "passkey-get", "origin": "https://example.com:443", "options": options},
            {"version": 2, "action": "passkey-get", "origin": "https://Example.com", "options": options},
            {"version": 2, "action": "passkey-get", "origin": "https://example.com/", "options": options},
            {"version": 2, "action": "passkey-get", "origin": "https://example.com", "options": []},
            {"version": 2, "action": "passkey-get", "origin": "https://example.com"},
            {"version": 2, "action": "passkey-get", "origin": "https://example.com", "options": options, "extra": 1},
            {"version": 2, "action": "passkey-export", "origin": "https://example.com", "options": options},
        ):
            with self.subTest(message=message), self.assertRaises(ValueError):
                bridge.parse_request(json.dumps(message).encode())

    def test_passkey_replies_carry_a_credential_for_the_same_origin(self):
        request = bridge.PasskeyRequest("passkey-get", "https://example.com", {})
        credential = {"id": "AQID", "rawId": "AQID", "type": "public-key", "response": {"clientDataJSON": "e30"}}
        good = {"ok": True, "origin": "https://example.com", "credential": credential}
        self.assertEqual(bridge.check_response(good, request), good)
        for error in ("passkey_exists", "no_matching_passkey", "passkey_refused", "cancelled"):
            self.assertEqual(bridge.check_response({"ok": False, "error": error}, request), {"ok": False, "error": error})
        for reply in (
            dict(good, origin="https://evil.example"),
            dict(good, credential=dict(credential, type="password")),
            dict(good, credential=dict(credential, rawId="BBBB")),
            dict(good, credential={k: v for k, v in credential.items() if k != "response"}),
            dict(good, username="ana", password="pw"),
            {"ok": True, "origin": "https://example.com", "username": "ana", "password": "pw"},
            {"ok": False, "error": "something else"},
        ):
            with self.subTest(reply=reply):
                self.assertEqual(bridge.check_response(reply, request), {"ok": False, "error": "request_failed"})
        # A fill never accepts a passkey reply.
        self.assertEqual(bridge.check_response(good, "https://example.com"), {"ok": False, "error": "request_failed"})

    def test_requests_from_macos_are_accepted_only_by_the_app_group_listener(self):
        hash_ = bridge.b64url(bytes(range(32)))
        get = {"version": 3, "action": "system-passkey-get", "rp_id": "example.com", "client_data_hash": hash_,
               "allow": ["AQID"], "user_verification": "preferred"}
        create = {"version": 3, "action": "system-passkey-create", "rp_id": "login.example.co.uk",
                  "client_data_hash": hash_, "exclude": [], "user_verification": "required",
                  "user_name": "ana@example.com", "user_handle": "dXNlci0x"}
        for message in (get, create):
            with self.subTest(action=message["action"]):
                with self.assertRaises(ValueError):
                    bridge.parse_request(json.dumps(message).encode())
                request = bridge.parse_request(json.dumps(message).encode(), system=True)
                self.assertIsInstance(request, bridge.SystemPasskeyRequest)
                self.assertEqual(request.client_data_hash, bytes(range(32)))
                self.assertEqual(request.origin, f"https://{message['rp_id']}")
                self.assertEqual(bridge.message_for(request), message)
        request = bridge.parse_request(json.dumps(create).encode(), system=True)
        self.assertEqual((request.user_name, request.user_handle), ("ana@example.com", b"user-1"))
        # The extension sends unpadded base64url, the form saved passkeys use.
        for listed in (["AQID="], ["AQ/D"]):
            with self.subTest(listed=listed), self.assertRaises(ValueError):
                bridge.parse_request(json.dumps(dict(get, allow=listed)).encode(), system=True)

    def test_malformed_requests_from_macos_are_refused(self):
        hash_ = bridge.b64url(bytes(32))
        get = {"version": 3, "action": "system-passkey-get", "rp_id": "example.com", "client_data_hash": hash_,
               "allow": [], "user_verification": "preferred"}
        for change in (
            {"rp_id": "com"}, {"rp_id": "co.uk"}, {"rp_id": "Example.com"}, {"rp_id": "192.168.1.1"},
            {"rp_id": ""}, {"rp_id": "example.com."}, {"rp_id": 7},
            {"client_data_hash": bridge.b64url(bytes(31))}, {"client_data_hash": "not base64!"},
            {"allow": "AQID"}, {"allow": [""]}, {"allow": ["AQID"] * 101},
            {"user_verification": "always"}, {"version": 2}, {"extra": 1},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                bridge.parse_request(json.dumps(dict(get, **change)).encode(), system=True)
        create = dict(get, action="system-passkey-create", exclude=[], user_name="ana", user_handle="dXNlci0x")
        del create["allow"]
        bridge.parse_request(json.dumps(create).encode(), system=True)
        for change in ({"user_handle": ""}, {"user_handle": bridge.b64url(bytes(65))}, {"user_name": "x" * 257},
                       {"user_name": None}, {"allow": []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                bridge.parse_request(json.dumps(dict(create, **change)).encode(), system=True)

    def test_replies_to_macos_carry_the_parts_for_the_same_site(self):
        get = bridge.SystemPasskeyRequest("system-passkey-get", "example.com", bytes(32), "preferred", frozenset())
        good = {"ok": True, "rp_id": "example.com", "credential_id": "AQID", "user_handle": "",
                "authenticator_data": "AAAA", "signature": "MEUC"}
        self.assertEqual(bridge.check_response(good, get), good)
        create = bridge.SystemPasskeyRequest("system-passkey-create", "example.com", bytes(32), "preferred",
                                             frozenset(), "ana", b"user-1")
        made = {"ok": True, "rp_id": "example.com", "credential_id": "AQID", "attestation_object": "o2Nm"}
        self.assertEqual(bridge.check_response(made, create), made)
        for error in ("passkey_exists", "no_matching_passkey", "cancelled", "unlock_failed"):
            self.assertEqual(bridge.check_response({"ok": False, "error": error}, get), {"ok": False, "error": error})
        for reply, request in (
            (dict(good, rp_id="evil.example"), get),
            (dict(good, signature=""), get),
            (dict(good, signature="not base64!"), get),
            (dict(good, extra=1), get),
            (made, get),
            (good, create),
            (dict(made, credential_id=""), create),
            ({"ok": True, "origin": "https://example.com", "credential": {}}, get),
            ({"ok": False, "error": "something else"}, get),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(bridge.check_response(reply, request), {"ok": False, "error": "request_failed"})

    def test_a_long_folder_falls_back_to_the_runtime_directory(self):
        with tempfile.TemporaryDirectory() as runtime:
            folder = Path("/" + "x" * 120)
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime}):
                if sys.platform != "win32":
                    self.assertTrue(bridge.address(folder).startswith(runtime))
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": ""}):
                if sys.platform != "win32":
                    self.assertIsNone(bridge.address(folder))


class BridgeRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()) / "local-password"
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder.parent, ignore_errors=True))
        self.calls = []

    def serve(self, handle):
        server = bridge.BridgeServer(self.folder, handle)
        self.assertTrue(server.start())
        self.addCleanup(server.stop)
        return server

    def test_nothing_listening_means_the_host_unlocks_on_its_own(self):
        self.assertIsNone(bridge.request_fill(self.folder, "https://example.com"))

    def test_two_fills_reach_the_running_app(self):
        def handle(origin):
            self.calls.append(origin)
            return {"ok": True, "origin": origin, "username": "ana", "password": f"pw-{len(self.calls)}"}

        server = self.serve(handle)
        if sys.platform != "win32":
            self.assertEqual(oct(server.key_path.stat().st_mode & 0o777), "0o600")
        first = bridge.request_fill(self.folder, "https://example.com")
        second = bridge.request_fill(self.folder, "https://example.com")
        self.assertEqual(first["password"], "pw-1")
        self.assertEqual(second["password"], "pw-2")
        self.assertEqual(self.calls, ["https://example.com"] * 2)

    def test_a_request_right_after_an_answer_is_not_told_the_app_is_busy(self):
        class SlowToFree:
            def __init__(self):
                self.lock = threading.Lock()

            def acquire(self, blocking=True):
                return self.lock.acquire(blocking)

            def release(self):
                time.sleep(0.3)
                self.lock.release()

        server = bridge.BridgeServer(
            self.folder, lambda origin: {"ok": True, "origin": origin, "username": "ana", "password": "pw"}, SlowToFree())
        self.assertTrue(server.start())
        self.addCleanup(server.stop)
        for _ in range(3):
            self.assertEqual(bridge.request_fill(self.folder, "https://example.com").get("password"), "pw")

    def test_the_app_sees_when_the_browser_stops_waiting(self):
        seen = []

        def handle(_request):
            seen.append(server.waiting())
            left.set()
            deadline = time.monotonic() + 10
            while server.waiting() and time.monotonic() < deadline:
                time.sleep(0.02)
            seen.append(server.waiting())
            answered.set()
            return {"ok": False, "error": "timed_out"}

        left, answered = threading.Event(), threading.Event()
        server = self.serve(handle)
        self.assertTrue(server.waiting(), "nobody asked, so nobody left")
        helper = subprocess.Popen([sys.executable, str(ROOT / "browser_native.py")], stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  env={**os.environ, "XDG_DATA_HOME": str(self.folder.parent)})
        self.addCleanup(helper.wait)
        self.addCleanup(helper.kill)
        message = json.dumps({"version": 2, "action": "passkey-create", "origin": "https://example.com",
                              "options": {"challenge": "AAEC"}}).encode()
        assert helper.stdin is not None
        helper.stdin.write(struct.pack("=I", len(message)) + message)
        helper.stdin.flush()
        self.assertTrue(left.wait(20), "the helper did not reach the app")
        # The browser closes the connection at its time limit, or when the page or the browser goes away.
        helper.stdin.close()
        self.assertTrue(answered.wait(20))
        self.assertEqual(seen, [True, False])

    def test_a_passkey_request_reaches_the_running_app(self):
        credential = {"id": "AQID", "rawId": "AQID", "type": "public-key", "response": {"clientDataJSON": "e30"}}

        def handle(request):
            self.calls.append(request)
            return {"ok": True, "origin": request.origin, "credential": credential}

        self.serve(handle)
        request = bridge.PasskeyRequest("passkey-create", "https://example.com", {"challenge": "AAEC"})
        reply = bridge.request_app(self.folder, request)
        self.assertEqual(reply, {"ok": True, "origin": "https://example.com", "credential": credential})
        self.assertEqual(self.calls, [request])

    def test_a_request_from_macos_reaches_the_app_only_through_the_app_group_listener(self):
        answer = {"ok": True, "rp_id": "example.com", "credential_id": "AQID", "user_handle": "dXNlci0x",
                  "authenticator_data": "AAAA", "signature": "MEUC"}

        def handle(request):
            self.calls.append(request)
            return answer

        request = bridge.SystemPasskeyRequest("system-passkey-get", "example.com", bytes(32), "preferred",
                                              frozenset({"AQID"}))
        server = self.serve(handle)
        self.assertEqual(bridge.request_app(self.folder, request), {"ok": False, "error": "request_failed"})
        self.assertEqual(self.calls, [])
        server.stop()
        system = bridge.BridgeServer(self.folder, handle, system=True)
        self.assertTrue(system.start())
        self.addCleanup(system.stop)
        self.assertEqual(bridge.request_app(self.folder, request), answer)
        self.assertEqual(self.calls, [request])

    def test_a_client_without_the_key_is_refused(self):
        self.serve(lambda origin: self.calls.append(origin))
        server_key = (self.folder / bridge.KEY_NAME).read_text()
        (self.folder / bridge.KEY_NAME).write_text("00" * 32)
        self.assertIsNone(bridge.request_fill(self.folder, "https://example.com"))
        self.assertEqual(self.calls, [])
        (self.folder / bridge.KEY_NAME).write_text(server_key)
        self.assertEqual(bridge.request_fill(self.folder, "https://example.com"), {"ok": False, "error": "request_failed"})
        self.assertEqual(self.calls, ["https://example.com"])

    def test_a_second_request_while_one_is_open_is_busy(self):
        release = threading.Event()
        entered = threading.Event()

        def handle(origin):
            entered.set()
            release.wait(10)
            return {"ok": False, "error": "cancelled"}

        self.serve(handle)
        results = []
        worker = threading.Thread(target=lambda: results.append(bridge.request_fill(self.folder, "https://example.com")))
        worker.start()
        self.assertTrue(entered.wait(10))
        self.assertEqual(bridge.request_fill(self.folder, "https://example.com"), {"ok": False, "error": "busy"})
        release.set()
        worker.join(10)
        self.assertEqual(results, [{"ok": False, "error": "cancelled"}])

    def test_a_reply_that_takes_too_long_times_out(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.serve(lambda origin: release.wait(10))
        self.assertEqual(
            bridge.request_fill(self.folder, "https://example.com", wait_seconds=0.2),
            {"ok": False, "error": "timed_out"},
        )

    def test_a_client_that_never_answers_does_not_stall_later_fills(self):
        from multiprocessing.connection import Client

        self.serve(lambda origin: {"ok": True, "origin": origin, "username": "ana", "password": "pw"})
        # Connects, then never answers the key check.
        silent = Client(bridge.address(self.folder), family=bridge._family())
        self.addCleanup(silent.close)
        results = []
        worker = threading.Thread(target=lambda: results.append(bridge.request_fill(self.folder, "https://example.com")))
        worker.start()
        worker.join(bridge.HANDSHAKE_SECONDS - 1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results[0]["password"], "pw")

    def test_a_client_that_never_answers_is_dropped(self):
        from multiprocessing.connection import Client

        with mock.patch.object(bridge, "HANDSHAKE_SECONDS", 0.3):
            self.serve(lambda origin: self.calls.append(origin))
            silent = Client(bridge.address(self.folder), family=bridge._family())
            self.addCleanup(silent.close)
            self.assertTrue(silent.poll(5))
            silent.recv_bytes(256)  # The challenge, left unanswered.
            self.assertTrue(silent.poll(5))
            with self.assertRaises(EOFError):
                silent.recv_bytes(256)
        self.assertEqual(self.calls, [])

    def test_the_handshake_read_gives_up_at_its_deadline(self):
        class Quiet:
            def poll(self, seconds):
                self.waited = seconds
                return False

        quiet = Quiet()
        with self.assertRaises(TimeoutError):
            bridge._Deadline(quiet, 2.0, clock=lambda: 10.0).recv_bytes(256)
        self.assertEqual(quiet.waited, 2.0)

    def test_stopping_removes_the_key_and_the_channel(self):
        server = self.serve(lambda origin: {"ok": False, "error": "cancelled"})
        server.stop()
        self.assertFalse(server.key_path.exists())
        self.assertIsNone(bridge.request_fill(self.folder, "https://example.com"))
        if sys.platform != "win32":
            self.assertFalse(Path(server.address).exists())

    def test_stopping_returns_when_the_listener_thread_is_not_accepting(self):
        # A busy machine can run stop() before the listener thread reaches accept().
        with mock.patch.object(bridge.BridgeServer, "_serve", lambda self: None):
            server = self.serve(lambda origin: {"ok": False, "error": "cancelled"})
        stopped = threading.Event()
        threading.Thread(target=lambda: (server.stop(), stopped.set()), daemon=True).start()
        self.assertTrue(stopped.wait(5))
        self.assertFalse(server.key_path.exists())


    def test_servers_that_share_a_lock_answer_one_request_between_them(self):
        release = threading.Event()
        entered = threading.Event()

        def handle(origin):
            entered.set()
            release.wait(10)
            return {"ok": False, "error": "cancelled"}

        busy = threading.Lock()
        other = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(other, ignore_errors=True))
        for folder in (self.folder, other):
            server = bridge.BridgeServer(folder, handle, busy)
            self.assertTrue(server.start())
            self.addCleanup(server.stop)
        results = []
        worker = threading.Thread(target=lambda: results.append(bridge.request_fill(self.folder, "https://example.com")))
        worker.start()
        self.assertTrue(entered.wait(10))
        self.assertEqual(bridge.request_fill(other, "https://example.com"), {"ok": False, "error": "busy"})
        release.set()
        worker.join(10)
        self.assertEqual(results, [{"ok": False, "error": "cancelled"}])


class SafariFolderTests(unittest.TestCase):
    def setUp(self):
        self.contents = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.contents, ignore_errors=True))
        self.home = Path("/Users/ana")

    def write_info(self, info):
        with (self.contents / "Info.plist").open("wb") as stream:
            plistlib.dump(info, stream)

    def test_the_folder_is_the_app_group_named_in_the_bundle(self):
        (self.contents / "PlugIns" / bridge.SAFARI_EXTENSION).mkdir(parents=True)
        self.write_info({bridge.APP_GROUP_KEY: "ABCDE12345.app.localpassword"})
        self.assertEqual(
            bridge.safari_folder(self.contents, self.home),
            self.home / "Library/Group Containers/ABCDE12345.app.localpassword",
        )

    def test_the_autofill_extension_alone_also_means_the_app_group_folder(self):
        (self.contents / "PlugIns" / bridge.AUTOFILL_EXTENSION).mkdir(parents=True)
        self.write_info({bridge.APP_GROUP_KEY: "ABCDE12345.app.localpassword"})
        self.assertEqual(
            bridge.safari_folder(self.contents, self.home),
            self.home / "Library/Group Containers/ABCDE12345.app.localpassword",
        )

    def test_no_extension_or_no_valid_group_means_no_safari_folder(self):
        self.write_info({bridge.APP_GROUP_KEY: "ABCDE12345.app.localpassword"})
        self.assertIsNone(bridge.safari_folder(self.contents, self.home))
        (self.contents / "PlugIns" / bridge.SAFARI_EXTENSION).mkdir(parents=True)
        for group in (None, "", "group.app.localpassword", "ABCDE12345.app.localpassword/../..", "abcde12345.app.localpassword"):
            with self.subTest(group=group):
                self.write_info({} if group is None else {bridge.APP_GROUP_KEY: group})
                self.assertIsNone(bridge.safari_folder(self.contents, self.home))
        (self.contents / "Info.plist").write_bytes(b"not a plist")
        self.assertIsNone(bridge.safari_folder(self.contents, self.home))

    def test_the_socket_fits_for_a_long_mac_user_name(self):
        # Mac account names are usually shorter; the limit is 100 bytes for the whole path.
        folder = Path("/Users/" + "a" * 16) / "Library/Group Containers/ABCDE12345.app.localpassword"
        if sys.platform != "win32":
            self.assertEqual(bridge.address(folder), str(folder / bridge.SOCKET_NAME))

    def test_a_listener_that_cannot_start_says_why(self):
        with tempfile.TemporaryDirectory() as folder:
            blocker = Path(folder) / "blocked"
            blocker.write_text("not a folder", encoding="utf-8")
            server = bridge.BridgeServer(blocker / "inner", lambda request: {})
            self.assertFalse(server.start())
        self.assertTrue(server.problem.startswith("folder: "), server.problem)

    def test_source_runs_have_no_safari_folder(self):
        self.assertIsNone(bridge.running_app_safari_folder())

    def test_macos_gives_the_app_group_folder_through_foundation(self):
        group = "ABCDE12345.app.localpassword"
        folder = bridge.foundation_group_folder(group)
        if sys.platform != "darwin":
            self.assertIsNone(folder)
            return
        # macOS answers with the usual path even for a process without the entitlement. It uses
        # the account's real home folder, not $HOME (which the test run points elsewhere).
        self.assertIsNotNone(folder)
        assert folder is not None
        self.assertEqual((folder.parent.parent.name, folder.parent.name, folder.name), ("Library", "Group Containers", group))

    def test_the_app_group_is_read_from_the_bundle(self):
        self.assertIsNone(bridge.safari_group(self.contents))
        (self.contents / "PlugIns" / bridge.AUTOFILL_EXTENSION).mkdir(parents=True)
        self.write_info({bridge.APP_GROUP_KEY: "ABCDE12345.app.localpassword"})
        self.assertEqual(bridge.safari_group(self.contents), "ABCDE12345.app.localpassword")


if __name__ == "__main__":
    unittest.main()
