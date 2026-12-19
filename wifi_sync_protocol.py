"""Sync over Wi-Fi, protocol only: keys, handshake, records and the copy exchange rules.

This module has no sockets and no discovery; it only turns bytes into bytes, so
the network code that uses it stays small and the protocol can be checked against
the vectors that the Android and iPhone apps share
(android/vault/src/test/resources/wifi_sync_vectors.json). See docs/WIFI_SYNC.md.

Handshake: Noise NNpsk0 with X25519, AES-GCM and SHA-256
(the Noise Protocol Framework, revision 34), the sync key as the
pre-shared key. Transport: records of one type byte, a 4-byte big-endian body
length and the body, cut into Noise transport messages of at most 65535 bytes,
each sent after a 2-byte big-endian length.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROTOCOL_NAME = b"Noise_NNpsk0_25519_AESGCM_SHA256"
PROLOGUE = b"LocalPassword Wi-Fi sync v1"
SYNC_KEY_INFO = b"LocalPassword Wi-Fi sync v1"
BEACON_LABEL = b"beacon"
SERVICE_TYPE = "_localpassword._tcp"
# Join over Wi-Fi: a device waiting to add another one (Add a device) announces this type.
JOIN_SERVICE_TYPE = "_lpjoin._tcp"
BEACON_NONCE_BYTES = 16
BEACON_TAG_BYTES = 16
KEY_BYTES = 32
TAG_OVERHEAD = 16
MAX_MESSAGE = 65535
MAX_CHUNK = MAX_MESSAGE - TAG_OVERHEAD
HEADER_BYTES = 5

# Record types. wifi_sync.run_session sends them in this order.
RECORD_INVENTORY = 1
RECORD_WANT = 2
RECORD_COPY = 3
RECORD_DONE = 4

MAX_COPY_BYTES = 16 * 1024 * 1024
MAX_LIST_BYTES = 256 * 1024
MAX_DEVICES = 256
_LIMITS = {
    RECORD_INVENTORY: MAX_LIST_BYTES,
    RECORD_WANT: MAX_LIST_BYTES,
    RECORD_COPY: MAX_COPY_BYTES,
    RECORD_DONE: 0,
}
_DEVICE = re.compile(r"\A[0-9a-f]{16}\Z")
_SHA256 = re.compile(r"\A[0-9a-f]{64}\Z")
_STAMP = re.compile(r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z\Z")


class ProtocolError(ValueError):
    """The other device broke the protocol, or does not hold this vault."""


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def sync_key(vault_key: bytes, sealed_prefix: bytes) -> bytes:
    """HKDF-SHA256 (RFC 5869) of the vault key, salted with the vault's envelope prefix."""
    if len(vault_key) != KEY_BYTES:
        raise ValueError("The vault key must be 32 bytes.")
    prk = _hmac(hashlib.sha256(sealed_prefix).digest(), vault_key)
    return _hmac(prk, SYNC_KEY_INFO + b"\x01")


def beacon_tag(key: bytes, nonce: bytes) -> bytes:
    if len(nonce) != BEACON_NONCE_BYTES:
        raise ValueError("A beacon nonce is 16 bytes.")
    return _hmac(key, BEACON_LABEL + nonce)[:BEACON_TAG_BYTES]


def beacon_matches(key: bytes, nonce: bytes, tag: bytes) -> bool:
    return len(nonce) == BEACON_NONCE_BYTES and hmac.compare_digest(beacon_tag(key, nonce), tag)


def initiates(own_nonce: bytes, peer_nonce: bytes) -> bool:
    """The device whose beacon nonce sorts first connects; the other listens."""
    return own_nonce < peer_nonce


def _hkdf(chaining_key: bytes, ikm: bytes, outputs: int) -> list[bytes]:
    temp = _hmac(chaining_key, ikm)
    out = [_hmac(temp, b"\x01")]
    for index in range(2, outputs + 1):
        out.append(_hmac(temp, out[-1] + bytes([index])))
    return out


def _nonce(counter: int) -> bytes:
    return b"\x00\x00\x00\x00" + struct.pack(">Q", counter)


class CipherState:
    def __init__(self, key: bytes | None = None) -> None:
        self.key = key
        self.counter = 0

    def encrypt(self, ad: bytes, plaintext: bytes) -> bytes:
        if self.key is None:
            return plaintext
        if self.counter >= 2**64 - 1:
            raise ProtocolError("Too many messages.")
        sealed = AESGCM(self.key).encrypt(_nonce(self.counter), plaintext, ad)
        self.counter += 1
        return sealed

    def decrypt(self, ad: bytes, ciphertext: bytes) -> bytes:
        if self.key is None:
            return ciphertext
        if self.counter >= 2**64 - 1:
            raise ProtocolError("Too many messages.")
        try:
            plain = AESGCM(self.key).decrypt(_nonce(self.counter), ciphertext, ad)
        except InvalidTag as exc:
            raise ProtocolError("The other device does not hold this vault.") from exc
        self.counter += 1
        return plain


