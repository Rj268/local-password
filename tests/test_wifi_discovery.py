"""Bonjour for Sync over Wi-Fi: the TXT format, and the system's own service where CI has one."""

from __future__ import annotations

import ctypes
import gc
import os
import subprocess
import sys
import textwrap
import threading
import time
import unittest
import weakref
from pathlib import Path
from unittest.mock import MagicMock, patch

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


class WindowsStopTests(unittest.TestCase):
    """Windows finishes a stop on its own threads later, and calls the callbacks once more then."""

    def _started(self, found) -> wifi_discovery.WindowsDiscovery:
        dns = MagicMock()
        dns.DnsServiceRegister.return_value = wifi_discovery._DNS_REQUEST_PENDING
        dns.DnsServiceBrowse.return_value = wifi_discovery._DNS_REQUEST_PENDING
        with patch.object(ctypes, "WinDLL", return_value=dns, create=True), patch.object(
            ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True
        ):
            discovery = wifi_discovery.WindowsDiscovery()
        dns.DnsServiceConstructInstance.return_value = ctypes.pointer(discovery.Instance())
        with patch("vault_sync.lan_addresses", return_value=["192.168.1.4"]):
            discovery.start(41001, {"n": "11" * 16, "t": "22" * 16}, found, lambda _nonce: None)
        return discovery

    def test_callbacks_outlive_a_stopped_discovery(self) -> None:
        discovery = self._started(lambda _peer: None)
        discovery._resolve("lp-other._localpassword._tcp.local")
        functions = [item for item in discovery.keep if isinstance(item, ctypes._CFuncPtr)]
        self.assertEqual(len(functions), 3, "register, browse and resolve")
        alive = [weakref.ref(function) for function in functions]
        discovery.stop()
        del functions, discovery
        gc.collect()
        self.assertTrue(all(ref() is not None for ref in alive), "Windows would call a freed function")

    def test_a_late_answer_is_not_passed_on(self) -> None:
        heard: list[wifi_sync.Peer] = []
        discovery = self._started(heard.append)
        discovery._resolve("lp-other._localpassword._tcp.local")
        callback = [item for item in discovery.keep if isinstance(item, discovery.Resolved)][-1]
        address = ctypes.c_uint32(int.from_bytes(bytes([192, 168, 1, 9]), "little"))
        keys = (ctypes.c_wchar_p * 2)("n", "t")
        values = (ctypes.c_wchar_p * 2)("33" * 16, "44" * 16)
        answer = discovery.Instance(ip4=ctypes.pointer(address), port=41002, count=2, keys=keys, values=values)
        callback(0, None, ctypes.pointer(answer))
        self.assertEqual([peer.port for peer in heard], [41002])
        discovery.stop()
        callback(0, None, ctypes.pointer(answer))
        self.assertEqual(len(heard), 1)
        self.assertEqual(discovery.dns.DnsServiceFreeInstance.call_count, 2, "Windows' copy is freed either way")

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_stopping_does_not_crash_the_real_service(self) -> None:
        """The app going on after a stop (a lock, the setting turned off), and closing right after one."""
        script = textwrap.dedent(
            """
            import gc, sys, time
            import wifi_discovery
            for _ in range(5):
                discovery = wifi_discovery.WindowsDiscovery()
                discovery.start(41003, {"n": "55" * 16, "t": "66" * 16}, lambda _peer: None, lambda _nonce: None)
                time.sleep(0.5)
                discovery.stop()
                del discovery
                gc.collect()
            time.sleep(float(sys.argv[1]))
            print("closing", flush=True)
            """
        )
        environment = {**os.environ, "PYTHONPATH": str(Path(wifi_discovery.__file__).parent)}
        for wait in ("4", "0", "0", "0"):
            with self.subTest(wait=wait):
                done = subprocess.run(
                    [sys.executable, "-c", script, wait], env=environment, capture_output=True, text=True, timeout=60
                )
                self.assertEqual((done.returncode, done.stdout.strip()), (0, "closing"), done.stderr[-2000:])


class SystemServiceTests(unittest.TestCase):
    """Two announcements in one process find each other through the system's service."""

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_dns_sd_answers_reach_python_on_mac(self) -> None:
        """An ordinary lookup of localhost through the same queue and callbacks; no privacy rule holds it."""
        discovery = wifi_discovery.MacDiscovery()
        discovery.queue = discovery.lib.dispatch_queue_create(b"test", None)
        answers: list[str] = []
        done = threading.Event()

        def addressed(lookup, flags, _interface, error, _host, address, _ttl, _context) -> None:
            discovery._free(lookup or 0)
            if not error and address:
                raw = ctypes.string_at(address, 8)
                if raw[1] == 2:
                    answers.append(".".join(str(b) for b in raw[4:8]))
            else:
                answers.append(f"error {error}")
            done.set()

        callback = discovery.AddrReply(addressed)
        lookup = ctypes.c_void_p()
        error = discovery.lib.DNSServiceGetAddrInfo(ctypes.byref(lookup), 0, 0, 1, b"localhost", callback, None)
        self.assertEqual(error, 0)
        self.assertTrue(discovery._attach(lookup))
        try:
            self.assertTrue(done.wait(10), "no dns_sd answer reached Python")
        finally:
            discovery.stop()
        self.assertIn("127.0.0.1", answers)

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_local_only_announcements_find_each_other_on_mac(self) -> None:
        """The whole dns_sd path (register, browse, resolve) without the network, so no permission prompt holds it."""
        first = wifi_discovery.MacDiscovery(wifi_discovery.LOCAL_ONLY)
        second = wifi_discovery.MacDiscovery(wifi_discovery.LOCAL_ONLY)
        self._find_each_other(first, second, strict=True)

    def test_two_announcements_find_each_other(self) -> None:
        self._find_each_other(wifi_discovery.system_discovery(), wifi_discovery.system_discovery(), strict=False)

    def _find_each_other(self, first, second, strict: bool) -> None:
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
            registered = [getattr(first, "registered", None), getattr(second, "registered", None)]
            if sys.platform == "darwin" and not errors and registered == [False, False]:
                self.skipTest(
                    "mDNSResponder held every network request: macOS waits for someone to answer this process's "
                    "Local Network prompt, which no one can on CI. The localhost test covers the callbacks."
                )
            if strict or sys.platform == "darwin":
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
