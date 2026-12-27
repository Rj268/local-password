"""The encrypted vault can move to another device without the passphrase."""

from __future__ import annotations

import json
import os
import secrets
import socket
import struct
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

    def test_an_offer_times_out_closes_its_port_and_its_code_stops_working(self) -> None:
        payload = b"LPV2" + b"\x00" * 60
        offer = vault_sync.VaultOffer(payload, "123456", host="127.0.0.1")
        offer.seconds = 0.6
        offer.start()
        try:
            port = offer.port
            _wait_for(lambda: offer.expired, seconds=5)
            self.assertTrue(offer.expired)
            self.assertFalse(offer.sent)
            self.assertEqual(offer.error, vault_sync.offer_timed_out())
            with self.assertRaises(ValueError):
                vault_sync.receive_vault("123456", f"127.0.0.1:{port}", timeout=2)
        finally:
            offer.stop()

    def test_a_cancelled_offer_is_not_reported_as_timed_out(self) -> None:
        offer = vault_sync.VaultOffer(b"LPV2" + b"\x00" * 60, "123456", host="127.0.0.1")
        offer.seconds = 0.6
        offer.start()
        offer.stop()
        time.sleep(0.8)
        self.assertFalse(offer.expired)
        self.assertEqual(offer.error, "")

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
        # A sender that knows the code, then announces more than the limit.
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(2)
        port = server.getsockname()[1]

        def answer() -> None:
            connection, _address = server.accept()
            with connection:
                hello = vault_sync._read_exact(connection, 4 + vault_sync.SID_BYTES + vault_sync.POINT_BYTES) or b""
                sid, receiver_point = hello[4:4 + vault_sync.SID_BYTES], hello[4 + vault_sync.SID_BYTES:]
                scalar = secrets.token_bytes(32)
                sender_point = vault_sync.x25519(scalar, vault_sync.calculate_generator("123456", sid))
                key = vault_sync.session_key(sid, vault_sync.x25519(scalar, receiver_point), receiver_point, sender_point)
                connection.sendall(b"OK" + sender_point + vault_sync._tag(key, vault_sync._SENDER_CONFIRMS))
                vault_sync._read_exact(connection, vault_sync.TAG_BYTES)
                too_long = vault_sync.MAX_VAULT_BYTES + vault_sync.SEAL_OVERHEAD + 1
                connection.sendall(b"OK" + too_long.to_bytes(4, "big"))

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
                # A normal end, not a reset: on Windows a reset loses the NO before it is read.
                self.assertEqual(probe.recv(10), b"")
        self.assertEqual(offer.wrong_codes, 0)
        received = vault_sync.receive_vault("123456", f"127.0.0.1:{offer.port}", timeout=5)
        self.assertEqual(received, self.payload)

    def test_a_dropped_connection_does_not_end_the_offer(self) -> None:
        offer = self._offer()
        hello = b"LPS2" + b"\x01" * 16 + vault_sync.x25519(b"\x02" * 32, vault_sync.calculate_generator("000000", b"\x01" * 16))
        for said, wrong_codes in ((b"", 0), (b"L", 0), (hello[:30], 0), (hello, 1)):
            with self.subTest(said=len(said)):
                connection = socket.create_connection(("127.0.0.1", offer.port), timeout=5)
                connection.sendall(said)
                if said == hello:
                    # The sender's proof tells whether the guess was right, so dropping it now counts as one.
                    self.assertEqual(vault_sync._read_exact(connection, 66)[:2], b"OK")
                # Close without the normal end, as when a device leaves the Wi-Fi.
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii" if os.name == "posix" else "hh", 1, 0))
                connection.close()
                _wait_for(lambda: offer.wrong_codes >= wrong_codes)
        self.assertEqual(vault_sync.receive_vault("123456", f"127.0.0.1:{offer.port}", timeout=5), self.payload)
        self.assertEqual(offer.wrong_codes, 1)
        self.assertEqual(offer.error, "")


VECTORS = json.loads(
    (Path(__file__).resolve().parents[1] / "android/vault/src/test/resources/transfer_vectors.json").read_text(
        encoding="utf-8"
    )
)


