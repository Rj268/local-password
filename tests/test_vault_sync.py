"""The encrypted vault can move to another device without the passphrase."""

from __future__ import annotations

import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import password_app
import vault_sync


class VaultSyncTests(unittest.TestCase):
    def test_pairing_code_pulls_the_vault(self) -> None:
        payload = b"LPV2" + b"\x00" * 60
        offer = vault_sync.VaultOffer(payload, "123456", host="127.0.0.1")
        offer.start()
        try:
            self.assertEqual(offer.error, "")
            received = vault_sync.receive_vault("12 34 56", f"127.0.0.1:{offer.port}", timeout=5)
            self.assertEqual(received, payload)
            _wait_for(lambda: offer.sent)
            self.assertTrue(offer.sent)
        finally:
            offer.stop()

    def test_a_three_megabyte_vault_transfers(self) -> None:
        payload = b"LPV2" + bytes(range(256)) * (3 * 1024 * 4)
        self.assertGreater(len(payload), 3 * 1024 * 1024)
        offer = vault_sync.VaultOffer(payload, "123456", host="127.0.0.1")
        offer.start()
        try:
            received = vault_sync.receive_vault("123456", f"127.0.0.1:{offer.port}", timeout=10)
            self.assertEqual(received, payload)
        finally:
            offer.stop()

    def test_an_oversized_vault_is_refused_as_too_large_not_damaged(self) -> None:
        payload = b"LPV2" + b"\x00" * vault_sync.MAX_VAULT_BYTES
        with self.assertRaises(ValueError) as caught:
            vault_sync.VaultOffer(payload, "123456", host="127.0.0.1")
        self.assertIn("too large to send", str(caught.exception))
        self.assertIn("16 MB", str(caught.exception))
        self.assertNotIn("damaged", str(caught.exception))

    def test_receiving_an_oversized_vault_says_it_is_too_large(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]

        def answer() -> None:
            connection, _address = server.accept()
            with connection:
                connection.recv(10)
                connection.sendall(b"OK" + (vault_sync.MAX_VAULT_BYTES + 1).to_bytes(4, "big"))

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        try:
            with self.assertRaises(ValueError) as caught:
                vault_sync.receive_vault("123456", f"127.0.0.1:{port}", timeout=5)
            self.assertIn("too large to receive", str(caught.exception))
        finally:
            thread.join(timeout=5)
            server.close()

    def test_wrong_code_is_refused(self) -> None:
        payload = b"LPV2" + b"\x00" * 60
        offer = vault_sync.VaultOffer(payload, "123456", host="127.0.0.1")
        offer.start()
        try:
            with self.assertRaisesRegex(ValueError, "refused"):
                vault_sync.receive_vault("000000", f"127.0.0.1:{offer.port}", timeout=5)
            self.assertFalse(offer.sent)
        finally:
            offer.stop()

    def test_same_vault_decrypts_and_a_different_one_does_not(self) -> None:
        recovery = "one two three four five six seven eight"
        material = password_app.new_vault_key("a-long-secret", recovery, n=2**14)
        items = [password_app.SavedPassword("Email", "alpha")]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            password_app.write_vault(material, items, path)
            opened, _loaded = password_app.open_vault("a-long-secret", path)
            extra = items + [password_app.SavedPassword("Router", "beta")]
            password_app.write_vault(opened, extra, path)
            again = password_app.items_from_same_vault(path.read_bytes(), opened)
            self.assertEqual(
                [(item.name, item.password) for item in again],
                [("Email", "alpha"), ("Router", "beta")],
            )
            other = password_app.new_vault_key(
                "different-secret",
                "eight seven six five four three two one",
                n=2**14,
            )
            other_path = Path(directory) / "other.vault"
            password_app.write_vault(other, items, other_path)
            self.assertIsNone(password_app.items_from_same_vault(other_path.read_bytes(), opened))

    def test_a_different_password_for_the_same_name_is_kept(self) -> None:
        local = [
            password_app.SavedPassword("Email", "alpha"),
            password_app.SavedPassword("Bank", "one"),
        ]
        incoming = [
            password_app.SavedPassword("Email", "alpha"),
            password_app.SavedPassword("Bank", "two"),
            password_app.SavedPassword("Mail", "three"),
        ]
        merged, splits = password_app.merge_saved(local, incoming)
        self.assertEqual(splits, 1)
        self.assertEqual(
            [item.name for item in merged],
            ["Email", "Bank", "Bank (other device)", "Mail"],
        )
        self.assertEqual(merged[2].password, "two")

    def test_matching_passwords_fill_empty_optional_fields(self) -> None:
        local = [password_app.SavedPassword("Email", "alpha", username="me")]
        incoming = [
            password_app.SavedPassword(
                "Email",
                "alpha",
                url="https://mail.example",
                favorite=True,
                extras={"custom": "keep"},
            )
        ]
        merged, splits = password_app.merge_saved(local, incoming)
        self.assertEqual(splits, 0)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].username, "me")
        self.assertEqual(merged[0].url, "https://mail.example")
        self.assertTrue(merged[0].favorite)
        self.assertEqual(merged[0].extras["custom"], "keep")


