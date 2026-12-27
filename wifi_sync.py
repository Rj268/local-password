"""Sync over Wi-Fi: devices with the same vault swap their sync copies on the local network.

The protocol is in wifi_sync_protocol.py; this module adds the network: a TCP
listener on this computer's local network address, the announcement through the
system's Bonjour service (wifi_discovery.py), and the exchange of device copies
with a private folder in this computer's app data. That folder is then merged
exactly like a sync folder (folder_sync.plan_sync), by the caller.

Only private and link-local addresses take part: a connection from or to any
other address is refused before a byte is read or sent. There is no server, no
relay and no internet address. See docs/WIFI_SYNC.md.
"""

from __future__ import annotations

import ipaddress
import os
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import folder_sync
import wifi_sync_protocol as protocol
from vault_store import file_sealed_with
from vault_sync import lan_addresses

# A round with every known device every 30 seconds, and straight after a change.
ROUND_SECONDS = 30
READ_SECONDS = 15
SESSION_SECONDS = 120
MAX_SESSIONS = 4
_LOCAL_NETWORKS = tuple(
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fe80::/10", "fc00::/7")
)
_LOOPBACK = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))


def is_local_address(address: str, *, allow_loopback: bool = False) -> bool:
    """True for addresses on the local network only: never an internet address."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    networks = _LOCAL_NETWORKS + (_LOOPBACK if allow_loopback else ())
    return any(ip in net for net in networks)


def wifi_folder() -> Path:
    """The private folder that holds this device's copy and the copies it has seen."""
    return folder_sync.settings_path().with_name("wifi-sync")


def clear_wifi_folder() -> None:
    """Delete every device's encrypted copy that Sync over Wi-Fi keeps on this computer."""
    folder = wifi_folder()
    if folder.is_symlink() or not folder.is_dir():
        return
    for copy in folder.iterdir():
        if copy.is_file() and not copy.is_symlink():
            copy.unlink()


def drop_other_key_copies(material) -> bool:
    """Delete the copies in the private folder that this vault's key did not seal.

    They are from before a passphrase change: the old passphrase still opens them, and
    this vault can no longer read them. Each device keeps its own vault and sends its copy
    again once it uses the new passphrase. Returns False when one could not be deleted.
    """
    folder = wifi_folder()
    if not material.recovery_wrap or folder.is_symlink() or not folder.is_dir():
        return True
    clean = True
    try:
        for copy in folder.iterdir():
            if not copy.is_file() or copy.is_symlink():
                continue
            ours = file_sealed_with(copy, material)
            if ours is None:
                clean = False
            elif not ours:
                try:
                    copy.unlink()
                except OSError:
                    clean = False
    except OSError:
        return False
    return clean


@dataclass(frozen=True)
class Peer:
    """Another device's announcement: where it listens, and its beacon."""

    host: str
    port: int
    nonce: bytes
    tag: bytes


@dataclass
class _Cached:
    stamp: tuple[int, int]
    held: protocol.Held
    forgotten: dict[str, str]


