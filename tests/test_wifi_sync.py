"""Sync over Wi-Fi: two devices on one computer swap copies over localhost and merge."""

from __future__ import annotations

import shutil
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import folder_sync
import password_app
import vault_store
import wifi_sync
import wifi_sync_protocol as protocol
from vault_model import SavedPassword


def _material(passphrase: str = "shared-passphrase"):
    return password_app.new_vault_key(passphrase, password_app.new_recovery_key(), n=2**14)


def _login(name: str, password: str) -> SavedPassword:
    return SavedPassword(name=name, password=password, created="2026-12-01T00:00:00Z", modified="2026-12-01T00:00:00Z")


class Bus:
    """An in-memory stand-in for Bonjour: every device hears every other device."""

    def __init__(self) -> None:
        self.members: list[Member] = []

    def member(self) -> Member:
        member = Member(self)
        self.members.append(member)
        return member


class Member(wifi_sync.Discovery):
    def __init__(self, bus: Bus) -> None:
        self.bus = bus
        self.announced: wifi_sync.Peer | None = None
        self.found = None

    def start(self, port, txt, found, lost) -> None:
        self.announced = wifi_sync.Peer("127.0.0.1", port, bytes.fromhex(txt["n"]), bytes.fromhex(txt["t"]))
        self.found = found
        for other in self.bus.members:
            if other is not self and other.announced is not None:
                found(other.announced)
                if other.found is not None:
                    other.found(self.announced)

    def stop(self) -> None:
        self.announced = None


class Device:
    def __init__(self, root: Path, name: str, material, items: list[SavedPassword], device: str) -> None:
        self.folder = root / name
        self.folder.mkdir()
        self.material = material
        self.items = items
        self.settings = folder_sync.SyncSettings(folder=str(self.folder), device=device)
        self.received = threading.Event()

    def merge(self, second: int) -> folder_sync.SyncOutcome:
        plan = folder_sync.plan_sync(
            self.folder, self.settings, self.material, self.items, now=f"2026-12-01T01:00:{second:02d}Z"
        )
        outcome = folder_sync.publish_sync(plan)
        if outcome.items is not None:
            self.items = outcome.items
        self.settings = outcome.settings
        return outcome

    def service(self, discovery) -> wifi_sync.WifiSync:
        return wifi_sync.WifiSync(
            self.folder,
            self.material,
            self.settings.device,
            discovery,
            received=lambda _count: self.received.set(),
            host="127.0.0.1",
        )


def _wait(condition, seconds: float = 10) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


class WifiSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.material = _material()
        self.services: list[wifi_sync.WifiSync] = []

    def tearDown(self) -> None:
        for service in self.services:
            service.stop()
        self.temp.cleanup()

    def start(self, device: Device, discovery) -> wifi_sync.WifiSync:
        service = device.service(discovery)
        service.start()
        self.assertEqual(service.problem, "")
        self.services.append(service)
        return service

    def test_two_devices_exchange_and_merge(self) -> None:
        a = Device(self.root, "a", self.material, [_login("Email", "one")], "a" * 16)
        b = Device(self.root, "b", self.material, [_login("Bank", "two")], "b" * 16)
        a.merge(1)
        b.merge(2)
        bus = Bus()
        first = self.start(a, bus.member())
        self.start(b, bus.member())
        self.assertTrue(_wait(lambda: a.received.is_set() and b.received.is_set()))
        a.merge(3)
        b.merge(4)
        self.assertEqual(sorted(item.name for item in a.items), ["Bank", "Email"])
        self.assertEqual(sorted(item.name for item in b.items), ["Bank", "Email"])
        self.assertEqual(first.status().devices, 1)

    def test_copies_pass_through_a_device_in_between(self) -> None:
        a = Device(self.root, "a", self.material, [_login("From A", "1")], "a" * 16)
        hub = Device(self.root, "hub", self.material, [], "c" * 16)
        b = Device(self.root, "b", self.material, [_login("From B", "2")], "b" * 16)
        for index, device in enumerate((a, hub, b)):
            device.merge(index)
        first = Bus()
        service_a = self.start(a, first.member())
        service_hub = self.start(hub, first.member())
        self.assertTrue(_wait(lambda: hub.received.is_set()))
        service_a.stop()
        service_hub.stop()
        # A has left; B meets the hub later and still gets A's change.
        hub.received.clear()
        second = Bus()
        self.start(hub, second.member())
        self.start(b, second.member())
        self.assertTrue(_wait(lambda: b.received.is_set() and hub.received.is_set()))
        b.merge(10)
        self.assertEqual(sorted(item.name for item in b.items), ["From A", "From B"])

    def test_a_removed_device_is_not_fetched_again_from_another_device(self) -> None:
        a = Device(self.root, "a", self.material, [_login("From A", "1")], "a" * 16)
        hub = Device(self.root, "hub", self.material, [], "c" * 16)
        old = Device(self.root, "old", self.material, [_login("From old", "3")], "e" * 16)
        for index, device in enumerate((a, hub, old)):
            device.merge(index)
        # The hub and A both hold the old phone's copy.
        for device in (a, hub):
            (device.folder / folder_sync.file_name("e" * 16)).write_bytes(
                (old.folder / folder_sync.file_name("e" * 16)).read_bytes()
            )
        a.merge(5)
        plan = folder_sync.plan_sync(a.folder, a.settings, a.material, a.items, now="2026-12-01T01:00:06Z",
                                     forget={"e" * 16: "2026-12-01T01:00:06Z"})
        outcome = folder_sync.publish_sync(plan)
        a.settings, a.items = outcome.settings, outcome.items or a.items
        self.assertFalse((a.folder / folder_sync.file_name("e" * 16)).exists())
        store = wifi_sync.CopyStore(a.folder, a.material, "a" * 16)
        self.assertNotIn("e" * 16, [held.device for held in store.held()])
        self.assertFalse(store.take("e" * 16, (hub.folder / folder_sync.file_name("e" * 16)).read_bytes()))

        bus = Bus()
        self.start(a, bus.member())
        self.start(hub, bus.member())
        self.assertTrue(_wait(lambda: hub.received.is_set()))
        time.sleep(0.5)
        self.assertFalse((a.folder / folder_sync.file_name("e" * 16)).exists())
        # The hub merges A's copy, learns of the removal, and deletes the old phone's file too.
        self.assertEqual(hub.merge(20).devices, 1)
        self.assertFalse((hub.folder / folder_sync.file_name("e" * 16)).exists())
        self.assertIn("From old", [item.name for item in a.items])

    def test_a_device_with_another_vault_is_ignored(self) -> None:
        a = Device(self.root, "a", self.material, [_login("Mine", "1")], "a" * 16)
        other = Device(self.root, "x", _material("another-passphrase"), [_login("Theirs", "2")], "d" * 16)
        a.merge(1)
        other.merge(2)
        bus = Bus()
        self.start(a, bus.member())
        self.start(other, bus.member())
        time.sleep(1)
        self.assertFalse(a.received.is_set() or other.received.is_set())
        self.assertEqual(sorted(p.name for p in a.folder.iterdir()), [folder_sync.file_name("a" * 16)])

    def test_a_stranger_connecting_gets_nothing(self) -> None:
        a = Device(self.root, "a", self.material, [_login("Mine", "1")], "a" * 16)
        a.merge(1)
        service = self.start(a, Bus().member())
        stranger = protocol.Handshake(True, b"\x00" * 32)
        with socket.create_connection(("127.0.0.1", service.port), timeout=5) as sock:
            message = stranger.write_message()
            sock.sendall(len(message).to_bytes(2, "big") + message)
            sock.settimeout(5)
            self.assertEqual(sock.recv(100), b"")

    def test_only_local_network_addresses(self) -> None:
        for address in ("192.168.1.5", "10.0.0.2", "172.16.4.4", "169.254.1.1", "fe80::1%en0", "fd00::5"):
            self.assertTrue(wifi_sync.is_local_address(address), address)
        for address in ("8.8.8.8", "172.32.0.1", "100.64.0.1", "2001:4860::1", "127.0.0.1", "::ffff:8.8.8.8", "nope"):
            self.assertFalse(wifi_sync.is_local_address(address), address)
        self.assertTrue(wifi_sync.is_local_address("127.0.0.1", allow_loopback=True))
        self.assertTrue(wifi_sync.is_local_address("::ffff:192.168.0.9"))

    def test_an_internet_host_is_not_used(self) -> None:
        a = Device(self.root, "a", self.material, [], "a" * 16)
        service = wifi_sync.WifiSync(a.folder, self.material, "a" * 16, Bus().member(), host="8.8.8.8")
        service.start()
        self.assertEqual(service.problem, "no-network")
        self.assertEqual(service.port, 0)

    def test_an_exchange_still_running_when_sync_stops_saves_nothing(self) -> None:
        phone = Device(self.root, "phone", self.material, [], "a" * 16)
        laptop = Device(self.root, "laptop", self.material, [SavedPassword("Mail", "mail-secret")], "b" * 16)
        laptop.merge(1)
        blob = (laptop.folder / folder_sync.file_name("b" * 16)).read_bytes()
        service = self.start(phone, Bus().member())
        service.stop()
        self.assertFalse(service.store.take("b" * 16, blob))
        self.assertEqual(list(phone.folder.iterdir()), [])
        self.assertTrue(wifi_sync.CopyStore(phone.folder, self.material, "a" * 16).take("b" * 16, blob))

    def test_only_copies_this_vault_opens_are_kept(self) -> None:
        phone = Device(self.root, "phone", self.material, [SavedPassword("Bank", "bank-secret")], "a" * 16)
        phone.merge(1)
        own = phone.folder / folder_sync.file_name("a" * 16)
        old = Device(self.root, "old", _material(), [SavedPassword("Mail", "mail-secret")], "b" * 16)
        old.merge(1)
        with patch.object(wifi_sync, "wifi_folder", return_value=phone.folder):
            for name in (folder_sync.file_name("b" * 16), ".half-written.tmp"):
                shutil.copy(old.folder / folder_sync.file_name("b" * 16), phone.folder / name)
            with patch.object(Path, "unlink", side_effect=PermissionError):
                self.assertFalse(wifi_sync.drop_other_key_copies(self.material))
            self.assertTrue(wifi_sync.drop_other_key_copies(self.material))
            self.assertEqual([path.name for path in phone.folder.iterdir()], [own.name])
            # A file that cannot be read now is not taken for an old one.
            with patch.object(vault_store, "open", side_effect=PermissionError, create=True):
                self.assertFalse(wifi_sync.drop_other_key_copies(_material()))
            self.assertTrue(own.exists())
        with patch.object(wifi_sync, "wifi_folder", return_value=self.root / "never-made"):
            self.assertTrue(wifi_sync.drop_other_key_copies(self.material))
        self.assertFalse((self.root / "never-made").exists())

    def test_stop_wipes_the_key(self) -> None:
        a = Device(self.root, "a", self.material, [], "a" * 16)
        service = self.start(a, Bus().member())
        service.stop()
        self.assertEqual(service.key, b"")
        self.assertFalse(service.status().running)


if __name__ == "__main__":
    unittest.main()
