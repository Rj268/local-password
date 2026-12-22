"""Join over Wi-Fi: Add a device announces an offer, and the new device finds it with only the code."""

from __future__ import annotations

import secrets
import time
import unittest

import vault_sync
import wifi_join
import wifi_sync


class Bus:
    """An in-memory stand-in for Bonjour. start() with port 0 only listens, as on the real systems."""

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
        self.txt: dict[str, str] = {}

    def start(self, port, txt, found, lost) -> None:
        self.found = found
        if port:
            self.txt = dict(txt)
            self.announced = wifi_sync.Peer("127.0.0.1", port, bytes.fromhex(txt["n"]), bytes.fromhex(txt["t"]))
        for other in self.bus.members:
            if other is self:
                continue
            if other.announced is not None:
                found(other.announced)
            if self.announced is not None and other.found is not None:
                other.found(self.announced)

    def stop(self) -> None:
        self.announced = None
        self.found = None


def vault_bytes() -> bytes:
    return b"LPV2" + secrets.token_bytes(200)


class JoinOverWifiTests(unittest.TestCase):
    def offer(self, bus: Bus, payload: bytes) -> wifi_join.DeviceOffer:
        offer = wifi_join.DeviceOffer(payload, bus.member(), host="127.0.0.1")
        offer.start()
        self.addCleanup(offer.stop)
        self.assertTrue(offer.announced)
        return offer

    def join(self, bus: Bus, code: str) -> bytes:
        return wifi_join.join_vault(code, bus.member, seconds=2, allow_loopback=True)

    def assertSent(self, offer: wifi_join.DeviceOffer) -> None:
        # The receiver can hold the vault a moment before the sending thread notes that it went.
        deadline = time.monotonic() + 5
        while not offer.sent and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(offer.sent)

    def test_the_code_alone_brings_the_vault(self) -> None:
        bus = Bus()
        payload = vault_bytes()
        offer = self.offer(bus, payload)
        self.assertEqual(self.join(bus, offer.code), payload)
        self.assertSent(offer)

    def test_a_wrong_code_gets_nothing_and_counts(self) -> None:
        bus = Bus()
        offer = self.offer(bus, vault_bytes())
        wrong = "000000" if offer.code != "000000" else "111111"
        with self.assertRaises(ValueError):
            self.join(bus, wrong)
        self.assertFalse(offer.sent)
        self.assertEqual(offer.offer.wrong_codes, 1)

    def test_with_two_waiting_devices_the_code_picks_its_own(self) -> None:
        bus = Bus()
        other = self.offer(bus, vault_bytes())
        payload = vault_bytes()
        mine = self.offer(bus, payload)
        self.assertNotEqual(other.code, mine.code)
        self.assertEqual(self.join(bus, mine.code), payload)
        self.assertSent(mine)
        self.assertFalse(other.sent)

    def test_no_waiting_device_says_what_to_do(self) -> None:
        with self.assertRaises(ValueError) as caught:
            self.join(Bus(), "123456")
        self.assertEqual(str(caught.exception), wifi_join.no_device_found())

    def test_a_bad_code_is_refused_before_looking(self) -> None:
        with self.assertRaises(ValueError):
            wifi_join.join_vault("12", lambda: self.fail("looked without a valid code"))

    def test_the_announcement_says_nothing_about_the_vault(self) -> None:
        bus = Bus()
        first = self.offer(bus, vault_bytes())
        txt = first.discovery.txt
        self.assertEqual(set(txt), {"n", "t"})
        self.assertEqual(txt["t"], "00" * 16)
        self.assertNotEqual(txt["n"], wifi_join.announcement()["n"])

    def test_the_new_device_only_listens(self) -> None:
        bus = Bus()
        listener = bus.member()
        self.assertEqual(wifi_join.find_devices(listener, seconds=0.2, allow_loopback=True), [])
        self.assertIsNone(listener.announced)

    def test_offers_outside_the_local_network_are_ignored(self) -> None:
        class Far(wifi_sync.Discovery):
            def start(self, port, txt, found, lost) -> None:
                found(wifi_sync.Peer("8.8.8.8", 4000, bytes(16), bytes(16)))
                found(wifi_sync.Peer("192.168.1.20", 4000, bytes(16), bytes(16)))

            def stop(self) -> None:
                pass

        peers = wifi_join.find_devices(Far(), seconds=0.3)
        self.assertEqual([peer.host for peer in peers], ["192.168.1.20"])

    def test_a_typed_address_needs_no_discovery(self) -> None:
        bus = Bus()
        payload = vault_bytes()
        offer = self.offer(bus, payload)
        received = wifi_join.join_vault(
            offer.code,
            lambda: self.fail("looked although an address was typed"),
            address=f"127.0.0.1:{offer.offer.port}",
        )
        self.assertEqual(received, payload)

    def test_join_uses_its_own_service_type(self) -> None:
        self.assertEqual(wifi_join.JOIN_SERVICE_TYPE, "_lpjoin._tcp")
        self.assertNotEqual(wifi_join.JOIN_SERVICE_TYPE, wifi_sync.protocol.SERVICE_TYPE)
        self.assertEqual(vault_sync.CODE_LENGTH, 6)


if __name__ == "__main__":
    unittest.main()