class CopyStore:
    """The device copies in the private folder, with their written stamps."""

    def __init__(self, folder: Path, material, device: str) -> None:
        self.folder = folder
        self.material = material
        self.device = device
        self._cache: dict[str, _Cached] = {}
        # Devices removed with Manage devices, from this device's own copy.
        self.forgotten: dict[str, str] = {}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._closed = False

    def close(self) -> None:
        """Keep no more copies. An exchange still running when sync stops then saves nothing."""
        with self._write_lock:
            self._closed = True

    def _path(self, device: str) -> Path:
        return self.folder / folder_sync.file_name(device)

    def held(self) -> list[protocol.Held]:
        """Every readable copy here: this device's own and the other devices'."""
        out = []
        try:
            names = sorted(os.listdir(self.folder))
        except OSError:
            return []
        for name in names:
            match = folder_sync.FILE_PATTERN.match(name)
            if not match or name != folder_sync.file_name(match.group(1)):
                continue
            device = match.group(1)
            path = self.folder / name
            try:
                info = path.stat()
            except OSError:
                continue
            stamp = (info.st_mtime_ns, info.st_size)
            with self._lock:
                cached = self._cache.get(device)
            if cached is None or cached.stamp != stamp:
                blob = self.read(device)
                copy = None if blob is None else protocol.accept_copy(blob, self.material, device, None)
                if copy is None or blob is None:
                    continue
                cached = _Cached(stamp, protocol.Held(device, copy.written, protocol.sha256_hex(blob)), copy.forgotten)
                with self._lock:
                    self._cache[device] = cached
            if device == self.device:
                self.forgotten = dict(cached.forgotten)
            out.append(cached.held)
        # A removed device's copy is not passed on, even before the next merge deletes it.
        return [held for held in out if not self.is_forgotten(held.device, held.written)]

    def is_forgotten(self, device: str, written: str) -> bool:
        when = self.forgotten.get(device)
        return device != self.device and when is not None and written <= when

    def read(self, device: str) -> bytes | None:
        try:
            with open(self._path(device), "rb") as handle:
                blob = handle.read(protocol.MAX_COPY_BYTES + 1)
        except OSError:
            return None
        return blob if len(blob) <= protocol.MAX_COPY_BYTES else None

    def offer(self, device: str, held: list[protocol.Held]) -> bytes:
        """The bytes of a copy that was offered; empty when it changed or went since."""
        blob = self.read(device)
        expected = next((copy for copy in held if copy.device == device), None)
        if blob is None or expected is None or protocol.sha256_hex(blob) != expected.sha256:
            return b""
        return blob

    def take(self, device: str, blob: bytes) -> bool:
        """Keep a received copy when it is this vault's, the device's and newer. Never this device's own."""
        if device == self.device or not blob:
            return False
        current = next((copy for copy in self.held() if copy.device == device), None)
        copy = protocol.accept_copy(blob, self.material, device, current)
        if copy is None or self.is_forgotten(device, copy.written):
            return False
        with self._write_lock:
            if self._closed:
                return False
            self.folder.mkdir(parents=True, exist_ok=True)
            folder_sync._write_atomic(self._path(device), blob)
        return True


class _Connection:
    def __init__(self, sock: socket.socket, deadline: float) -> None:
        self.sock = sock
        self.deadline = deadline

    def read_exact(self, size: int) -> bytes:
        buffer = bytearray()
        while len(buffer) < size:
            left = self.deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            self.sock.settimeout(min(READ_SECONDS, left))
            chunk = self.sock.recv(min(size - len(buffer), 1 << 16))
            if not chunk:
                raise EOFError
            buffer.extend(chunk)
        return bytes(buffer)

    def send(self, data: bytes) -> None:
        self.sock.settimeout(max(0.1, min(READ_SECONDS, self.deadline - time.monotonic())))
        self.sock.sendall(data)

    def send_handshake(self, message: bytes) -> None:
        self.send(len(message).to_bytes(2, "big") + message)

    def read_handshake(self) -> bytes:
        size = int.from_bytes(self.read_exact(2), "big")
        return self.read_exact(size)