class PakeVectorTests(unittest.TestCase):
    """Version 2 derives the same keys as the Android app, from the shared vectors."""

    def test_exchanges_match_the_shared_vectors(self) -> None:
        self.assertEqual(VECTORS["ci"].encode(), vault_sync.TRANSFER_CI)
        for case in VECTORS["exchanges"]:
            with self.subTest(code=case["code"]):
                sid = bytes.fromhex(case["sid"])
                self.assertEqual(
                    vault_sync.generator_string(case["code"].encode(), vault_sync.TRANSFER_CI, sid).hex(),
                    case["generator_string"],
                )
                generator = vault_sync.calculate_generator(case["code"], sid)
                self.assertEqual(generator.hex(), case["generator"])
                receiver = vault_sync.x25519(bytes.fromhex(case["receiver_scalar"]), generator)
                sender = vault_sync.x25519(bytes.fromhex(case["sender_scalar"]), generator)
                self.assertEqual((receiver.hex(), sender.hex()), (case["receiver_point"], case["sender_point"]))
                shared = vault_sync.x25519(bytes.fromhex(case["receiver_scalar"]), sender)
                self.assertEqual(shared.hex(), case["shared"])
                key = vault_sync.session_key(sid, shared, receiver, sender)
                self.assertEqual(key.hex(), case["session_key"])
                self.assertEqual(vault_sync._tag(key, vault_sync._SENDER_CONFIRMS).hex(), case["sender_tag"])
                self.assertEqual(vault_sync._tag(key, vault_sync._RECEIVER_CONFIRMS).hex(), case["receiver_tag"])
                sealed = vault_sync.seal(key, sid, bytes.fromhex(case["payload"]), bytes.fromhex(case["nonce"]))
                self.assertEqual(sealed.hex(), case["sealed"])
                self.assertEqual(vault_sync.unseal(key, sid, sealed).hex(), case["payload"])

    def test_the_drafts_own_vectors(self) -> None:
        draft = VECTORS["draft"]
        sid, ci = bytes.fromhex(draft["sid"]), bytes.fromhex(draft["ci"])
        self.assertEqual(
            vault_sync.generator_string(draft["prs"].encode(), ci, sid).hex(), draft["generator_string"]
        )
        generator = vault_sync.calculate_generator(draft["prs"], sid, ci)
        self.assertEqual(generator.hex(), draft["generator"])
        receiver = vault_sync.x25519(bytes.fromhex(draft["ya"]), generator)
        sender = vault_sync.x25519(bytes.fromhex(draft["yb"]), generator)
        self.assertEqual((receiver.hex(), sender.hex()), (draft["Ya"], draft["Yb"]))
        shared = vault_sync.x25519(bytes.fromhex(draft["ya"]), sender)
        self.assertEqual(shared.hex(), draft["K"])
        self.assertEqual(vault_sync.x25519(bytes.fromhex(draft["yb"]), receiver), shared)
        key = vault_sync.session_key(
            sid, shared, receiver, sender, bytes.fromhex(draft["ada"]), bytes.fromhex(draft["adb"])
        )
        self.assertEqual(key.hex(), draft["isk_ir"])
        scalar = bytes.fromhex(draft["low_order_scalar"])
        for case in draft["low_order"]:
            self.assertEqual(vault_sync.x25519(scalar, bytes.fromhex(case["u"])).hex(), case["q"], case["u"])

    def test_elligator2_matches_and_lands_on_the_curve(self) -> None:
        p, a = vault_sync._FIELD, vault_sync._CURVE_A
        for case in VECTORS["elligator2"]:
            u = vault_sync.elligator2(int.from_bytes(bytes.fromhex(case["field_element"]), "little"))
            self.assertEqual(u.to_bytes(32, "little").hex(), case["u"])
            self.assertIn(pow((u**3 + a * u * u + u) % p, (p - 1) // 2, p), (0, 1))

    def test_low_order_points_give_no_shared_key(self) -> None:
        for point in VECTORS["low_order_points"]:
            self.assertEqual(vault_sync.x25519(b"\x11" * 32, bytes.fromhex(point)), bytes(32))

    def test_a_tampered_vault_is_refused(self) -> None:
        sealed = bytearray(vault_sync.seal(b"k" * 64, b"s" * 16, b"LPV2 data"))
        sealed[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "damaged"):
            vault_sync.unseal(b"k" * 64, b"s" * 16, bytes(sealed))


class _Recorder:
    """Relays one connection and keeps every byte the receiver sends."""

    def __init__(self, target: int) -> None:
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        self.sent = bytearray()
        self.thread = threading.Thread(target=self._relay, args=(target,), daemon=True)
        self.thread.start()

    def _relay(self, target: int) -> None:
        client, _address = self.server.accept()
        upstream = socket.create_connection(("127.0.0.1", target))
        with client, upstream:
            def pump(source: socket.socket, sink: socket.socket, keep: bool) -> None:
                while chunk := source.recv(65536):
                    if keep:
                        self.sent.extend(chunk)
                    sink.sendall(chunk)
                try:
                    sink.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

            back = threading.Thread(target=pump, args=(upstream, client, False), daemon=True)
            back.start()
            pump(client, upstream, True)
            back.join(timeout=5)
        self.server.close()


class ProtocolVersionTests(unittest.TestCase):
    payload = b"LPV2" + bytes(range(60))

    def _offer(self) -> vault_sync.VaultOffer:
        offer = vault_sync.VaultOffer(self.payload, "123456", host="127.0.0.1")
        offer.start()
        self.addCleanup(offer.stop)
        return offer

    def test_the_code_never_crosses_the_network(self) -> None:
        offer = self._offer()
        relay = _Recorder(offer.port)
        received = vault_sync.receive_vault("123456", f"127.0.0.1:{relay.port}", timeout=5)
        relay.thread.join(timeout=5)
        self.assertEqual(received, self.payload)
        self.assertTrue(bytes(relay.sent).startswith(vault_sync.MAGIC_V2))
        self.assertNotIn(b"123456", bytes(relay.sent))

    def test_a_version_1_receiver_is_refused_without_counting_a_guess(self) -> None:
        # 1.32 and earlier send the code in the clear; 1.37.0 no longer answers that.
        offer = self._offer()
        with socket.create_connection(("127.0.0.1", offer.port), timeout=5) as connection:
            connection.sendall(b"LPS1123456")
            self.assertEqual(vault_sync._read_exact(connection, 2), b"NO")
            self.assertEqual(connection.recv(10), b"")
        self.assertEqual(offer.wrong_codes, 0)
        self.assertFalse(offer.sent)
        self.assertFalse(offer.error)

    def test_an_older_sender_is_named_and_never_sent_the_code(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(2)
        server.settimeout(1)
        port = server.getsockname()[1]
        heard: list[bytes] = []

        def old_sender() -> None:
            # What 1.32 does: read the 4-byte magic and refuse anything but LPS1.
            for _attempt in range(2):
                try:
                    connection, _address = server.accept()
                except OSError:
                    return
                with connection:
                    heard.append(vault_sync._read_exact(connection, 4) or b"")
                    connection.sendall(b"NO")

        thread = threading.Thread(target=old_sender, daemon=True)
        thread.start()
        try:
            with self.assertRaises(ValueError) as caught:
                vault_sync.receive_vault("123456", f"127.0.0.1:{port}", timeout=5)
        finally:
            thread.join(timeout=5)
            server.close()
        self.assertEqual(str(caught.exception), vault_sync.refused_by_older_device())
        self.assertEqual(heard, [vault_sync.MAGIC_V2])

    def test_leaving_after_the_senders_answer_counts_as_a_guess(self) -> None:
        offer = self._offer()
        for _attempt in range(vault_sync.MAX_WRONG_CODES):
            with socket.create_connection(("127.0.0.1", offer.port), timeout=5) as connection:
                generator = vault_sync.calculate_generator("000000", b"\x01" * 16)
                connection.sendall(b"LPS2" + b"\x01" * 16 + vault_sync.x25519(b"\x02" * 32, generator))
                self.assertEqual(vault_sync._read_exact(connection, 2), b"OK")
                vault_sync._read_exact(connection, 64)
            _wait_for(lambda: offer.wrong_codes > _attempt)
        self.assertEqual(offer.wrong_codes, vault_sync.MAX_WRONG_CODES)
        self.assertEqual(offer.error, vault_sync.TOO_MANY_WRONG_CODES)
        self.assertFalse(offer.sent)

    def test_a_low_order_point_counts_as_a_guess(self) -> None:
        offer = self._offer()
        with socket.create_connection(("127.0.0.1", offer.port), timeout=5) as connection:
            connection.sendall(b"LPS2" + b"\x01" * 16 + bytes(32))
            self.assertEqual(vault_sync._read_exact(connection, 2), b"NO")
        self.assertEqual(offer.wrong_codes, 1)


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
