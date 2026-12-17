"""Sync over Wi-Fi protocol: the shared vectors, and the checks that keep strangers out."""

from __future__ import annotations

import hashlib
import io
import json
import unittest
from pathlib import Path

import folder_sync
import password_app
import wifi_sync_protocol as w

VECTORS = json.loads(
    (Path(__file__).resolve().parents[1] / "android/vault/src/test/resources/wifi_sync_vectors.json").read_text(
        encoding="utf-8"
    )
)
h = bytes.fromhex


def _reader(data: bytes):
    stream = io.BytesIO(data)

    def read_exact(count: int) -> bytes:
        chunk = stream.read(count)
        if len(chunk) != count:
            raise EOFError
        return chunk

    return read_exact, stream


def _pair(psk: bytes, other_psk: bytes | None = None) -> tuple[w.Transport, w.Transport]:
    initiator = w.Handshake(True, psk)
    responder = w.Handshake(False, other_psk or psk)
    responder.read_message(initiator.write_message())
    initiator.read_message(responder.write_message())
    return initiator.transport(), responder.transport()


def _held(row: dict) -> w.Held:
    return w.Held(row["device"], row["written"], row["sha256"])


class VectorTests(unittest.TestCase):
    def test_constants(self) -> None:
        self.assertEqual(VECTORS["protocol_name"].encode(), w.PROTOCOL_NAME)
        self.assertEqual(h(VECTORS["prologue"]), w.PROLOGUE)
        self.assertEqual(h(VECTORS["sync_key_info"]), w.SYNC_KEY_INFO)
        self.assertEqual(VECTORS["max_chunk"], w.MAX_CHUNK)

    def test_noise_reference_vector(self) -> None:
        ref = VECTORS["noise_reference"]
        initiator = w.Handshake(True, h(ref["psk"]), prologue=h(ref["prologue"]), ephemeral=h(ref["init_ephemeral"]))
        responder = w.Handshake(False, h(ref["psk"]), prologue=h(ref["prologue"]), ephemeral=h(ref["resp_ephemeral"]))
        (p0, c0), (p1, c1) = ref["messages"][:2]
        self.assertEqual(initiator.write_message(h(p0)).hex(), c0)
        self.assertEqual(responder.read_message(h(c0)).hex(), p0)
        self.assertEqual(responder.write_message(h(p1)).hex(), c1)
        self.assertEqual(initiator.read_message(h(c1)).hex(), p1)
        self.assertEqual(initiator.handshake_hash.hex(), ref["handshake_hash"])
        self.assertEqual(responder.handshake_hash.hex(), ref["handshake_hash"])
        sides = [initiator.transport(), responder.transport()]
        for index, (payload, ciphertext) in enumerate(ref["messages"][2:]):
            sender, receiver = sides[index % 2], sides[1 - index % 2]
            self.assertEqual(sender.seal_message(h(payload)).hex(), ciphertext)
            self.assertEqual(receiver.open_message(h(ciphertext)).hex(), payload)

    def test_sync_keys_and_beacons(self) -> None:
        for row in VECTORS["sync_keys"]:
            self.assertEqual(w.sync_key(h(row["vault_key"]), h(row["sealed_prefix"])).hex(), row["sync_key"])
        for row in VECTORS["beacons"]:
            key, nonce = h(row["sync_key"]), h(row["nonce"])
            self.assertEqual(w.beacon_tag(key, nonce).hex(), row["tag"])
            self.assertTrue(w.beacon_matches(key, nonce, h(row["tag"])))
            self.assertFalse(w.beacon_matches(bytes(32), nonce, h(row["tag"])))

    def test_sessions(self) -> None:
        for case in VECTORS["sessions"]:
            initiator = w.Handshake(True, h(case["psk"]), ephemeral=h(case["init_ephemeral"]))
            responder = w.Handshake(False, h(case["psk"]), ephemeral=h(case["resp_ephemeral"]))
            message1 = initiator.write_message()
            self.assertEqual(message1.hex(), case["message1"])
            self.assertEqual(responder.read_message(message1), b"")
            message2 = responder.write_message()
            self.assertEqual(message2.hex(), case["message2"])
            self.assertEqual(initiator.read_message(message2), b"")
            self.assertEqual(initiator.handshake_hash.hex(), case["handshake_hash"])
            sides = {"initiator": initiator.transport(), "responder": responder.transport()}
            for row in case["records"]:
                sender = sides[row["from"]]
                receiver = sides["responder" if row["from"] == "initiator" else "initiator"]
                body = h(row["body"]) if "body" in row else bytes(i % 251 for i in range(row["pattern_length"]))
                frames = sender.seal_record(row["kind"], body)
                if "frames" in row:
                    self.assertEqual(frames.hex(), row["frames"])
                else:
                    self.assertEqual(len(frames), row["frames_length"])
                    self.assertEqual(hashlib.sha256(frames).hexdigest(), row["frames_sha256"])
                read_exact, stream = _reader(frames)
                self.assertEqual(receiver.open_record(read_exact), (row["kind"], body))
                self.assertEqual(stream.read(), b"")

    def test_wanted(self) -> None:
        for case in VECTORS["wanted"]:
            with self.subTest(case["about"]):
                mine = [_held(row) for row in case["mine"]]
                theirs = [_held(row) for row in case["theirs"]]
                self.assertEqual(w.wanted(mine, theirs, case["own"]), case["want"])

    def test_inventories_and_wants(self) -> None:
        for case in VECTORS["inventories"]["valid"]:
            self.assertEqual(w.decode_inventory(case["body"].encode()), [_held(row) for row in case["copies"]])
        for body in VECTORS["inventories"]["invalid"]:
            with self.subTest(body=body), self.assertRaises(w.ProtocolError):
                w.decode_inventory(body.encode())
        offered = [_held(row) for row in VECTORS["wants"]["offered"]]
        for case in VECTORS["wants"]["valid"]:
            self.assertEqual(w.decode_want(case["body"].encode(), offered), case["want"])
        for body in VECTORS["wants"]["invalid"]:
            with self.subTest(body=body), self.assertRaises(w.ProtocolError):
                w.decode_want(body.encode(), offered)
        copies = [_held(row) for row in VECTORS["inventories"]["valid"][0]["copies"]]
        self.assertEqual(w.decode_inventory(w.encode_inventory(copies)), copies)


