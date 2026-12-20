"""Join over Wi-Fi: give a new device this vault with a 6-digit code, with no address to type.

The device with the vault chooses Add a device. It offers the encrypted vault with
vault_sync.VaultOffer (the Send vault exchange: CPace on the code, then the vault
sealed with the resulting key) and announces the offer by Bonjour as _lpjoin._tcp.
The announcement holds only a random name, the port and a random value: nothing
about the vault or the person.

The new device chooses Join my other devices, then Over Wi-Fi, and types the code.
It listens for those announcements on the local network (it announces nothing
itself) and presents the code to each offer it hears. The code never crosses the
network; a wrong one gets nothing, and three wrong codes stop the offer. The vault
is saved only once its passphrase or recovery key opens it there. Both devices then
turn on Sync over Wi-Fi.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable

import vault_sync
import wifi_sync
import wifi_sync_protocol as protocol
from i18n import _
from wifi_sync import Discovery, Peer

JOIN_SERVICE_TYPE = protocol.JOIN_SERVICE_TYPE
# How long the new device listens for a waiting device, and how much longer once it hears one.
LOOK_SECONDS = 10.0
GATHER_SECONDS = 1.5
MAX_OFFERS = 8


def no_device_found() -> str:
    return _(
        "No device is waiting to add this one. On a device that has your vault, choose Add a device, "
        "keep it open, and check that both devices are on the same Wi-Fi."
    )


def bonjour_missing() -> str:
    return _(
        "This device cannot announce itself on the network. On the new device, use Receive vault "
        "and type this address instead."
    )


def announcement() -> dict[str, str]:
    """A TXT record for an offer: a fresh random value and an empty tag, so it says nothing about the vault."""
    return {"n": secrets.token_hex(protocol.BEACON_NONCE_BYTES), "t": "00" * protocol.BEACON_TAG_BYTES}


class DeviceOffer:
    """Add a device: offer the encrypted vault until a new device presents the code."""

    def __init__(self, payload: bytes, discovery: Discovery, host: str | None = None) -> None:
        self.offer = vault_sync.VaultOffer(payload, host=host)
        self.discovery = discovery
        self.announced = False

    @property
    def code(self) -> str:
        return self.offer.code

    @property
    def sent(self) -> bool:
        return self.offer.sent

    @property
    def error(self) -> str:
        return self.offer.error

    @property
    def expired(self) -> bool:
        return self.offer.expired

    def where(self) -> str:
        return self.offer.where()

    def start(self) -> None:
        self.offer.start()
        if self.offer.error or self.offer.port == 0:
            raise ValueError(self.offer.error or _("Could not offer the vault on this network."))
        try:
            self.discovery.start(self.offer.port, announcement(), lambda _peer: None, lambda _nonce: None)
            self.announced = True
        except OSError:
            # Still reachable by its address through Receive vault.
            self.announced = False

    def stop(self) -> None:
        try:
            self.discovery.stop()
        except OSError:
            pass
        self.offer.stop()


def find_devices(
    discovery: Discovery,
    seconds: float = LOOK_SECONDS,
    gather: float = GATHER_SECONDS,
    stop: threading.Event | None = None,
    allow_loopback: bool = False,
) -> list[Peer]:
    """Every device announcing Add a device on this network, in the order heard."""
    found: list[Peer] = []
    lock = threading.Lock()
    heard = threading.Event()

    def add(peer: Peer) -> None:
        if not wifi_sync.is_local_address(peer.host, allow_loopback=allow_loopback):
            return
        with lock:
            if len(found) < MAX_OFFERS and all((p.host, p.port) != (peer.host, peer.port) for p in found):
                found.append(peer)
        heard.set()

    discovery.start(0, {}, add, lambda _nonce: None)
    try:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if stop is not None and stop.is_set():
                break
            if heard.wait(0.1):
                deadline = min(deadline, time.monotonic() + gather)
                heard.clear()
    finally:
        discovery.stop()
    with lock:
        return list(found)


def join_vault(
    code: str,
    discovery_factory: Callable[[], Discovery],
    address: str = "",
    seconds: float = LOOK_SECONDS,
    stop: threading.Event | None = None,
    allow_loopback: bool = False,
) -> bytes:
    """The encrypted vault from the device that shows this code. Raises ValueError with a message."""
    pairing = vault_sync.normalize_code(code)
    if address:
        return vault_sync.receive_vault(pairing, address)
    discovery = discovery_factory()
    if not getattr(discovery, "available", True):
        raise ValueError(
            _("This device cannot look for others on the network. Use Receive vault and type the address instead.")
        )
    try:
        offers = find_devices(discovery, seconds, stop=stop, allow_loopback=allow_loopback)
    except OSError as exc:
        raise ValueError(
            _("This device cannot look for others on the network. Use Receive vault and type the address instead.")
        ) from exc
    if not offers:
        raise ValueError(no_device_found())
    problem: ValueError | None = None
    for peer in offers:
        try:
            return vault_sync.receive_vault(pairing, f"{peer.host}:{peer.port}")
        except ValueError as exc:
            problem = exc
    assert problem is not None
    raise problem
