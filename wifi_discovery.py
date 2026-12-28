"""Bonjour (DNS-SD) for Sync over Wi-Fi, through the system's own service.

The app opens no multicast socket and reads no network packets itself: it asks
the service the system already runs. macOS: mDNSResponder through dns_sd in
libSystem. Windows 10 and later: DnsServiceRegister and DnsServiceBrowse in
dnsapi.dll. Linux: Avahi over D-Bus, through Gio. Where none is there,
system_discovery() returns one whose start() raises OSError, and the settings
page says so. See "Why Bonjour" in docs/WIFI_SYNC.md.

Each device announces a random instance name of the type _localpassword._tcp,
its port, and a TXT record with "n" (the beacon nonce) and "t" (the beacon tag).
Join over Wi-Fi uses the type _lpjoin._tcp the same way, with a random "n" and an
empty tag. start() with port 0 only listens: it announces nothing.
"""

from __future__ import annotations

import ctypes
import secrets
import socket
import sys
import threading
from collections.abc import Callable

import wifi_sync_protocol as protocol
from wifi_sync import Discovery, Peer

SERVICE_TYPE = protocol.SERVICE_TYPE
JOIN_SERVICE_TYPE = protocol.JOIN_SERVICE_TYPE
Found = Callable[[Peer], None]
Lost = Callable[[str], None]


def instance_name() -> str:
    """A random name, so the announcement does not name the computer or its owner."""
    return "lp-" + secrets.token_hex(6)


def encode_txt(values: dict[str, str]) -> bytes:
    out = bytearray()
    for key, value in values.items():
        item = f"{key}={value}".encode("ascii")
        if len(item) > 255:
            raise ValueError("TXT item too long.")
        out += bytes([len(item)]) + item
    return bytes(out)


def decode_txt(raw: bytes) -> dict[str, str]:
    values: dict[str, str] = {}
    index = 0
    while index < len(raw):
        size = raw[index]
        item = raw[index + 1 : index + 1 + size]
        index += 1 + size
        key, sep, value = item.partition(b"=")
        if sep:
            values.setdefault(key.decode("ascii", "replace").lower(), value.decode("ascii", "replace"))
    return values


def peer_from(host: str, port: int, txt: dict[str, str]) -> Peer | None:
    """A Peer from an announcement, or None when it is not a Local Password beacon."""
    try:
        nonce, tag = bytes.fromhex(txt.get("n", "")), bytes.fromhex(txt.get("t", ""))
    except ValueError:
        return None
    if len(nonce) != protocol.BEACON_NONCE_BYTES or len(tag) != protocol.BEACON_TAG_BYTES:
        return None
    if not host or not 0 < port < 65536:
        return None
    return Peer(host, port, nonce, tag)


class Unavailable(Discovery):
    available = False

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def start(self, port, txt, found, lost) -> None:
        raise OSError(self.reason)

    def stop(self) -> None:
        pass


# macOS: dns_sd -------------------------------------------------------------------------

_K_ADD = 0x2
_PROTOCOL_IPV4 = 0x1
# macOS 15 and later answer this when the app may not use the local network (Privacy & Security).
POLICY_DENIED = -65570
# Announcements only this computer sees; used by the tests, which no one can answer the permission prompt for.
LOCAL_ONLY = 0xFFFFFFFF