class StrangerTests(unittest.TestCase):
    def test_a_device_without_the_vault_fails_the_first_message(self) -> None:
        initiator = w.Handshake(True, b"\x01" * 32)
        responder = w.Handshake(False, b"\x02" * 32)
        with self.assertRaises(w.ProtocolError):
            responder.read_message(initiator.write_message())

    def test_a_responder_without_the_vault_cannot_answer(self) -> None:
        initiator = w.Handshake(True, b"\x01" * 32)
        responder = w.Handshake(False, b"\x02" * 32)
        message1 = initiator.write_message()
        # A stranger that skips the check still cannot produce message 2.
        responder.state.mix_key_and_hash(responder.psk)
        responder.remote = message1[:32]
        responder.state.mix_hash(responder.remote)
        responder.state.mix_key(responder.remote)
        responder.step = 1
        with self.assertRaises(w.ProtocolError):
            initiator.read_message(responder.write_message())

    def test_a_replayed_first_message_gets_nothing_useful(self) -> None:
        psk = b"\x05" * 32
        initiator = w.Handshake(True, psk)
        message1 = initiator.write_message()
        replayed = w.Handshake(False, psk)
        replayed.read_message(message1)
        message2 = replayed.write_message()
        # The replayer has the first message but not the initiator's private key: a
        # new initiator with its own key cannot read the answer.
        attacker = w.Handshake(True, psk)
        attacker.write_message()
        with self.assertRaises(w.ProtocolError):
            attacker.read_message(message2)

    def test_tampered_and_cut_records_are_refused(self) -> None:
        sender, receiver = _pair(b"\x07" * 32)
        frames = bytearray(sender.seal_record(w.RECORD_COPY, bytes(100000)))
        frames[10] ^= 1
        with self.assertRaises(w.ProtocolError):
            receiver.open_record(_reader(bytes(frames))[0])
        sender, receiver = _pair(b"\x07" * 32)
        frames = sender.seal_record(w.RECORD_COPY, bytes(100000))
        with self.assertRaises(EOFError):
            receiver.open_record(_reader(frames[:-5])[0])

    def test_records_out_of_order_are_refused(self) -> None:
        sender, receiver = _pair(b"\x08" * 32)
        first = sender.seal_record(w.RECORD_INVENTORY, b"{}")
        second = sender.seal_record(w.RECORD_WANT, b"{}")
        with self.assertRaises(w.ProtocolError):
            receiver.open_record(_reader(second + first)[0])

    def test_oversized_records(self) -> None:
        sender, receiver = _pair(b"\x09" * 32)
        with self.assertRaises(ValueError):
            sender.seal_record(w.RECORD_INVENTORY, bytes(w.MAX_LIST_BYTES + 1))
        with self.assertRaises(ValueError):
            sender.seal_record(w.RECORD_DONE, b"x")
        # A peer that claims a huge body is stopped at the header.
        forged = sender.seal_message(bytes([w.RECORD_COPY]) + (w.MAX_COPY_BYTES + 1).to_bytes(4, "big"))
        with self.assertRaises(w.ProtocolError):
            receiver.open_record(_reader(len(forged).to_bytes(2, "big") + forged)[0])

    def test_initiator_choice_is_one_sided(self) -> None:
        a, b = w.new_beacon_nonce(), w.new_beacon_nonce()
        self.assertNotEqual(w.initiates(a, b), w.initiates(b, a))


class AcceptCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.material = password_app.new_vault_key("shared-passphrase", password_app.new_recovery_key(), n=2**14)
        cls.other = password_app.new_vault_key("another-passphrase", password_app.new_recovery_key(), n=2**14)

    def _blob(self, device: str, written: str, material=None) -> bytes:
        copy = folder_sync.DeviceCopy(device, written, {}, {})
        return password_app.seal_bytes(material or self.material, folder_sync.encode_copy(copy))

    def test_rules(self) -> None:
        device = "b" * 16
        blob = self._blob(device, "2026-12-01T10:00:00Z")
        self.assertEqual(w.accept_copy(blob, self.material, device, None).written, "2026-12-01T10:00:00Z")
        self.assertIsNone(w.accept_copy(blob, self.material, "c" * 16, None))
        self.assertIsNone(
            w.accept_copy(self._blob(device, "2026-12-01T10:00:00Z", self.other), self.material, device, None)
        )
        held = w.Held(device, "2026-12-01T10:00:00Z", w.sha256_hex(blob))
        self.assertIsNone(w.accept_copy(blob, self.material, device, held))
        newer = self._blob(device, "2026-12-01T10:00:01Z")
        self.assertIsNotNone(w.accept_copy(newer, self.material, device, held))
        self.assertIsNone(w.accept_copy(blob[:-1] + bytes([blob[-1] ^ 1]), self.material, device, None))

    def test_sync_key_follows_the_vault_key(self) -> None:
        key = w.sync_key_for(self.material)
        self.assertEqual(key, w.sync_key_for(self.material))
        self.assertNotEqual(key, w.sync_key_for(self.other))
        self.assertNotEqual(key, self.material.key)


if __name__ == "__main__":
    unittest.main()