def _wait_for(condition, seconds: float = 2.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)


class PairingAttemptLimitTests(unittest.TestCase):
    payload = b"LPV2" + b"\x00" * 60

    def _offer(self) -> vault_sync.VaultOffer:
        offer = vault_sync.VaultOffer(self.payload, "123456", host="127.0.0.1")
        offer.start()
        self.addCleanup(offer.stop)
        self.assertEqual(offer.error, "")
        return offer

    def test_the_third_wrong_code_stops_the_offer(self) -> None:
        offer = self._offer()
        for guess in ("000000", "111111", "222222"):
            with self.assertRaisesRegex(ValueError, "refused"):
                vault_sync.receive_vault(guess, f"127.0.0.1:{offer.port}", timeout=5)
        self.assertEqual(offer.wrong_codes, vault_sync.MAX_WRONG_CODES)
        self.assertEqual(offer.error, vault_sync.TOO_MANY_WRONG_CODES)
        offer._thread.join(timeout=2)
        self.assertFalse(offer._thread.is_alive())
        with self.assertRaises(ValueError):
            vault_sync.receive_vault("123456", f"127.0.0.1:{offer.port}", timeout=2)
        self.assertFalse(offer.sent)

    def test_a_typo_still_leaves_room_for_the_right_code(self) -> None:
        offer = self._offer()
        for guess in ("123465", "123546"):
            with self.assertRaisesRegex(ValueError, "refused"):
                vault_sync.receive_vault(guess, f"127.0.0.1:{offer.port}", timeout=5)
        received = vault_sync.receive_vault("123456", f"127.0.0.1:{offer.port}", timeout=5)
        self.assertEqual(received, self.payload)
        self.assertEqual(offer.error, "")

    def test_connections_that_are_not_pairing_attempts_do_not_count(self) -> None:
        offer = self._offer()
        for _ in range(5):
            with socket.create_connection(("127.0.0.1", offer.port), timeout=5) as probe:
                probe.sendall(b"GET / HTTP")
                self.assertEqual(probe.recv(2), b"NO")
        self.assertEqual(offer.wrong_codes, 0)
        received = vault_sync.receive_vault("123456", f"127.0.0.1:{offer.port}", timeout=5)
        self.assertEqual(received, self.payload)


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class FindOffersTests(unittest.TestCase):
    """The receiver lists every offer it hears; it does not connect to the first."""

    def _send(self, port: int, packets: list[bytes]) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            for packet in packets:
                sender.sendto(packet, ("127.0.0.1", port))

    def test_distinct_offers_are_listed_in_the_order_heard(self) -> None:
        port = _free_udp_port()
        result: list[vault_sync.FoundOffer] = []
        listener = threading.Thread(
            target=lambda: result.extend(vault_sync.find_offers(timeout=5, gather=0.5, port=port))
        )
        listener.start()
        time.sleep(0.2)
        self._send(
            port,
            [
                b"LPS1" + (4100).to_bytes(2, "big"),
                b"nope" + (4200).to_bytes(2, "big"),
                b"LPS1",
                b"LPS1" + (0).to_bytes(2, "big"),
                b"LPS1" + (4100).to_bytes(2, "big"),
                b"LPS1" + (4300).to_bytes(2, "big"),
            ],
        )
        listener.join(timeout=5)
        self.assertFalse(listener.is_alive())
        self.assertEqual(
            [offer.address for offer in result],
            ["127.0.0.1:4100", "127.0.0.1:4300"],
        )

    def test_listening_stops_soon_after_the_first_offer(self) -> None:
        port = _free_udp_port()
        started = time.monotonic()
        result: list[vault_sync.FoundOffer] = []
        listener = threading.Thread(
            target=lambda: result.extend(vault_sync.find_offers(timeout=30, gather=0.3, port=port))
        )
        listener.start()
        time.sleep(0.2)
        self._send(port, [b"LPS1" + (5000).to_bytes(2, "big")])
        listener.join(timeout=5)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(result, [vault_sync.FoundOffer("127.0.0.1", 5000)])

    def test_no_offer_gives_an_empty_list(self) -> None:
        self.assertEqual(vault_sync.find_offers(timeout=0.3, port=_free_udp_port()), [])

    def test_the_list_is_capped(self) -> None:
        port = _free_udp_port()
        result: list[vault_sync.FoundOffer] = []
        listener = threading.Thread(
            target=lambda: result.extend(vault_sync.find_offers(timeout=5, gather=2, port=port))
        )
        listener.start()
        time.sleep(0.2)
        self._send(port, [b"LPS1" + (6000 + n).to_bytes(2, "big") for n in range(40)])
        listener.join(timeout=5)
        self.assertEqual(len(result), vault_sync.MAX_FOUND_OFFERS)

    def test_receiving_needs_an_address(self) -> None:
        with self.assertRaisesRegex(ValueError, "needs a port"):
            vault_sync.receive_vault("123456", "", timeout=1)


