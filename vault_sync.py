"""Send the encrypted vault to another device on the same network.

The pairing code is checked before any bytes are sent. The passphrase is not
part of this exchange. The offer stops when the window closes.

The receiving device lists every offer it hears and the user picks the one whose
address the sending device shows. It never sends the code to the first device
that answers, so a device that only pretends to offer a vault cannot collect it.
"""

from __future__ import annotations

import hmac
import secrets
import select
import socket
import threading
import time
from dataclasses import dataclass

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


class VaultOffer:
    """Share one vault until another device presents the pairing code."""

    def __init__(self, payload: bytes, code: str | None = None, host: str | None = None) -> None:
        if not payload.startswith(b"LPV"):
            raise ValueError(_("The saved password file is damaged."))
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
                    connection.close()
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

    def _handle(self, connection: socket.socket) -> None:
        connection.settimeout(5)
        data = _read_exact(connection, _HANDSHAKE)
        if data is None or data[:4] != MAGIC:
            connection.sendall(b"NO")
            return
        presented = data[4:].decode("ascii", "replace")
        if not hmac.compare_digest(presented, self.code):
            self.wrong_codes += 1
            if self.wrong_codes >= MAX_WRONG_CODES:
                self.error = TOO_MANY_WRONG_CODES
                self._stop.set()
            connection.sendall(b"NO")
            return
        # sendall's timeout covers the whole payload, so allow a slow network for a large vault.
        connection.settimeout(SEND_SECONDS)
        connection.sendall(b"OK" + len(self.payload).to_bytes(4, "big") + self.payload)
        self.sent = True


def receive_vault(code: str, address: str, timeout: float = 90) -> bytes:
    """Pull a vault from the device at address, which the user picked or typed."""
    pairing = normalize_code(code)
    deadline = time.monotonic() + timeout
    host, port = _split_address(address)
    return _pull(host, port, pairing, deadline)


def _pull(host: str, port: int, code: str, deadline: float) -> bytes:
    remaining = max(1.0, deadline - time.monotonic())
    try:
        connection = socket.create_connection((host, port), timeout=min(5.0, remaining))
    except OSError as exc:
        raise ValueError(_("Could not reach the other device.")) from exc
    try:
        connection.settimeout(min(10.0, remaining))
        connection.sendall(MAGIC + code.encode("ascii"))
        marker = _read_exact(connection, 2)
        if marker != b"OK":
            raise ValueError(_("That pairing code was refused."))
        length_bytes = _read_exact(connection, 4)
        if length_bytes is None:
            raise ValueError(_("The other device closed the connection."))
        length = int.from_bytes(length_bytes, "big")
        if length > MAX_VAULT_BYTES:
            raise ValueError(too_large_to_receive())
        if length < 48:
            raise ValueError(_("The saved password file is damaged."))
        blob = _read_exact(connection, length)
        if blob is None or not blob.startswith(b"LPV"):
            raise ValueError(_("The saved password file is damaged."))
        return blob
    finally:
        connection.close()
