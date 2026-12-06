"""Send the encrypted vault to another device on the same network.

The pairing code is checked before any bytes are sent. The passphrase is not
part of this exchange. The offer stops when the window closes.

Both devices turn the pairing code into a shared key with CPace (a
password-authenticated key exchange on X25519, draft-irtf-cfrg-cpace), so the
code never crosses the network and each connection allows one guess at it.
The vault is then sent encrypted with that key. Version 1 ("LPS1", the code in
the clear) is still accepted for one release, so 1.32 and earlier can take part.

The receiving device lists every offer it hears and the user picks the one whose
address the sending device shows. It never sends the code to the first device
that answers, so a device that only pretends to offer a vault cannot collect it.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import select
import socket
import threading
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from i18n import _

MAGIC = b"LPS1"
CODE_LENGTH = 6
UDP_PORT = 39221
# About 6,000 entries with full notes and history. 1.31.10 and earlier stop at 1 MiB.
MAX_VAULT_BYTES = 16 * 1024 * 1024
MAX_VAULT_MEGABYTES = MAX_VAULT_BYTES // (1024 * 1024)
OFFER_SECONDS = 120
SEND_SECONDS = 60
# Three guesses at a 6-digit code succeed with probability 3 in 1,000,000.
MAX_WRONG_CODES = 3
NO_OFFERS = _("No device is offering a vault.")
# Listen this long after the first offer is heard, so the others show up too.
GATHER_SECONDS = 2.0
# More offers than this on one network are not worth listing.
MAX_FOUND_OFFERS = 16
TOO_MANY_WRONG_CODES = (
    _("Too many wrong pairing codes, so the offer stopped. Nothing was sent. "
    "Start a new offer to try again.")
)
_HANDSHAKE = 4 + CODE_LENGTH

# Version 2: CPace on X25519 with SHA-512 (draft-irtf-cfrg-cpace, the CPACE-X25519-SHA512 suite).
MAGIC_V2 = b"LPS2"
SID_BYTES = 16
POINT_BYTES = 32
TAG_BYTES = 32
NONCE_BYTES = 12
SEAL_OVERHEAD = NONCE_BYTES + 16
CPACE_DSI = b"CPace255"
TRANSFER_CI = b"LocalPassword vault transfer"
_FIELD = 2**255 - 19
_CURVE_A = 486662
_SENDER_CONFIRMS = b"LPS2 sender confirms"
_RECEIVER_CONFIRMS = b"LPS2 receiver confirms"
_VAULT_KEY = b"LPS2 vault key"


def _leb128(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def _prepend_len(data: bytes) -> bytes:
    return _leb128(len(data)) + data


def _lv_cat(*parts: bytes) -> bytes:
    return b"".join(_prepend_len(part) for part in parts)


def generator_string(prs: bytes, ci: bytes, sid: bytes, s_in_bytes: int = 128) -> bytes:
    """The hash input that binds the code, channel and session to the generator."""
    padding = max(0, s_in_bytes - 1 - len(_prepend_len(prs)) - len(_prepend_len(CPACE_DSI)))
    return _lv_cat(CPACE_DSI, prs, bytes(padding), ci, sid)


def elligator2(field_element: int) -> int:
    """RFC 9380 map_to_curve_elligator2 for curve25519 (Z = 2), returning the u-coordinate."""
    p = _FIELD
    tv1 = 2 * field_element * field_element % p
    if tv1 == p - 1:
        tv1 = 0
    x1 = -_CURVE_A * pow(1 + tv1, p - 2, p) % p
    gx1 = (x1 * x1 * x1 + _CURVE_A * x1 * x1 + x1) % p
    if pow(gx1, (p - 1) // 2, p) in (0, 1):
        return x1
    return (-x1 - _CURVE_A) % p


def calculate_generator(code: str, sid: bytes, ci: bytes = TRANSFER_CI) -> bytes:
    digest = bytearray(hashlib.sha512(generator_string(code.encode("ascii"), ci, sid)).digest()[:32])
    digest[31] &= 0x7F
    return elligator2(int.from_bytes(digest, "little") % _FIELD).to_bytes(32, "little")


def x25519(scalar: bytes, point: bytes) -> bytes:
    """scalar_mult_vfy: the shared u-coordinate, or all zeros for a low-order point."""
    masked = point[:31] + bytes([point[31] & 0x7F])
    try:
        return X25519PrivateKey.from_private_bytes(scalar).exchange(X25519PublicKey.from_public_bytes(masked))
    except ValueError:
        return bytes(POINT_BYTES)


def session_key(
    sid: bytes, shared: bytes, receiver_point: bytes, sender_point: bytes, receiver_data: bytes = b"", sender_data: bytes = b""
) -> bytes:
    """CPace ISK, initiator-responder transcript; the receiver starts. The transfer sends no associated data."""
    transcript = _lv_cat(receiver_point, receiver_data) + _lv_cat(sender_point, sender_data)
    return hashlib.sha512(_lv_cat(CPACE_DSI + b"_ISK", sid, shared) + transcript).digest()


def _tag(key: bytes, label: bytes) -> bytes:
    return hmac.new(key, label, hashlib.sha256).digest()


def seal(key: bytes, sid: bytes, payload: bytes, nonce: bytes | None = None) -> bytes:
    nonce = nonce or secrets.token_bytes(NONCE_BYTES)
    return nonce + AESGCM(_tag(key, _VAULT_KEY)).encrypt(nonce, payload, MAGIC_V2 + sid)


def unseal(key: bytes, sid: bytes, sealed: bytes) -> bytes:
    try:
        return AESGCM(_tag(key, _VAULT_KEY)).decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], MAGIC_V2 + sid)
    except (InvalidTag, ValueError) as exc:
        raise ValueError(_("The vault file is damaged.")) from exc


class _OlderSender(Exception):
    """The other device only speaks version 1."""


def too_large_to_send() -> str:
    return _(
        "This vault is larger than {limit} MB, too large to send over the network. "
        "Use Export vault and copy the file to the other device instead."
    ).format(limit=MAX_VAULT_MEGABYTES)


def too_large_to_receive() -> str:
    return _(
        "The other device's vault is larger than {limit} MB, too large to receive over the "
        "network. Use Export vault on that device and copy the file here instead."
    ).format(limit=MAX_VAULT_MEGABYTES)


def new_pairing_code() -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(CODE_LENGTH))


def normalize_code(code: str) -> str:
    digits = "".join(character for character in code if character.isdigit())
    if len(digits) != CODE_LENGTH:
        raise ValueError(_("The pairing code is 6 digits."))
    return digits


def lan_addresses() -> list[str]:
    """IPv4 addresses another device on this network can use."""
    found: list[str] = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))
        address = probe.getsockname()[0]
    except OSError:
        address = ""
    finally:
        probe.close()
    if address and not address.startswith("127."):
        found.append(address)
    return found


@dataclass(frozen=True)
class FoundOffer:
    """A device offering a vault, as heard on this network."""

    host: str
    port: int

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"


def find_offers(
    timeout: float = 60,
    gather: float = GATHER_SECONDS,
    port: int = UDP_PORT,
    stop: threading.Event | None = None,
) -> list[FoundOffer]:
    """Every device offering a vault on this network, in the order heard.

    Waits up to timeout for the first offer, then listens for gather seconds more.
    Nothing is sent to any of them: the user picks one by its address.
    """
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        udp.bind(("", port))
    except OSError as exc:
        udp.close()
        raise ValueError(_("Could not listen for the other device.")) from exc
    udp.settimeout(0.2)
    found: list[FoundOffer] = []
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline and len(found) < MAX_FOUND_OFFERS:
            if stop is not None and stop.is_set():
                break
            try:
                packet, sender = udp.recvfrom(32)
            except TimeoutError:
                continue
            if len(packet) < 6 or packet[:4] != MAGIC:
                continue
            offer = FoundOffer(sender[0], int.from_bytes(packet[4:6], "big"))
            if offer.port == 0 or offer in found:
                continue
            if not found:
                deadline = min(deadline, time.monotonic() + gather)
            found.append(offer)
    finally:
        udp.close()
    return found


def _read_exact(connection: socket.socket, size: int) -> bytes | None:
    buffer = bytearray()
    while len(buffer) < size:
        try:
            chunk = connection.recv(size - len(buffer))
        except TimeoutError:
            return None
        if not chunk:
            return None
        buffer.extend(chunk)
    return bytes(buffer)


def _split_address(address: str) -> tuple[str, int]:
    text = address.strip()
    if ":" not in text:
        raise ValueError(_("The other device's address needs a port, such as 192.168.1.20:12345."))
    host, port_text = text.rsplit(":", 1)
    try:
        port = int(port_text)
    except ValueError as exc:
        raise ValueError(_("The other device's address needs a port, such as 192.168.1.20:12345.")) from exc
    if not host or port < 1 or port > 65535:
        raise ValueError(_("The other device's address needs a port, such as 192.168.1.20:12345."))
    return host, port


# How long a served connection waits for the other device to close its side.
_CLOSE_SECONDS = 2.0


def _close_served(connection: socket.socket) -> None:
    """Close a connection so the other device can still read the last reply.

    Closing a socket that has unread bytes waiting makes Windows reset the
    connection, and the reset can discard a reply the other device has not read
    yet. So finish sending first, then read and discard what the other device
    sent until it closes its side, for a short while at most, and only then close.
    """
    try:
        connection.shutdown(socket.SHUT_WR)
        deadline = time.monotonic() + _CLOSE_SECONDS
        while (remaining := deadline - time.monotonic()) > 0:
            connection.settimeout(remaining)
            if not connection.recv(4096):
                break
    except OSError:
        pass
    finally:
        connection.close()


class VaultOffer:
    """Share one vault until another device presents the pairing code."""

    def __init__(self, payload: bytes, code: str | None = None, host: str | None = None) -> None:
        if not payload.startswith(b"LPV"):
            raise ValueError(_("The vault file is damaged."))
        if len(payload) > MAX_VAULT_BYTES:
            raise ValueError(too_large_to_send())
        self.payload = payload
        self.code = normalize_code(code) if code is not None else new_pairing_code()
        self.port = 0
        self.addresses = lan_addresses()
        # Listen only on this network's address, not on every interface. With no
        # route to find it, fall back to all interfaces so a network without a
        # gateway still works.
        self.host = host or (self.addresses[0] if self.addresses else "0.0.0.0")
        self.sent = False
        self.error = ""
        self.wrong_codes = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._tcp: socket.socket | None = None
        self._udp: socket.socket | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._serve, name="vault-offer", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 2
        while self.port == 0 and not self.error and time.monotonic() < deadline:
            time.sleep(0.01)
        if self.port == 0 and not self.error:
            self.error = _("Could not offer the vault on this network.")

    def stop(self) -> None:
        self._stop.set()
        for held in (self._tcp, self._udp):
            if held is not None:
                try:
                    held.close()
                except OSError:
                    pass
        if self._thread is not None:
            self._thread.join(timeout=2)

    def where(self) -> str:
        if self.addresses:
            return ", ".join(f"{ip}:{self.port}" for ip in self.addresses)
        if self.port:
            return _("port {port}").format(port=self.port)
        return ""

    def _serve(self) -> None:
        tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            tcp.bind((self.host, 0))
            tcp.listen(1)
            tcp.setblocking(False)
            self._tcp = tcp
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            # Beacons leave from the same address, which receivers connect back to.
            udp.bind((self.host, 0))
            self._udp = udp
            # Set last: start() returns once the port is known, so both sockets are ready.
            self.port = int(tcp.getsockname()[1])
            deadline = time.monotonic() + OFFER_SECONDS
            next_beacon = 0.0
            while not self._stop.is_set() and time.monotonic() < deadline and not self.sent:
                now = time.monotonic()
                if now >= next_beacon:
                    self._beacon()
                    next_beacon = now + 0.4
                try:
                    readable, _writable, _failed = select.select([tcp], [], [], 0.2)
                except OSError:
                    break
                if not readable:
                    continue
                try:
                    connection, _address = tcp.accept()
                except OSError:
                    break
                try:
                    self._handle(connection)
                finally:
                    _close_served(connection)
        except OSError:
            if not self._stop.is_set():
                self.error = _("Could not offer the vault on this network.")
        finally:
            try:
                tcp.close()
            except OSError:
                pass
            if self._udp is not None:
                try:
                    self._udp.close()
                except OSError:
                    pass

    def _beacon(self) -> None:
        if self._udp is None or self.port == 0:
            return
        packet = MAGIC + self.port.to_bytes(2, "big")
        try:
            self._udp.sendto(packet, ("255.255.255.255", UDP_PORT))
        except OSError:
            pass

    def _wrong_code(self) -> None:
        count = self.wrong_codes + 1
        # Set the error before the count, so anyone who sees the third wrong code also sees why the offer stopped.
        if count >= MAX_WRONG_CODES:
            self.error = TOO_MANY_WRONG_CODES
            self._stop.set()
        self.wrong_codes = count

    def _handle(self, connection: socket.socket) -> None:
        connection.settimeout(5)
        magic = _read_exact(connection, 4)
        if magic == MAGIC_V2:
            self._handle_v2(connection)
            return
        rest = _read_exact(connection, CODE_LENGTH) if magic == MAGIC else None
        if rest is None:
            connection.sendall(b"NO")
            return
        # Version 1, for 1.32 and earlier: the code arrives in the clear. Drop in 1.37.0.
        presented = rest.decode("ascii", "replace")
        if not hmac.compare_digest(presented, self.code):
            self._wrong_code()
            connection.sendall(b"NO")
            return
        # sendall's timeout covers the whole payload, so allow a slow network for a large vault.
        connection.settimeout(SEND_SECONDS)
        connection.sendall(b"OK" + len(self.payload).to_bytes(4, "big") + self.payload)
        self.sent = True

    def _handle_v2(self, connection: socket.socket) -> None:
        hello = _read_exact(connection, SID_BYTES + POINT_BYTES)
        if hello is None:
            connection.sendall(b"NO")
            return
        sid, receiver_point = hello[:SID_BYTES], hello[SID_BYTES:]
        scalar = secrets.token_bytes(32)
        sender_point = x25519(scalar, calculate_generator(self.code, sid))
        shared = x25519(scalar, receiver_point)
        if shared == bytes(POINT_BYTES):
            self._wrong_code()
            connection.sendall(b"NO")
            return
        key = session_key(sid, shared, receiver_point, sender_point)
        connection.sendall(b"OK" + sender_point + _tag(key, _SENDER_CONFIRMS))
        # Any exchange that does not end with the receiver's confirmation was a guess at the code.
        confirmation = _read_exact(connection, TAG_BYTES)
        if confirmation is None or not hmac.compare_digest(confirmation, _tag(key, _RECEIVER_CONFIRMS)):
            self._wrong_code()
            try:
                connection.sendall(b"NO")
            except OSError:
                pass
            return
        sealed = seal(key, sid, self.payload)
        connection.settimeout(SEND_SECONDS)
        connection.sendall(b"OK" + len(sealed).to_bytes(4, "big") + sealed)
        self.sent = True


def receive_vault(code: str, address: str, timeout: float = 90) -> bytes:
    """Pull a vault from the device at address, which the user picked or typed."""
    pairing = normalize_code(code)
    deadline = time.monotonic() + timeout
    host, port = _split_address(address)
    try:
        return _pull_v2(host, port, pairing, deadline)
    except _OlderSender:
        # 1.32 and earlier answer version 2 with NO before any pairing step. Drop in 1.37.0.
        return _pull(host, port, pairing, deadline)


def _connect(host: str, port: int, deadline: float) -> socket.socket:
    remaining = max(1.0, deadline - time.monotonic())
    try:
        connection = socket.create_connection((host, port), timeout=min(5.0, remaining))
    except OSError as exc:
        raise ValueError(_("Could not reach the other device.")) from exc
    connection.settimeout(min(10.0, remaining))
    return connection


def _read_length(connection: socket.socket, overhead: int) -> int:
    length_bytes = _read_exact(connection, 4)
    if length_bytes is None:
        raise ValueError(_("The other device closed the connection."))
    length = int.from_bytes(length_bytes, "big")
    if length > MAX_VAULT_BYTES + overhead:
        raise ValueError(too_large_to_receive())
    if length < 48 + overhead:
        raise ValueError(_("The vault file is damaged."))
    return length


def _pull_v2(host: str, port: int, code: str, deadline: float) -> bytes:
    connection = _connect(host, port, deadline)
    try:
        sid = secrets.token_bytes(SID_BYTES)
        scalar = secrets.token_bytes(32)
        receiver_point = x25519(scalar, calculate_generator(code, sid))
        connection.sendall(MAGIC_V2 + sid + receiver_point)
        try:
            marker = _read_exact(connection, 2)
        except OSError as exc:
            # An older sender closes after the first 10 bytes, which can reset the connection.
            raise _OlderSender from exc
        if marker in (b"NO", None):
            raise _OlderSender
        answer = _read_exact(connection, POINT_BYTES + TAG_BYTES) if marker == b"OK" else None
        if answer is None:
            raise ValueError(_("The other device closed the connection."))
        sender_point, sender_tag = answer[:POINT_BYTES], answer[POINT_BYTES:]
        shared = x25519(scalar, sender_point)
        key = session_key(sid, shared, receiver_point, sender_point)
        if shared == bytes(POINT_BYTES) or not hmac.compare_digest(sender_tag, _tag(key, _SENDER_CONFIRMS)):
            # Tell the sender, and wait until it has counted the wrong code.
            connection.sendall(bytes(TAG_BYTES))
            _read_exact(connection, 2)
            raise ValueError(_("That pairing code was refused."))
        connection.sendall(_tag(key, _RECEIVER_CONFIRMS))
        if _read_exact(connection, 2) != b"OK":
            raise ValueError(_("That pairing code was refused."))
        sealed = _read_exact(connection, _read_length(connection, SEAL_OVERHEAD))
        if sealed is None:
            raise ValueError(_("The vault file is damaged."))
        blob = unseal(key, sid, sealed)
        if not blob.startswith(b"LPV"):
            raise ValueError(_("The vault file is damaged."))
        return blob
    except OSError as exc:
        raise ValueError(_("The other device closed the connection.")) from exc
    finally:
        connection.close()


def _pull(host: str, port: int, code: str, deadline: float) -> bytes:
    connection = _connect(host, port, deadline)
    try:
        connection.sendall(MAGIC + code.encode("ascii"))
        marker = _read_exact(connection, 2)
        if marker != b"OK":
            raise ValueError(_("That pairing code was refused."))
        blob = _read_exact(connection, _read_length(connection, 0))
        if blob is None or not blob.startswith(b"LPV"):
            raise ValueError(_("The vault file is damaged."))
        return blob
    finally:
        connection.close()