class MacDiscovery(Discovery):
    """mDNSResponder through dns_sd, with its answers delivered on a serial dispatch queue (as in the iPhone app)."""

    def __init__(self, interface: int = 0, service_type: str = SERVICE_TYPE) -> None:
        self.interface = interface
        self.service_type = service_type
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        self.lib = lib
        vp, u32, i32, cp = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32, ctypes.c_char_p
        self.RegisterReply = ctypes.CFUNCTYPE(None, vp, u32, i32, cp, cp, cp, vp)
        self.BrowseReply = ctypes.CFUNCTYPE(None, vp, u32, u32, i32, cp, cp, cp, vp)
        self.ResolveReply = ctypes.CFUNCTYPE(
            None, vp, u32, u32, i32, cp, cp, ctypes.c_uint16, ctypes.c_uint16, ctypes.POINTER(ctypes.c_ubyte), vp
        )
        self.AddrReply = ctypes.CFUNCTYPE(None, vp, u32, u32, i32, cp, vp, u32, vp)
        self.Work = ctypes.CFUNCTYPE(None, vp)
        lib.DNSServiceRegister.argtypes = [
            ctypes.POINTER(vp),
            u32,
            u32,
            cp,
            cp,
            cp,
            cp,
            ctypes.c_uint16,
            ctypes.c_uint16,
            vp,
            self.RegisterReply,
            vp,
        ]
        lib.DNSServiceBrowse.argtypes = [ctypes.POINTER(vp), u32, u32, cp, cp, self.BrowseReply, vp]
        lib.DNSServiceResolve.argtypes = [ctypes.POINTER(vp), u32, u32, cp, cp, cp, self.ResolveReply, vp]
        lib.DNSServiceGetAddrInfo.argtypes = [ctypes.POINTER(vp), u32, u32, u32, cp, self.AddrReply, vp]
        lib.DNSServiceSetDispatchQueue.argtypes = [vp, vp]
        for name in (
            "DNSServiceRegister",
            "DNSServiceBrowse",
            "DNSServiceResolve",
            "DNSServiceGetAddrInfo",
            "DNSServiceSetDispatchQueue",
        ):
            getattr(lib, name).restype = i32
        lib.DNSServiceRefDeallocate.argtypes = [vp]
        lib.DNSServiceRefDeallocate.restype = None
        lib.dispatch_queue_create.argtypes = [cp, vp]
        lib.dispatch_queue_create.restype = vp
        lib.dispatch_sync_f.argtypes = [vp, vp, self.Work]
        lib.dispatch_sync_f.restype = None
        lib.dispatch_release.argtypes = [vp]
        lib.dispatch_release.restype = None
        self.queue: int | None = None
        self.refs: list[int] = []  # every live DNSServiceRef; touched only on the queue
        self.keep: list[object] = []  # callbacks and buffers that must outlive their calls
        self.names: dict[str, str] = {}  # instance name -> nonce hex
        self.errors: list[str] = []  # what mDNSResponder refused, for the status line and tests
        self.seen: set[str] = set()
        self.registered = False
        self.own = ""
        self.found: Found = lambda _peer: None
        self.lost: Lost = lambda _nonce: None
        self.stopped = False

    def _attach(self, ref: ctypes.c_void_p) -> bool:
        """Hand a new ref to the queue; False (and the ref freed) when that fails."""
        if self.lib.DNSServiceSetDispatchQueue(ref, self.queue) != 0:
            self.lib.DNSServiceRefDeallocate(ref)
            return False
        self.refs.append(ref.value or 0)
        return True

    def _free(self, ref: int) -> None:
        """Called on the queue, or under stop()'s dispatch_sync."""
        if ref in self.refs:
            self.refs.remove(ref)
            self.lib.DNSServiceRefDeallocate(ref)

    def start(self, port, txt, found, lost) -> None:
        self.found, self.lost = found, lost
        self.own = instance_name()
        self.stopped = False
        self.queue = self.lib.dispatch_queue_create(b"app.localpassword.wifi-bonjour", None)
        if not self.queue:
            raise OSError("No dispatch queue for Bonjour")
        browsed = self.BrowseReply(self._browsed)
        self.keep.append(browsed)
        if port:
            record = encode_txt(txt)
            buffer = ctypes.create_string_buffer(record, len(record))
            registered = self.RegisterReply(self._registered)
            self.keep += [buffer, registered]
            ref = ctypes.c_void_p()
            error = self.lib.DNSServiceRegister(
                ctypes.byref(ref),
                0,
                self.interface,
                self.own.encode(),
                self.service_type.encode(),
                None,
                None,
                socket.htons(port),
                len(record),
                ctypes.cast(buffer, ctypes.c_void_p),
                registered,
                None,
            )
            if error or not self._attach(ref):
                self.stop()
                raise OSError(f"DNSServiceRegister failed ({error})")
        browser = ctypes.c_void_p()
        error = self.lib.DNSServiceBrowse(
            ctypes.byref(browser), 0, self.interface, self.service_type.encode(), None, browsed, None
        )
        if error or not self._attach(browser):
            self.stop()
            raise OSError(f"DNSServiceBrowse failed ({error})")

    def _note(self, step: str, error: int) -> None:
        if error:
            self.errors.append(f"{step} {error}")

    @property
    def denied(self) -> bool:
        return any(entry.endswith(f" {POLICY_DENIED}") for entry in self.errors)

    def _registered(self, _ref, _flags, error, *_rest) -> None:
        self._note("register", error)
        self.registered = self.registered or not error

    def _browsed(self, _ref, flags, interface, error, name, regtype, domain, _context) -> None:
        self._note("browse", error)
        if error or not name or self.stopped:
            return
        text = name.decode("utf-8", "replace")
        self.seen.add(text)
        if text == self.own:
            return
        if not flags & _K_ADD:
            nonce = self.names.pop(text, "")
            if nonce:
                self.lost(nonce)
            return
        resolved = self.ResolveReply(lambda *args: self._resolved(text, *args))
        self.keep.append(resolved)
        ref = ctypes.c_void_p()
        if self.lib.DNSServiceResolve(ctypes.byref(ref), 0, interface, name, regtype, domain, resolved, None) == 0:
            self._attach(ref)

    def _resolved(self, name, ref, _flags, interface, error, _full, host, port, size, txt, _context) -> None:
        self._free(ref or 0)  # one answer is enough
        self._note("resolve", error)
        if error or not host or self.stopped:
            return
        values = decode_txt(ctypes.string_at(txt, size) if size else b"")
        port_number = socket.ntohs(port)
        if self.interface == LOCAL_ONLY:  # on this computer, so no address to look up
            peer = peer_from("127.0.0.1", port_number, values)
            if peer is not None:
                self.names[name] = peer.nonce.hex()
                self.found(peer)
            return

        def addressed(lookup, _flags, _interface, error, _host, address, _ttl, _context) -> None:
            self._free(lookup or 0)
            self._note("address", error)
            if error or not address or self.stopped:
                return
            raw = ctypes.string_at(address, 8)  # sockaddr_in: length, family, port, address
            if raw[1] != socket.AF_INET:
                return
            peer = peer_from(socket.inet_ntoa(raw[4:8]), port_number, values)
            if peer is not None:
                self.names[name] = peer.nonce.hex()
                self.found(peer)

        callback = self.AddrReply(addressed)
        self.keep.append(callback)
        lookup = ctypes.c_void_p()
        if (
            self.lib.DNSServiceGetAddrInfo(ctypes.byref(lookup), 0, interface, _PROTOCOL_IPV4, host, callback, None)
            == 0
        ):
            self._attach(lookup)

    def stop(self) -> None:
        if self.queue is None:
            return
        self.stopped = True

        def close(_context) -> None:
            for ref in list(self.refs):
                self._free(ref)

        work = self.Work(close)
        self.lib.dispatch_sync_f(self.queue, None, work)  # waits for any answer being handled
        self.lib.dispatch_release(self.queue)
        self.queue = None


