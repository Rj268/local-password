import Darwin
import Foundation

/// Sync over Wi-Fi: devices with the same vault swap their sync copies on the local network.
/// The protocol is in `WifiSyncProtocol`; this adds the network: a TCP listener on this
/// device's local network address, an announcement through a `WifiDiscovery` (Bonjour, in
/// `BonjourDiscovery`), and the exchange of device copies with a private folder in the app's
/// storage. That folder is then merged exactly like a sync folder (`FolderSync.sync`), by
/// the app. The same as wifi_sync.py and WifiSync.kt; see docs/WIFI_SYNC.md.
///
/// Only private and link-local addresses take part: a connection from or to any other
/// address is refused before a byte is read or sent. There is no server, no relay and no
/// internet address.
public enum WifiNetwork {
    public static let roundSeconds: Double = 30
    public static let readSeconds: Double = 15
    public static let sessionSeconds: Double = 120
    public static let maxSessions = 4

    /// True for addresses on the local network only: never an internet address. Only
    /// numeric addresses are read; a name is never looked up.
    public static func isLocal(_ address: String, allowLoopback: Bool = false) -> Bool {
        let text = String(address.split(separator: "%", maxSplits: 1).first ?? "")
        var v4 = in_addr()
        if inet_pton(AF_INET, text, &v4) == 1 {
            return isLocalV4(withUnsafeBytes(of: &v4) { Array($0) }, allowLoopback: allowLoopback)
        }
        var v6 = in6_addr()
        guard inet_pton(AF_INET6, text, &v6) == 1 else { return false }
        let bytes = withUnsafeBytes(of: &v6) { Array($0) }
        if bytes[0..<10].allSatisfy({ $0 == 0 }), bytes[10] == 0xff, bytes[11] == 0xff {
            return isLocalV4(Array(bytes[12..<16]), allowLoopback: allowLoopback)
        }
        return (bytes[0] == 0xfe && bytes[1] & 0xc0 == 0x80)
            || bytes[0] & 0xfe == 0xfc
            || (allowLoopback && bytes[0..<15].allSatisfy { $0 == 0 } && bytes[15] == 1)
    }

    private static func isLocalV4(_ b: [UInt8], allowLoopback: Bool) -> Bool {
        b[0] == 10 || (b[0] == 172 && (16...31).contains(b[1])) || (b[0] == 192 && b[1] == 168)
            || (b[0] == 169 && b[1] == 254) || (allowLoopback && b[0] == 127)
    }
}

/// Another device's announcement: where it listens, and its beacon.
public struct WifiPeer: Equatable {
    public let host: String
    public let port: UInt16
    public let nonce: [UInt8]
    public let tag: [UInt8]

    public init(host: String, port: UInt16, nonce: [UInt8], tag: [UInt8]) {
        self.host = host
        self.port = port
        self.nonce = nonce
        self.tag = tag
    }

    public var name: String { wifiHex(nonce) }
}

/// Announces this device and hears the others.
public protocol WifiDiscovery: AnyObject {
    /// Throws when the system service is not there.
    func start(port: UInt16, txt: [String: String], found: @escaping (WifiPeer) -> Void,
               lost: @escaping (String) -> Void) throws
    func stop()
    /// The system refused this app the local network (Settings > Privacy & Security > Local Network).
    var denied: Bool { get }
}

/// What the settings screen shows.
public struct WifiSyncStatus: Equatable {
    public enum Problem: Equatable { case none, noNetwork, noDiscovery, denied }

    public var running = false
    public var devices = 0
    public var lastSync: Date?
    public var problem = Problem.none
}

/// The device copies in the private folder, with their written stamps.
public final class WifiCopyStore {
    public let folder: URL
    public let device: String
    private let opened: OpenVault
    private let lock = NSLock()
    private var cache: [String: (stamp: Date, size: Int, held: HeldCopy, forgotten: [String: String])] = [:]
    private var forgottenValue: [String: String] = [:]
    private var closed = false

    /// Devices removed with Manage devices, from this device's own copy.
    public var forgotten: [String: String] {
        lock.lock()
        defer { lock.unlock() }
        return forgottenValue
    }

    public init(folder: URL, opened: OpenVault, device: String) {
        self.folder = folder
        self.opened = opened
        self.device = device
    }

    private var store: DirectorySyncStore { DirectorySyncStore(folder: folder) }

    /// Keeps no more copies. An exchange still running when sync stops then saves nothing.
    public func close() {
        lock.lock()
        closed = true
        lock.unlock()
    }