def run_session(sock: socket.socket, initiator: bool, key: bytes, store: CopyStore) -> int:
    """One exchange with another device. Returns how many new copies were kept.

    Raises ProtocolError, OSError, EOFError or TimeoutError when the exchange
    fails; nothing half-received is kept, since each copy is checked on its own.
    """
    conn = _Connection(sock, time.monotonic() + SESSION_SECONDS)
    handshake = protocol.Handshake(initiator, key)
    if initiator:
        conn.send_handshake(handshake.write_message())
        handshake.read_message(conn.read_handshake())
    else:
        handshake.read_message(conn.read_handshake())
        conn.send_handshake(handshake.write_message())
    link = handshake.transport()

    def expect(kind: int) -> bytes:
        got, body = link.open_record(conn.read_exact)
        if got != kind:
            raise protocol.ProtocolError("The other device sent records out of order.")
        return body

    def receive_copies(wanted: list[str]) -> int:
        kept = 0
        for device in wanted:
            if store.take(device, expect(protocol.RECORD_COPY)):
                kept += 1
        expect(protocol.RECORD_DONE)
        return kept

    def send_copies(devices: list[str], held: list[protocol.Held]) -> None:
        for device in devices:
            conn.send(link.seal_record(protocol.RECORD_COPY, store.offer(device, held)))
        conn.send(link.seal_record(protocol.RECORD_DONE, b""))

    mine = store.held()

    def listed(theirs: list[protocol.Held]) -> list[protocol.Held]:
        # Removed devices' old copies are not asked for. A newer copy brings the device back.
        return [copy for copy in theirs if not store.is_forgotten(copy.device, copy.written)]

    if initiator:
        conn.send(link.seal_record(protocol.RECORD_INVENTORY, protocol.encode_inventory(mine)))
        theirs = protocol.decode_inventory(expect(protocol.RECORD_INVENTORY))
        asked = protocol.decode_want(expect(protocol.RECORD_WANT), mine)
        wanted = protocol.wanted(mine, listed(theirs), store.device)
        conn.send(link.seal_record(protocol.RECORD_WANT, protocol.encode_want(wanted)))
        send_copies(asked, mine)
        return receive_copies(wanted)
    # The responder sends nothing until the initiator's first record has opened.
    theirs = protocol.decode_inventory(expect(protocol.RECORD_INVENTORY))
    wanted = protocol.wanted(mine, listed(theirs), store.device)
    conn.send(link.seal_record(protocol.RECORD_INVENTORY, protocol.encode_inventory(mine)))
    conn.send(link.seal_record(protocol.RECORD_WANT, protocol.encode_want(wanted)))
    asked = protocol.decode_want(expect(protocol.RECORD_WANT), mine)
    kept = receive_copies(wanted)
    send_copies(asked, mine)
    return kept


class Discovery:
    """Announce this device and hear the others. wifi_discovery.py has the real ones."""

    available = True

    def start(self, port: int, txt: dict[str, str], found: Callable[[Peer], None], lost: Callable[[str], None]) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError


@dataclass(frozen=True)
class Status:
    """What the settings page shows."""

    running: bool = False
    devices: int = 0
    last_sync: float = 0.0
    problem: str = ""