class _Symmetric:
    def __init__(self) -> None:
        name = PROTOCOL_NAME
        self.h = name if len(name) == 32 else hashlib.sha256(name).digest()
        self.ck = self.h
        self.cipher = CipherState()

    def mix_hash(self, data: bytes) -> None:
        self.h = hashlib.sha256(self.h + data).digest()

    def mix_key(self, ikm: bytes) -> None:
        self.ck, key = _hkdf(self.ck, ikm, 2)
        self.cipher = CipherState(key)

    def mix_key_and_hash(self, ikm: bytes) -> None:
        self.ck, temp_h, key = _hkdf(self.ck, ikm, 3)
        self.mix_hash(temp_h)
        self.cipher = CipherState(key)

    def encrypt_and_hash(self, plaintext: bytes) -> bytes:
        sealed = self.cipher.encrypt(self.h, plaintext)
        self.mix_hash(sealed)
        return sealed

    def decrypt_and_hash(self, ciphertext: bytes) -> bytes:
        plain = self.cipher.decrypt(self.h, ciphertext)
        self.mix_hash(ciphertext)
        return plain

    def split(self) -> tuple[CipherState, CipherState]:
        first, second = _hkdf(self.ck, b"", 2)
        return CipherState(first), CipherState(second)


def _public(private: X25519PrivateKey) -> bytes:
    return private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _dh(private: X25519PrivateKey, public: bytes) -> bytes:
    try:
        return private.exchange(X25519PublicKey.from_public_bytes(public))
    except ValueError as exc:  # an all-zero shared secret: a low-order point
        raise ProtocolError("The other device sent a bad key.") from exc


class Handshake:
    """One side of NNpsk0: the initiator writes message 1, the responder message 2."""

    def __init__(
        self, initiator: bool, psk: bytes, *, prologue: bytes = PROLOGUE, ephemeral: bytes | None = None
    ) -> None:
        if len(psk) != KEY_BYTES:
            raise ValueError("The pre-shared key must be 32 bytes.")
        self.initiator = initiator
        self.psk = psk
        self.state = _Symmetric()
        self.state.mix_hash(prologue)
        self.ephemeral = X25519PrivateKey.from_private_bytes(ephemeral) if ephemeral else X25519PrivateKey.generate()
        self.remote: bytes | None = None
        self.step = 0

    def _write_e(self) -> bytes:
        public = _public(self.ephemeral)
        self.state.mix_hash(public)
        self.state.mix_key(public)
        return public

    def _read_e(self, message: bytes) -> bytes:
        if len(message) < 32:
            raise ProtocolError("The handshake was cut short.")
        self.remote = message[:32]
        self.state.mix_hash(self.remote)
        self.state.mix_key(self.remote)
        return message[32:]

    def write_message(self, payload: bytes = b"") -> bytes:
        if self.initiator and self.step == 0:
            self.state.mix_key_and_hash(self.psk)
            out = self._write_e()
        elif not self.initiator and self.step == 1:
            out = self._write_e()
            assert self.remote is not None
            self.state.mix_key(_dh(self.ephemeral, self.remote))
        else:
            raise ProtocolError("Out of turn.")
        self.step += 1
        return out + self.state.encrypt_and_hash(payload)

    def read_message(self, message: bytes) -> bytes:
        if len(message) > MAX_MESSAGE:
            raise ProtocolError("The handshake is too long.")
        if not self.initiator and self.step == 0:
            self.state.mix_key_and_hash(self.psk)
            rest = self._read_e(message)
        elif self.initiator and self.step == 1:
            rest = self._read_e(message)
            assert self.remote is not None
            self.state.mix_key(_dh(self.ephemeral, self.remote))
        else:
            raise ProtocolError("Out of turn.")
        self.step += 1
        return self.state.decrypt_and_hash(rest)

    @property
    def finished(self) -> bool:
        return self.step == 2

    @property
    def handshake_hash(self) -> bytes:
        return self.state.h

    def transport(self) -> Transport:
        if not self.finished:
            raise ProtocolError("The handshake is not finished.")
        first, second = self.state.split()
        return Transport(send=first, receive=second) if self.initiator else Transport(send=second, receive=first)