# Windows: dnsapi.dll ---------------------------------------------------------------------

_DNS_REQUEST_PENDING = 9506
_DNS_TYPE_PTR = 12


class WindowsDiscovery(Discovery):
    """The DNS-SD functions of Windows 10 and later; Windows calls back on its own threads."""

    def __init__(self, service_type: str = SERVICE_TYPE) -> None:
        self.service_type = service_type
        dns = ctypes.WinDLL("dnsapi")  # type: ignore[attr-defined]
        functype = ctypes.WINFUNCTYPE  # type: ignore[attr-defined]
        self.dns = dns
        w, u16, u32, vp = ctypes.c_wchar_p, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_void_p

        class Instance(ctypes.Structure):
            _fields_ = [
                ("name", w),
                ("host", w),
                ("ip4", ctypes.POINTER(u32)),
                ("ip6", vp),
                ("port", u16),
                ("priority", u16),
                ("weight", u16),
                ("count", u32),
                ("keys", ctypes.POINTER(w)),
                ("values", ctypes.POINTER(w)),
                ("interface", u32),
            ]

        class Record(ctypes.Structure):
            _fields_ = [
                ("next", vp),
                ("name", w),
                ("type", u16),
                ("length", u16),
                ("flags", u32),
                ("ttl", u32),
                ("reserved", u32),
                ("host", w),
            ]

        self.Instance, self.Record = Instance, Record
        self.RegisterDone = functype(None, u32, vp, ctypes.POINTER(Instance))
        self.Browsed = functype(None, u32, vp, ctypes.POINTER(Record))
        self.Resolved = functype(None, u32, vp, ctypes.POINTER(Instance))

        class RegisterRequest(ctypes.Structure):
            _fields_ = [
                ("version", ctypes.c_ulong),
                ("interface", ctypes.c_ulong),
                ("instance", ctypes.POINTER(Instance)),
                ("callback", self.RegisterDone),
                ("context", vp),
                ("credentials", vp),
                ("unicast", ctypes.c_int),
            ]

        class BrowseRequest(ctypes.Structure):
            _fields_ = [
                ("version", ctypes.c_ulong),
                ("interface", ctypes.c_ulong),
                ("query", w),
                ("callback", self.Browsed),
                ("context", vp),
            ]

        class ResolveRequest(ctypes.Structure):
            _fields_ = [
                ("version", ctypes.c_ulong),
                ("interface", ctypes.c_ulong),
                ("query", w),
                ("callback", self.Resolved),
                ("context", vp),
            ]

        class Cancel(ctypes.Structure):
            _fields_ = [("reserved", vp)]

        self.RegisterRequest, self.BrowseRequest, self.ResolveRequest, self.Cancel = (
            RegisterRequest,
            BrowseRequest,
            ResolveRequest,
            Cancel,
        )
        dns.DnsServiceConstructInstance.argtypes = [
            w,
            w,
            ctypes.POINTER(u32),
            vp,
            u16,
            u16,
            u16,
            u32,
            ctypes.POINTER(w),
            ctypes.POINTER(w),
        ]
        dns.DnsServiceConstructInstance.restype = ctypes.POINTER(Instance)
        dns.DnsServiceFreeInstance.argtypes = [ctypes.POINTER(Instance)]
        dns.DnsServiceRegister.argtypes = [ctypes.POINTER(RegisterRequest), ctypes.POINTER(Cancel)]
        dns.DnsServiceRegister.restype = u32
        dns.DnsServiceDeRegister.argtypes = [ctypes.POINTER(RegisterRequest), ctypes.POINTER(Cancel)]
        dns.DnsServiceDeRegister.restype = u32
        dns.DnsServiceBrowse.argtypes = [ctypes.POINTER(BrowseRequest), ctypes.POINTER(Cancel)]
        dns.DnsServiceBrowse.restype = u32
        dns.DnsServiceBrowseCancel.argtypes = [ctypes.POINTER(Cancel)]
        dns.DnsServiceResolve.argtypes = [ctypes.POINTER(ResolveRequest), ctypes.POINTER(Cancel)]
        dns.DnsServiceResolve.restype = u32
        dns.DnsRecordListFree.argtypes = [ctypes.POINTER(Record), ctypes.c_int]
        # stop() only asks Windows to stop: it finishes later, on its own threads, and calls these
        # callbacks once more. The extra reference keeps them for as long as the process lives, even
        # while Python shuts down; a freed one would crash the app. It is a few kilobytes a start.
        self.keep: list[object] = []
        ctypes.pythonapi.Py_IncRef(ctypes.py_object(self.keep))
        self.lock = threading.Lock()
        self.names: dict[str, str] = {}
        self.own = ""
        self.found: Found = lambda _peer: None
        self.lost: Lost = lambda _nonce: None
        self.register: ctypes.Structure | None = None
        self.browse_cancel: ctypes.Structure | None = None
        self.stopped = False

    def start(self, port, txt, found, lost) -> None:
        self.found, self.lost = found, lost
        self.own = f"{instance_name()}.{self.service_type}.local"
        if port:
            self._register(port, txt)
        browsed = self.Browsed(self._browsed)
        browse = self.BrowseRequest(1, 0, f"{self.service_type}.local", browsed, None)
        cancel = self.Cancel()
        self.keep += [browsed, browse, cancel]
        status = self.dns.DnsServiceBrowse(ctypes.byref(browse), ctypes.byref(cancel))
        if status != _DNS_REQUEST_PENDING:
            self.stop()
            raise OSError(f"DnsServiceBrowse failed ({status})")
        self.browse_cancel = cancel

    def _register(self, port: int, txt: dict[str, str]) -> None:
        from vault_sync import lan_addresses

        keys = (ctypes.c_wchar_p * len(txt))(*txt.keys())
        values = (ctypes.c_wchar_p * len(txt))(*txt.values())
        addresses = lan_addresses()
        ip4 = ctypes.c_uint32(int.from_bytes(socket.inet_aton(addresses[0]), "little")) if addresses else None
        host = f"{socket.gethostname()}.local"
        instance = self.dns.DnsServiceConstructInstance(
            self.own, host, ctypes.byref(ip4) if ip4 is not None else None, None, port, 0, 0, len(txt), keys, values
        )
        if not instance:
            raise OSError("DnsServiceConstructInstance failed")
        done = self.RegisterDone(lambda *_args: None)
        request = self.RegisterRequest(1, 0, instance, done, None, None, 0)
        self.keep += [keys, values, ip4, done, request, instance]
        status = self.dns.DnsServiceRegister(ctypes.byref(request), None)
        if status != _DNS_REQUEST_PENDING:
            raise OSError(f"DnsServiceRegister failed ({status})")
        self.register = request

    def _browsed(self, status, _context, records) -> None:
        if status or not records:
            return
        try:
            pointer = records
            while pointer and not self.stopped:
                record = pointer.contents
                if record.type == _DNS_TYPE_PTR and record.host and record.host.lower() != self.own.lower():
                    if record.ttl == 0:
                        with self.lock:
                            nonce = self.names.pop(record.host.lower(), "")
                        if nonce:
                            self.lost(nonce)
                    else:
                        self._resolve(record.host)
                pointer = ctypes.cast(record.next, ctypes.POINTER(self.Record)) if record.next else None
        finally:
            self.dns.DnsRecordListFree(records, 1)

    def _resolve(self, name: str) -> None:
        if self.stopped:
            return

        def resolved(status, _context, instance) -> None:
            if status or not instance:
                return
            try:
                item = instance.contents
                if not item.ip4:
                    return
                host = socket.inet_ntoa(int(item.ip4.contents.value).to_bytes(4, "little"))
                txt = {(item.keys[i] or "").lower(): item.values[i] or "" for i in range(item.count)}
                peer = peer_from(host, int(item.port), txt)
            finally:
                self.dns.DnsServiceFreeInstance(instance)
            if peer is not None and not self.stopped:
                with self.lock:
                    self.names[name.lower()] = peer.nonce.hex()
                self.found(peer)

        callback = self.Resolved(resolved)
        request = self.ResolveRequest(1, 0, name, callback, None)
        cancel = self.Cancel()
        self.keep += [callback, request, cancel]
        self.dns.DnsServiceResolve(ctypes.byref(request), ctypes.byref(cancel))

    def stop(self) -> None:
        self.stopped = True
        if self.browse_cancel is not None:
            self.dns.DnsServiceBrowseCancel(ctypes.byref(self.browse_cancel))
            self.browse_cancel = None
        if self.register is not None:
            self.dns.DnsServiceDeRegister(ctypes.byref(self.register), None)
            self.register = None