    /// Every readable copy here: this device's own and the other devices'.
    public func held() -> [HeldCopy] {
        var out: [HeldCopy] = []
        for name in store.names().sorted() where FolderSync.isDeviceFile(name) {
            let device = String(name.dropFirst("local-password-".count).dropLast(".lpsync".count))
            guard name == FolderSync.fileName(device) else { continue }
            let url = folder.appendingPathComponent(name)
            guard let values = try? url.resourceValues(forKeys: [.contentModificationDateKey, .fileSizeKey]),
                  let stamp = values.contentModificationDate, let size = values.fileSize else { continue }
            lock.lock()
            var cached = cache[device]
            lock.unlock()
            if cached == nil || cached?.stamp != stamp || cached?.size != size {
                guard let blob = read(device),
                      let copy = WifiSyncProtocol.acceptCopy(blob, opened: opened, device: device, current: nil) else { continue }
                let held = HeldCopy(device: device, written: copy.written, sha256: WifiSyncProtocol.sha256Hex(blob))
                cached = (stamp, size, held, copy.forgotten)
                lock.lock()
                cache[device] = cached
                lock.unlock()
            }
            guard let cached else { continue }
            if device == self.device {
                lock.lock()
                forgottenValue = cached.forgotten
                lock.unlock()
            }
            out.append(cached.held)
        }
        // A removed device's copy is not passed on, even before the next merge deletes it.
        return out.filter { !isForgotten($0.device, written: $0.written) }
    }

    public func isForgotten(_ device: String, written: String) -> Bool {
        guard device != self.device, let removed = forgotten[device] else { return false }
        return !Ordering.less(removed, written)
    }

    public func read(_ device: String) -> [UInt8]? {
        store.read(FolderSync.fileName(device), limit: WifiSyncProtocol.maxCopyBytes)
    }

    /// The bytes of a copy that was offered; empty when it changed or went since.
    public func offer(_ device: String, held: [HeldCopy]) -> [UInt8] {
        guard let blob = read(device), let expected = held.first(where: { $0.device == device }),
              WifiSyncProtocol.sha256Hex(blob) == expected.sha256 else { return [] }
        return blob
    }

    /// Keeps a received copy when it is this vault's, the device's and newer. Never this device's own.
    public func take(_ device: String, _ blob: [UInt8]) -> Bool {
        guard device != self.device, !blob.isEmpty else { return false }
        let current = held().first { $0.device == device }
        guard let copy = WifiSyncProtocol.acceptCopy(blob, opened: opened, device: device, current: current),
              !isForgotten(device, written: copy.written) else {
            return false
        }
        lock.lock()
        defer { lock.unlock() }
        guard !closed else { return false }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return (try? store.write(FolderSync.fileName(device), blob)) != nil
    }
}

/// One exchange with another device, in the order docs/WIFI_SYNC.md gives.
enum WifiSession {
    struct Closed: Error {}