@dataclass
class Transport:
    send: CipherState
    receive: CipherState

    def seal_message(self, plaintext: bytes) -> bytes:
        return self.send.encrypt(b"", plaintext)

    def open_message(self, ciphertext: bytes) -> bytes:
        return self.receive.decrypt(b"", ciphertext)

    def seal_record(self, kind: int, body: bytes) -> bytes:
        """The frames for one record: each a 2-byte length and a Noise transport message."""
        if kind not in _LIMITS or len(body) > _LIMITS[kind]:
            raise ValueError("Record too large.")
        plain = bytes([kind]) + struct.pack(">I", len(body)) + body
        frames = bytearray()
        for start in range(0, len(plain), MAX_CHUNK):
            sealed = self.seal_message(plain[start : start + MAX_CHUNK])
            frames += struct.pack(">H", len(sealed)) + sealed
        return bytes(frames)

    def _read_frame(self, read_exact: Callable[[int], bytes]) -> bytes:
        size = struct.unpack(">H", read_exact(2))[0]
        if size < TAG_OVERHEAD:
            raise ProtocolError("A message is too short.")
        return self.open_message(read_exact(size))

    def open_record(self, read_exact: Callable[[int], bytes]) -> tuple[int, bytes]:
        """Read one record. read_exact(n) returns exactly n bytes or raises."""
        first = self._read_frame(read_exact)
        if len(first) < HEADER_BYTES:
            raise ProtocolError("A record is too short.")
        kind, length = first[0], struct.unpack(">I", first[1:HEADER_BYTES])[0]
        if kind not in _LIMITS or length > _LIMITS[kind]:
            raise ProtocolError("A record is too large or of an unknown kind.")
        plain = bytearray(first)
        total = HEADER_BYTES + length
        while len(plain) < total:
            if len(plain) % MAX_CHUNK:
                raise ProtocolError("A record was cut short.")
            plain += self._read_frame(read_exact)
        if len(plain) != total:
            raise ProtocolError("A record has extra bytes.")
        return kind, bytes(plain[HEADER_BYTES:])


@dataclass(frozen=True)
class Held:
    """A device copy this device holds: when it was written and its SHA-256."""

    device: str
    written: str
    sha256: str


def encode_inventory(copies: list[Held]) -> bytes:
    rows = [
        {"device": c.device, "written": c.written, "sha256": c.sha256} for c in sorted(copies, key=lambda c: c.device)
    ]
    return json.dumps({"v": 1, "copies": rows}, separators=(",", ":")).encode("utf-8")


def _json(body: bytes) -> dict:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ProtocolError("A list from the other device is damaged.") from exc
    if not isinstance(data, dict) or type(data.get("v")) is not int or data.get("v") != 1:
        raise ProtocolError("The other device runs a different version of Wi-Fi sync.")
    return data


def decode_inventory(body: bytes) -> list[Held]:
    rows = _json(body).get("copies")
    if not isinstance(rows, list) or len(rows) > MAX_DEVICES:
        raise ProtocolError("A list from the other device is damaged.")
    held: dict[str, Held] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ProtocolError("A list from the other device is damaged.")
        device, written, digest = row.get("device"), row.get("written"), row.get("sha256")
        if not (isinstance(device, str) and _DEVICE.match(device)):
            raise ProtocolError("A list from the other device is damaged.")
        if not (isinstance(written, str) and _STAMP.match(written)):
            raise ProtocolError("A list from the other device is damaged.")
        if not (isinstance(digest, str) and _SHA256.match(digest)) or device in held:
            raise ProtocolError("A list from the other device is damaged.")
        held[device] = Held(device, written, digest)
    return list(held.values())


def encode_want(devices: list[str]) -> bytes:
    return json.dumps({"v": 1, "want": sorted(devices)}, separators=(",", ":")).encode("utf-8")


def decode_want(body: bytes, offered: list[Held]) -> list[str]:
    """The devices the other side asked for; each must be one this side offered."""
    rows = _json(body).get("want")
    names = {c.device for c in offered}
    if not isinstance(rows, list) or len(rows) > MAX_DEVICES or len(set(map(str, rows))) != len(rows):
        raise ProtocolError("A list from the other device is damaged.")
    if not all(isinstance(row, str) and row in names for row in rows):
        raise ProtocolError("The other device asked for a copy that was not offered.")
    return list(rows)


def wanted(mine: list[Held], theirs: list[Held], own_device: str) -> list[str]:
    """Copies to ask for: devices this side lacks, or holds an older copy of.

    This device's own copy is never taken from another: it is the only writer
    of it. "Newer" here uses the stamp the other side reports; the copy itself
    is checked again after it arrives (accept_copy).
    """
    have = {c.device: c for c in mine}
    out = []
    for copy in theirs:
        if copy.device == own_device:
            continue
        current = have.get(copy.device)
        if current is None or (copy.written > current.written and copy.sha256 != current.sha256):
            out.append(copy.device)
    return sorted(out)


def sha256_hex(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def new_beacon_nonce() -> bytes:
    return os.urandom(BEACON_NONCE_BYTES)


def accept_copy(blob: bytes, material, device: str, current: Held | None):
    """The DeviceCopy in a received blob, or None when it must be dropped.

    A copy is kept only when it opens with this vault's key, names the device
    it was asked for, and is newer than the copy already held.
    """
    from folder_sync import decode_copy
    from vault_store import same_key_bytes

    if len(blob) > MAX_COPY_BYTES:
        return None
    try:
        raw = same_key_bytes(blob, material)
        copy = None if raw is None else decode_copy(raw)
    except ValueError:
        return None
    if copy is None or copy.device != device or not _STAMP.match(copy.written):
        return None
    if current is not None and copy.written <= current.written:
        return None
    return copy


def sync_key_for(material) -> bytes:
    """The sync key of an unlocked vault (VaultKey from vault_store)."""
    from vault_store import _sealed_prefix

    if material is None or not material.recovery_wrap:
        raise ValueError("The vault is locked.")
    return sync_key(material.key, _sealed_prefix(material))