# Linux: Avahi over D-Bus ----------------------------------------------------------------

_AVAHI = "org.freedesktop.Avahi"
_IF_UNSPEC = -1
_PROTO_INET = 0


class AvahiDiscovery(Discovery):
    """Avahi's D-Bus API. Its signals arrive on the GLib main loop of the thread that started it."""

    def __init__(self, service_type: str = SERVICE_TYPE) -> None:
        import gi

        self.service_type = service_type
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib

        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.group = ""
        self.browser = ""
        self.subscription = 0
        self.names: dict[str, str] = {}
        self.own = ""
        self.found: Found = lambda _peer: None
        self.lost: Lost = lambda _nonce: None

    def _call(self, path: str, interface: str, method: str, args, reply: str | None = None):
        GLib = self.GLib
        try:
            result = self.bus.call_sync(
                _AVAHI,
                path,
                interface,
                method,
                args,
                GLib.VariantType(reply) if reply else None,
                self.Gio.DBusCallFlags.NONE,
                5000,
                None,
            )
        except GLib.Error as exc:
            raise OSError(exc.message) from exc
        return result.unpack() if result is not None else ()

    def start(self, port, txt, found, lost) -> None:
        GLib = self.GLib
        self.found, self.lost = found, lost
        self.own = instance_name()
        self.subscription = self.bus.signal_subscribe(
            _AVAHI, f"{_AVAHI}.ServiceBrowser", None, None, None, self.Gio.DBusSignalFlags.NONE, self._signal
        )
        if port:
            (self.group,) = self._call("/", f"{_AVAHI}.Server", "EntryGroupNew", None, "(o)")
            record = [f"{key}={value}".encode("ascii") for key, value in txt.items()]
            self._call(
                self.group,
                f"{_AVAHI}.EntryGroup",
                "AddService",
                GLib.Variant(
                    "(iiussssqaay)",
                    (_IF_UNSPEC, _PROTO_INET, 0, self.own, self.service_type, "", "", port, record),
                ),
            )
            self._call(self.group, f"{_AVAHI}.EntryGroup", "Commit", None)
        (self.browser,) = self._call(
            "/",
            f"{_AVAHI}.Server",
            "ServiceBrowserNew",
            GLib.Variant("(iissu)", (_IF_UNSPEC, _PROTO_INET, self.service_type, "", 0)),
            "(o)",
        )

    def _signal(self, _bus, _sender, path, _interface, signal, params) -> None:
        if path != self.browser:
            return
        if signal not in ("ItemNew", "ItemRemove"):
            return
        interface, proto, name, regtype, domain, _flags = params.unpack()
        if name == self.own:
            return
        if signal == "ItemRemove":
            nonce = self.names.pop(name, "")
            if nonce:
                self.lost(nonce)
            return
        args = self.GLib.Variant("(iisssiu)", (interface, proto, name, regtype, domain, _PROTO_INET, 0))
        self.bus.call(
            _AVAHI,
            "/",
            f"{_AVAHI}.Server",
            "ResolveService",
            args,
            None,
            self.Gio.DBusCallFlags.NONE,
            5000,
            None,
            self._resolved,
            name,
        )

    def _resolved(self, bus, result, name) -> None:
        try:
            reply = bus.call_finish(result).unpack()
        except self.GLib.Error:
            return
        address, port, txt = reply[7], reply[8], reply[9]
        values = decode_txt(b"".join(bytes([len(bytes(item))]) + bytes(item) for item in txt))
        peer = peer_from(address, int(port), values)
        if peer is not None:
            self.names[name] = peer.nonce.hex()
            self.found(peer)

    def stop(self) -> None:
        for path, interface in ((self.browser, "ServiceBrowser"), (self.group, "EntryGroup")):
            if path:
                try:
                    self._call(path, f"{_AVAHI}.{interface}", "Free", None)
                except OSError:
                    pass
        self.browser = self.group = ""
        if self.subscription:
            self.bus.signal_unsubscribe(self.subscription)
            self.subscription = 0


def system_discovery(service_type: str = SERVICE_TYPE) -> Discovery:
    """The Bonjour service of this system, or one that says why there is none."""
    try:
        if sys.platform == "darwin":
            return MacDiscovery(service_type=service_type)
        if sys.platform == "win32":
            return WindowsDiscovery(service_type)
        return AvahiDiscovery(service_type)
    except (OSError, AttributeError, ImportError, ValueError) as exc:
        return Unavailable(str(exc))
    except Exception as exc:  # GLib.Error when the system bus is missing
        return Unavailable(str(exc))