class WifiSync:
    """Sync over Wi-Fi while the vault is unlocked. start() needs the unlocked vault's key."""

    def __init__(
        self,
        folder: Path,
        material,
        device: str,
        discovery: Discovery,
        *,
        received: Callable[[int], None] | None = None,
        host: str | None = None,
    ) -> None:
        self.store = CopyStore(folder, material, device)
        self.key = protocol.sync_key_for(material)
        self.discovery = discovery
        self.received = received or (lambda _count: None)
        self.loopback = host is not None and is_local_address(host, allow_loopback=True) and not is_local_address(host)
        self.host = host
        self.nonce = protocol.new_beacon_nonce()
        self.port = 0
        self.peers: dict[str, Peer] = {}
        self.synced_with: dict[str, float] = {}
        self.problem = ""
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._busy: set[str] = set()
        self._sessions = threading.BoundedSemaphore(MAX_SESSIONS)
        self._server: socket.socket | None = None
        self._threads: list[threading.Thread] = []

    # Lifecycle

    def start(self) -> None:
        self.store.folder.mkdir(parents=True, exist_ok=True)
        if self.host is None:
            addresses = lan_addresses()
            if not addresses:
                self.problem = "no-network"
                return
            self.host = addresses[0]
        if not is_local_address(self.host, allow_loopback=self.loopback):
            self.problem = "no-network"
            return
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            server.bind((self.host, 0))
            server.listen(8)
        except OSError:
            server.close()
            self.problem = "no-network"
            return
        self._server = server
        self.port = int(server.getsockname()[1])
        txt = {"n": self.nonce.hex(), "t": protocol.beacon_tag(self.key, self.nonce).hex()}
        try:
            self.discovery.start(self.port, txt, self._found, self._lost)
        except OSError:
            self.problem = "no-discovery"
        for target, name in ((self._accept_loop, "wifi-sync-accept"), (self._round_loop, "wifi-sync-rounds")):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self.store.close()
        try:
            self.discovery.stop()
        except OSError:
            pass
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
        self.key = b""

    def poke(self) -> None:
        """Run a round now, after a change here."""
        self._wake.set()

    def status(self) -> Status:
        recent = [when for when in self.synced_with.values() if time.time() - when < 10 * 60]
        return Status(
            running=self._server is not None and not self._stop.is_set(),
            devices=len(recent),
            last_sync=max(self.synced_with.values(), default=0.0),
            problem="denied" if getattr(self.discovery, "denied", False) else self.problem,
        )

    # Discovery

    def _found(self, peer: Peer) -> None:
        if peer.nonce == self.nonce or not is_local_address(peer.host, allow_loopback=self.loopback):
            return
        if not protocol.beacon_matches(self.key, peer.nonce, peer.tag):
            return  # Another vault, or someone else's device.
        with self._lock:
            self.peers[peer.nonce.hex()] = peer
        if protocol.initiates(self.nonce, peer.nonce):
            self._wake.set()

    def _lost(self, nonce_hex: str) -> None:
        with self._lock:
            self.peers.pop(nonce_hex, None)

    # Network

    def _accept_loop(self) -> None:
        server = self._server
        assert server is not None
        while not self._stop.is_set():
            try:
                sock, address = server.accept()
            except ConnectionError:
                continue  # That device left before it was answered.
            except OSError:
                return
            if not is_local_address(address[0], allow_loopback=self.loopback) or not self._sessions.acquire(
                blocking=False
            ):
                sock.close()
                continue
            threading.Thread(target=self._serve, args=(sock, address[0]), name="wifi-sync-serve", daemon=True).start()

    def _serve(self, sock: socket.socket, address: str) -> None:
        try:
            self._session(sock, initiator=False, address=address)
        finally:
            self._sessions.release()

    def _round_loop(self) -> None:
        while not self._stop.is_set():
            poked = self._wake.wait(ROUND_SECONDS)
            self._wake.clear()
            if self._stop.is_set():
                return
            with self._lock:
                peers = list(self.peers.values())
            for peer in peers:
                # On a timer only the device whose nonce sorts first connects; after a
                # change here, connect anyway so the change goes out at once.
                if poked or protocol.initiates(self.nonce, peer.nonce):
                    self._connect(peer)

    def _connect(self, peer: Peer) -> None:
        name = peer.nonce.hex()
        with self._lock:
            if name in self._busy:
                return
            self._busy.add(name)
        try:
            sock = socket.create_connection(
                (peer.host, peer.port), timeout=READ_SECONDS, source_address=(self.host or "", 0)
            )
        except OSError:
            with self._lock:
                self._busy.discard(name)
            return
        try:
            self._session(sock, initiator=True, address=peer.host)
        finally:
            with self._lock:
                self._busy.discard(name)

    def _session(self, sock: socket.socket, *, initiator: bool, address: str) -> None:
        key = self.key
        if not key:
            sock.close()
            return
        try:
            kept = run_session(sock, initiator, key, self.store)
        except (protocol.ProtocolError, OSError, EOFError, TimeoutError, ValueError):
            return
        finally:
            try:
                sock.close()
            except OSError:
                pass
        with self._lock:
            self.synced_with[address] = time.time()
        if kept:
            self.received(kept)
