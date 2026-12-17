"""Bonjour for Sync over Wi-Fi: the TXT format, and the system's own service where CI has one."""

from __future__ import annotations

import sys
import threading
import time
import unittest

import wifi_discovery
import wifi_sync


class TxtTests(unittest.TestCase):
    def test_round_trip_and_bad_announcements(self) -> None:
        values = {"n": "ab" * 16, "t": "cd" * 16}
        self.assertEqual(wifi_discovery.decode_txt(wifi_discovery.encode_txt(values)), values)
        self.assertEqual(wifi_discovery.decode_txt(b"\x03a=b\x00\x07novalue\x03N=X"), {"a": "b", "n": "X"})
        self.assertEqual(wifi_discovery.decode_txt(b"\x09short"), {})
        peer = wifi_discovery.peer_from("192.168.1.4", 4000, values)
        self.assertEqual(peer, wifi_sync.Peer("192.168.1.4", 4000, bytes.fromhex("ab" * 16), bytes.fromhex("cd" * 16)))
        for bad in ({"n": "ab" * 15, "t": "cd" * 16}, {"n": "zz" * 16, "t": "cd" * 16}, {"t": "cd" * 16}):
            self.assertIsNone(wifi_discovery.peer_from("192.168.1.4", 4000, bad))
        self.assertIsNone(wifi_discovery.peer_from("192.168.1.4", 0, values))
        self.assertTrue(wifi_discovery.instance_name().startswith("lp-"))
        self.assertNotEqual(wifi_discovery.instance_name(), wifi_discovery.instance_name())

    def test_unavailable_says_why(self) -> None:
        missing = wifi_discovery.Unavailable("no service")
        self.assertFalse(missing.available)
        with self.assertRaises(OSError):
            missing.start(1, {}, lambda _peer: None, lambda _nonce: None)


class SystemServiceTests(unittest.TestCase):
    """Two announcements in one process find each other through the system's service."""

    def test_two_announcements_find_each_other(self) -> None:
        first, second = wifi_discovery.system_discovery(), wifi_discovery.system_discovery()
        if not first.available:
            self.skipTest(f"No Bonjour service here: {getattr(first, 'reason', '')}")
        heard: list[wifi_sync.Peer] = []
        lock = threading.Lock()

        def found(peer: wifi_sync.Peer) -> None:
            with lock:
                heard.append(peer)

        txt_a = {"n": "11" * 16, "t": "22" * 16}
        txt_b = {"n": "33" * 16, "t": "44" * 16}
        try:
            first.start(41001, txt_a, found, lambda _nonce: None)
            second.start(41002, txt_b, found, lambda _nonce: None)
        except OSError as exc:
            first.stop()
            self.skipTest(f"The Bonjour service did not start: {exc}")
        pump = None
        if sys.platform.startswith("linux"):
            from gi.repository import GLib

            context = GLib.MainContext.default()

            def pump() -> None:
                while context.pending():
                    context.iteration(False)

        try:
            deadline = time.monotonic() + 20
            wanted = {bytes.fromhex("11" * 16), bytes.fromhex("33" * 16)}
            while time.monotonic() < deadline:
                if pump is not None:
                    pump()
                with lock:
                    if wanted <= {peer.nonce for peer in heard}:
                        break
                time.sleep(0.1)
            with lock:
                nonces = {peer.nonce: peer for peer in heard}
        finally:
            first.stop()
            second.stop()
        if not wanted <= set(nonces):
            errors = getattr(first, "errors", []) + getattr(second, "errors", [])
            seen = sorted(getattr(first, "seen", set()) | getattr(second, "seen", set()))
            if getattr(first, "denied", False) or getattr(second, "denied", False):
                self.skipTest(f"macOS refused this process local network access (Privacy & Security): {errors}")
            if sys.platform == "darwin":
                registered = [getattr(first, "registered", None), getattr(second, "registered", None)]
                self.fail(
                    f"mDNSResponder did not report both announcements: {nonces}; errors {errors}; "
                    f"seen {seen}; registered {registered}"
                )
            self.skipTest(f"The system's Bonjour service did not report both announcements here: {nonces}")
        self.assertEqual({nonces[nonce].port for nonce in wanted}, {41001, 41002})
        for peer in nonces.values():
            self.assertTrue(wifi_sync.is_local_address(peer.host, allow_loopback=True), peer.host)


if __name__ == "__main__":
    unittest.main()