    /// Returns how many new copies were kept. Nothing half-received is kept, since each
    /// copy is checked on its own.
    static func run(_ connection: Connection, initiator: Bool, key: [UInt8], store: WifiCopyStore) throws -> Int {
        let deadline = Date().addingTimeInterval(WifiNetwork.sessionSeconds)
        func readExact(_ count: Int) throws -> [UInt8] {
            guard Date() < deadline, let bytes = connection.read(count) else { throw Closed() }
            return bytes
        }
        func send(_ bytes: [UInt8]) throws {
            guard Date() < deadline else { throw Closed() }
            try connection.write(bytes)
        }
        func sendHandshake(_ message: [UInt8]) throws {
            try send([UInt8(message.count >> 8), UInt8(message.count & 0xff)] + message)
        }
        func readHandshake() throws -> [UInt8] {
            let size = try readExact(2)
            return try readExact(Int(size[0]) << 8 | Int(size[1]))
        }

        let handshake = try WifiSyncProtocol.Handshake(initiator: initiator, psk: key)
        if initiator {
            try sendHandshake(try handshake.writeMessage())
            _ = try handshake.readMessage(try readHandshake())
        } else {
            _ = try handshake.readMessage(try readHandshake())
            try sendHandshake(try handshake.writeMessage())
        }
        let link = try handshake.transport()

        func expect(_ kind: Int) throws -> [UInt8] {
            let record = try link.openRecord(readExact)
            guard record.kind == kind else { throw WifiSyncProtocolError("The other device sent records out of order.") }
            return record.body
        }
        func receiveCopies(_ wanted: [String]) throws -> Int {
            var kept = 0
            for device in wanted {
                let blob = try expect(WifiSyncProtocol.recordCopy)
                if store.take(device, blob) { kept += 1 }
            }
            _ = try expect(WifiSyncProtocol.recordDone)
            return kept
        }
        func sendCopies(_ devices: [String], held: [HeldCopy]) throws {
            for device in devices {
                try send(try link.sealRecord(kind: WifiSyncProtocol.recordCopy, body: store.offer(device, held: held)))
            }
            try send(try link.sealRecord(kind: WifiSyncProtocol.recordDone, body: []))
        }

        let mine = store.held()
        // Removed devices' old copies are not asked for. A newer copy brings the device back.
        func listed(_ theirs: [HeldCopy]) -> [HeldCopy] {
            theirs.filter { !store.isForgotten($0.device, written: $0.written) }
        }
        if initiator {
            try send(try link.sealRecord(kind: WifiSyncProtocol.recordInventory,
                                         body: try WifiSyncProtocol.encodeInventory(mine)))
            let theirs = try WifiSyncProtocol.decodeInventory(try expect(WifiSyncProtocol.recordInventory))
            let asked = try WifiSyncProtocol.decodeWant(try expect(WifiSyncProtocol.recordWant), offered: mine)
            let wanted = WifiSyncProtocol.wanted(mine: mine, theirs: listed(theirs), ownDevice: store.device)
            try send(try link.sealRecord(kind: WifiSyncProtocol.recordWant, body: try WifiSyncProtocol.encodeWant(wanted)))
            try sendCopies(asked, held: mine)
            return try receiveCopies(wanted)
        }
        // The responder sends nothing until the initiator's first record has opened.
        let theirs = try WifiSyncProtocol.decodeInventory(try expect(WifiSyncProtocol.recordInventory))
        let wanted = WifiSyncProtocol.wanted(mine: mine, theirs: listed(theirs), ownDevice: store.device)
        try send(try link.sealRecord(kind: WifiSyncProtocol.recordInventory,
                                     body: try WifiSyncProtocol.encodeInventory(mine)))
        try send(try link.sealRecord(kind: WifiSyncProtocol.recordWant, body: try WifiSyncProtocol.encodeWant(wanted)))
        let asked = try WifiSyncProtocol.decodeWant(try expect(WifiSyncProtocol.recordWant), offered: mine)
        let kept = try receiveCopies(wanted)
        try sendCopies(asked, held: mine)
        return kept
    }
}

/// Sync over Wi-Fi while the app is open and the vault unlocked.
public final class WifiSync {
    public let store: WifiCopyStore
    private let discovery: WifiDiscovery
    private let received: (Int) -> Void
    private let loopback: Bool
    private var host: String?
    private let nonce = WifiSyncProtocol.newBeaconNonce()
    private let lock = NSLock()
    private var keyBytes: [UInt8]
    private var peers: [String: WifiPeer] = [:]
    private var syncedWith: [String: Date] = [:]
    private var busy: Set<String> = []
    private var sessions = 0
    private var stopped = false
    private var listener: Listener?
    private var problem = WifiSyncStatus.Problem.none
    private let wake = DispatchSemaphore(value: 0)
    public private(set) var port: UInt16 = 0

    /// `host` is for tests on this computer (127.0.0.1); the app uses the Wi-Fi address.
    public init(folder: URL, opened: OpenVault, device: String, discovery: WifiDiscovery, host: String? = nil,
                received: @escaping (Int) -> Void = { _ in }) throws {
        store = WifiCopyStore(folder: folder, opened: opened, device: device)
        keyBytes = try WifiSyncProtocol.syncKey(opened)
        self.discovery = discovery
        self.received = received
        self.host = host
        loopback = host.map { WifiNetwork.isLocal($0, allowLoopback: true) && !WifiNetwork.isLocal($0) } ?? false
    }

    /// The key it runs with: a changed passphrase means a restart.
    public var key: [UInt8] {
        lock.lock()
        defer { lock.unlock() }
        return keyBytes
    }