class OfferAddressTests(unittest.TestCase):
    """The sender listens on this network's address, not on every interface."""

    payload = b"LPV2" + b"\x00" * 60

    def test_the_offer_listens_on_its_lan_address(self) -> None:
        with patch.object(vault_sync, "lan_addresses", return_value=["127.0.0.1"]):
            offer = vault_sync.VaultOffer(self.payload, "123456")
        offer.start()
        self.addCleanup(offer.stop)
        self.assertEqual(offer.host, "127.0.0.1")
        self.assertEqual(offer._tcp.getsockname()[0], "127.0.0.1")
        self.assertEqual(offer._udp.getsockname()[0], "127.0.0.1")
        received = vault_sync.receive_vault("123456", f"127.0.0.1:{offer.port}", timeout=5)
        self.assertEqual(received, self.payload)

    def test_without_a_route_the_offer_still_works(self) -> None:
        with patch.object(vault_sync, "lan_addresses", return_value=[]):
            offer = vault_sync.VaultOffer(self.payload, "123456")
        self.assertEqual(offer.host, "0.0.0.0")


class AndroidParityTests(unittest.TestCase):
    """Both apps find offers the same way and never pull without an address."""

    source = (
        Path(__file__).resolve().parent.parent
        / "android/vault/src/main/kotlin/app/localpassword/VaultSync.kt"
    ).read_text(encoding="utf-8")

    def test_the_listening_limits_match(self) -> None:
        import re

        gather = re.search(r"GATHER_MS = ([\d_]+)L", self.source)
        cap = re.search(r"MAX_FOUND_OFFERS = (\d+)", self.source)
        assert gather and cap
        self.assertEqual(int(gather.group(1).replace("_", "")), int(vault_sync.GATHER_SECONDS * 1000))
        self.assertEqual(int(cap.group(1)), vault_sync.MAX_FOUND_OFFERS)

    def test_receiving_takes_a_required_address_on_both(self) -> None:
        self.assertIn("fun receiveVault(code: String, address: String,", self.source)
        self.assertIn('server.bind(InetSocketAddress(host, 0))', self.source)
        self.assertNotIn('"0.0.0.0", 0', self.source)