    public func start() {
        try? FileManager.default.createDirectory(at: store.folder, withIntermediateDirectories: true)
        guard let address = host ?? VaultTransfer.lanAddresses().first,
              WifiNetwork.isLocal(address, allowLoopback: loopback),
              let opened = try? Listener(host: address) else {
            setProblem(.noNetwork)
            return
        }
        host = address
        lock.lock()
        listener = opened
        port = opened.port
        let key = keyBytes
        lock.unlock()
        let txt = ["n": wifiHex(nonce), "t": wifiHex(WifiSyncProtocol.beaconTag(key: key, nonce: nonce))]
        do {
            try discovery.start(port: opened.port, txt: txt, found: { [weak self] in self?.found($0) },
                                lost: { [weak self] in self?.lost($0) })
        } catch {
            setProblem(.noDiscovery)
        }
        Thread.detachNewThread { [self] in acceptLoop(opened) }
        Thread.detachNewThread { [self] in roundLoop() }
    }

    public func stop() {
        lock.lock()
        stopped = true
        let open = listener
        listener = nil
        for index in keyBytes.indices { keyBytes[index] = 0 }
        lock.unlock()
        store.close()
        wake.signal()
        discovery.stop()
        open?.close()
    }

    /// Runs a round now, after a change here.
    public func poke() {
        wake.signal()
    }

    public func status() -> WifiSyncStatus {
        lock.lock()
        defer { lock.unlock() }
        let recent = syncedWith.values.filter { Date().timeIntervalSince($0) < 10 * 60 }
        return WifiSyncStatus(running: listener != nil && !stopped, devices: recent.count,
                              lastSync: syncedWith.values.max(), problem: discovery.denied ? .denied : problem)
    }

    private func setProblem(_ value: WifiSyncStatus.Problem) {
        lock.lock()
        problem = value
        lock.unlock()
    }

    private var isStopped: Bool {
        lock.lock()
        defer { lock.unlock() }
        return stopped
    }

    private func found(_ peer: WifiPeer) {
        let key = self.key
        guard !isStopped, peer.nonce != nonce, WifiNetwork.isLocal(peer.host, allowLoopback: loopback),
              WifiSyncProtocol.beaconMatches(key: key, nonce: peer.nonce, tag: peer.tag) else { return }
        lock.lock()
        peers[peer.name] = peer
        lock.unlock()
        if WifiSyncProtocol.initiates(own: nonce, peer: peer.nonce) { wake.signal() }
    }

    private func lost(_ name: String) {
        lock.lock()
        peers[name] = nil
        lock.unlock()
    }

    private func acceptLoop(_ listener: Listener) {
        while !isStopped {
            guard let accepted = listener.acceptPeer(timeoutMs: 500) else { continue }
            let (connection, address) = accepted
            lock.lock()
            let allowed = sessions < WifiNetwork.maxSessions && WifiNetwork.isLocal(address, allowLoopback: loopback)
            if allowed { sessions += 1 }
            lock.unlock()
            guard allowed else {
                connection.close()
                continue
            }
            Thread.detachNewThread { [self] in
                session(connection, initiator: false, address: address)
                lock.lock()
                sessions -= 1
                lock.unlock()
            }
        }
    }

    private func roundLoop() {
        while !isStopped {
            let poked = wake.wait(timeout: .now() + WifiNetwork.roundSeconds) == .success
            while wake.wait(timeout: .now()) == .success {}
            if isStopped { return }
            lock.lock()
            let known = Array(peers.values)
            lock.unlock()
            for peer in known where poked || WifiSyncProtocol.initiates(own: nonce, peer: peer.nonce) {
                // On a timer only the device whose nonce sorts first connects; after a
                // change here, connect anyway so the change goes out at once.
                connect(peer)
            }
        }
    }

    private func connect(_ peer: WifiPeer) {
        lock.lock()
        let free = busy.insert(peer.name).inserted
        lock.unlock()
        guard free else { return }
        defer {
            lock.lock()
            busy.remove(peer.name)
            lock.unlock()
        }
        guard let connection = try? Connection.connect(host: peer.host, port: peer.port,
                                                       timeout: WifiNetwork.readSeconds,
                                                       readTimeout: WifiNetwork.readSeconds) else { return }
        session(connection, initiator: true, address: peer.host)
    }

    private func session(_ connection: Connection, initiator: Bool, address: String) {
        defer { connection.close() }
        let key = self.key
        guard !isStopped, key.contains(where: { $0 != 0 }) else { return }
        // A failed exchange (a stranger, a dropped connection, a damaged list) keeps nothing.
        guard let kept = try? WifiSession.run(connection, initiator: initiator, key: key, store: store) else { return }
        lock.lock()
        syncedWith[address] = Date()
        lock.unlock()
        if kept > 0 { received(kept) }
    }
}

func wifiHex(_ bytes: [UInt8]) -> String {
    bytes.map { String(format: "%02x", $0) }.joined()
}
