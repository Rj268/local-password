import Darwin
import Foundation

/// Sends the encrypted vault to another device on the same network, or receives one: the
/// same exchange as VaultSync.kt and vault_sync.py. The pairing code turns into a shared key
/// with CPace (`TransferPake`) and never crosses the network; each connection allows one guess
/// at it, and three wrong guesses stop the offer. The passphrase is not part of the exchange.
///
/// The other apps find offers by a UDP broadcast. iOS lets an app send and hear broadcasts
/// only with an entitlement Apple grants on request, so on iPhone the person types the
/// address the other device shows. The iPhone still sends the beacon; where iOS refuses
/// it, nothing else changes.
public enum VaultTransfer {
    public static let codeLength = 6
    /// About 6,000 logins with full notes and history.
    public static let maxVaultBytes = 16 * 1024 * 1024
    public static let maxWrongCodes = 3
    public static let udpPort: UInt16 = 39221
    static let offerSeconds: TimeInterval = 120
    private static let ok = Array("OK".utf8)
    private static let no = Array("NO".utf8)
    private static let beaconMagic = Array("LPS1".utf8)

    public static func newPairingCode() -> String {
        String((0..<codeLength).map { _ in Character(String(Int.random(in: 0...9))) })
    }

    public static func normalizeCode(_ code: String) throws -> String {
        let digits = code.filter { $0.isASCII && $0.isNumber }
        guard digits.count == codeLength else { throw VaultError.invalid("The pairing code is 6 digits.") }
        return digits
    }

    /// This device's address on the Wi-Fi network, if it has one.
    public static func lanAddresses() -> [String] {
        var list: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&list) == 0, let first = list else { return [] }
        defer { freeifaddrs(list) }
        var found: [(name: String, address: String)] = []
        for pointer in sequence(first: first, next: { $0.pointee.ifa_next }) {
            let entry = pointer.pointee
            guard let address = entry.ifa_addr, address.pointee.sa_family == UInt8(AF_INET),
                  (entry.ifa_flags & UInt32(IFF_UP)) != 0, (entry.ifa_flags & UInt32(IFF_LOOPBACK)) == 0 else { continue }
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            guard getnameinfo(address, socklen_t(address.pointee.sa_len), &host, socklen_t(host.count), nil, 0,
                              NI_NUMERICHOST) == 0 else { continue }
            let text = String(cString: host)
            if text.hasPrefix("169.254.") { continue }
            found.append((String(cString: entry.ifa_name), text))
        }
        // Wi-Fi (en0) first.
        return found.sorted { ($0.name == "en0" ? 0 : 1) < ($1.name == "en0" ? 0 : 1) }.map(\.address)
    }

    // MARK: Sending

    /// One offer of the vault, open for two minutes or until it is sent.
    public final class Offer {
        public let code: String
        public let addresses: [String]
        private let payload: [UInt8]
        private let host: String
        private let lock = NSLock()
        private var stopped = false
        private var listener: Listener?
        private var portValue: UInt16 = 0
        private var sentValue = false
        private var wrongValue = 0
        private var failureValue: VaultError?
        private var expiredValue = false

        /// How long the offer lasts; tests shorten it. Set before start().
        public var seconds: TimeInterval = offerSeconds

        /// `host` limits the offer to one address; by default it uses the Wi-Fi address,
        /// or every address on a network without one.
        public init(payload: [UInt8], code: String? = nil, host: String? = nil) throws {
            guard payload.count >= 3, Array(payload.prefix(3)) == Array("LPV".utf8) else {
                throw VaultError.invalid("The vault file is damaged.")
            }
            guard payload.count <= maxVaultBytes else {
                throw VaultError.invalid("This vault is larger than 16 MB, too large to send over the network. Export the vault file and copy it to the other device instead.")
            }
            self.payload = payload
            self.code = try code.map(normalizeCode) ?? newPairingCode()
            addresses = lanAddresses()
            self.host = host ?? addresses.first ?? "0.0.0.0"
        }

        public var port: UInt16 { lock.withLock { portValue } }
        public var sent: Bool { lock.withLock { sentValue } }
        public var wrongCodes: Int { lock.withLock { wrongValue } }
        public var failure: VaultError? { lock.withLock { failureValue } }
        public var isOpen: Bool { lock.withLock { !stopped && !sentValue && failureValue == nil } }
        /// True when the two minutes ran out: the port is closed and the code no longer works.
        public var expired: Bool { lock.withLock { expiredValue } }

        /// Where the other device connects, such as 192.168.1.20:51234.
        public var whereToConnect: String {
            let port = self.port
            return (addresses.isEmpty ? [host] : addresses).map { "\($0):\(port)" }.joined(separator: ", ")
        }

        public func start() throws {
            do {
                let listener = try Listener(host: host)
                lock.withLock {
                    self.listener = listener
                    portValue = listener.port
                }
                let thread = Thread { [weak self] in self?.serve(listener) }
                thread.name = "vault-offer"
                thread.start()
            } catch {
                throw VaultError.invalid("Could not offer the vault on this network.")
            }
        }

        public func stop() {
            lock.withLock { stopped = true }
        }

        private func serve(_ listener: Listener) {
            defer { listener.close() }
            let beacon = Beacon(host: host, port: listener.port)
            defer { beacon.close() }
            let deadline = Date().addingTimeInterval(seconds)
            var nextBeacon = Date.distantPast
            while isOpen, Date() < deadline {
                if Date() >= nextBeacon {
                    beacon.send()
                    nextBeacon = Date().addingTimeInterval(0.4)
                }
                guard let connection = listener.accept(timeoutMs: 200) else { continue }
                handle(connection)
                connection.closePolitely()
            }
            lock.withLock {
                if !stopped && !sentValue && failureValue == nil && Date() >= deadline {
                    // The code dies with the listening port: a new offer gets a new code.
                    expiredValue = true
                    failureValue = .invalid("The offer timed out after two minutes, so its code no longer works and nothing was sent. Start a new one to get a new code.")
                }
                stopped = true
            }
        }

        private func wrongCode() {
            lock.withLock {
                wrongValue += 1
                if wrongValue >= maxWrongCodes {
                    failureValue = .invalid("Too many wrong pairing codes, so the offer stopped. Nothing was sent. Start a new offer to try again.")
                }
            }
        }

        private func handle(_ connection: Connection) {
            // Anything but version 2 is refused without counting as a guess.
            guard connection.read(4) == TransferPake.magicV2,
                  let hello = connection.read(TransferPake.sidBytes + TransferPake.pointBytes) else {
                try? connection.write(no)
                return
            }
            let sid = Array(hello.prefix(TransferPake.sidBytes))
            let receiverPoint = Array(hello.suffix(TransferPake.pointBytes))
            let scalar = Vault.randomBytes(32)
            let senderPoint = TransferPake.x25519(scalar, TransferPake.generator(code: code, sid: sid))
            let shared = TransferPake.x25519(scalar, receiverPoint)
            if shared == [UInt8](repeating: 0, count: TransferPake.pointBytes) {
                wrongCode()
                try? connection.write(no)
                return
            }
            let key = TransferPake.sessionKey(sid: sid, shared: shared, receiverPoint: receiverPoint,
                                              senderPoint: senderPoint)
            do {
                try connection.write(ok + senderPoint + TransferPake.senderTag(key))
            } catch {
                return
            }
            // Any exchange that does not end with the receiver's confirmation was a guess at the code.
            guard let confirmation = connection.read(TransferPake.tagBytes),
                  constantTimeEqual(confirmation, TransferPake.receiverTag(key)) else {
                wrongCode()
                try? connection.write(no)
                return
            }
            guard let sealed = try? TransferPake.seal(key: key, sid: sid, payload: payload),
                  (try? connection.write(ok + bigEndian(UInt32(sealed.count)) + sealed)) != nil else { return }
            lock.withLock { sentValue = true }
        }
    }

    // MARK: Receiving

    /// Pulls a vault from the device at `address` ("192.168.1.20:51234"), which the person typed.
    public static func receive(code: String, address: String, timeout: TimeInterval = 90) throws -> [UInt8] {
        let pairing = try normalizeCode(code)
        let (host, port) = try splitAddress(address)
        let connection: Connection
        do {
            connection = try Connection.connect(host: host, port: port, timeout: min(timeout, 5),
                                                readTimeout: min(timeout, 10))
        } catch {
            throw VaultError.invalid("Could not reach the other device.")
        }
        defer { connection.close() }
        let closed = VaultError.invalid("The other device closed the connection.")
        let refused = VaultError.invalid("That pairing code was refused.")
        let damaged = VaultError.invalid("The vault file is damaged.")
        let sid = Vault.randomBytes(TransferPake.sidBytes)
        let scalar = Vault.randomBytes(32)
        let receiverPoint = TransferPake.x25519(scalar, TransferPake.generator(code: pairing, sid: sid))
        try? connection.write(TransferPake.magicV2 + sid + receiverPoint)
        // 1.32 and earlier refuse version 2, and may reset the connection as they close it.
        guard let marker = connection.read(2), marker != no else {
            throw VaultError.invalid("The other device refused the connection. If it has Local Password 1.32 or earlier, update it, then try again.")
        }
        guard marker == ok, let answer = connection.read(TransferPake.pointBytes + TransferPake.tagBytes) else {
            throw closed
        }
        let senderPoint = Array(answer.prefix(TransferPake.pointBytes))
        let senderTag = Array(answer.suffix(TransferPake.tagBytes))
        let shared = TransferPake.x25519(scalar, senderPoint)
        let key = TransferPake.sessionKey(sid: sid, shared: shared, receiverPoint: receiverPoint, senderPoint: senderPoint)
        if shared == [UInt8](repeating: 0, count: TransferPake.pointBytes)
            || !constantTimeEqual(senderTag, TransferPake.senderTag(key)) {
            // Tell the sender, and wait until it has counted the wrong code.
            try? connection.write([UInt8](repeating: 0, count: TransferPake.tagBytes))
            _ = connection.read(2)
            throw refused
        }
        do {
            try connection.write(TransferPake.receiverTag(key))
        } catch {
            throw closed
        }
        guard connection.read(2) == ok else { throw refused }
        guard let lengthBytes = connection.read(4) else { throw closed }
        let length = lengthBytes.reduce(0) { ($0 << 8) | Int($1) }
        guard length <= maxVaultBytes + TransferPake.sealOverhead else {
            throw VaultError.invalid("The other device's vault is larger than 16 MB, too large to receive over the network. Export the vault file on that device and copy it here instead.")
        }
        guard length >= 48 + TransferPake.sealOverhead, let sealed = connection.read(length) else { throw damaged }
        let blob = try TransferPake.unseal(key: key, sid: sid, sealed: sealed)
        guard blob.count >= 3, Array(blob.prefix(3)) == Array("LPV".utf8) else { throw damaged }
        return blob
    }

    static func splitAddress(_ address: String) throws -> (String, UInt16) {
        let problem = VaultError.invalid("The other device's address needs a port, such as 192.168.1.20:12345.")
        let text = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let split = text.lastIndex(of: ":"), split != text.startIndex else { throw problem }
        var host = String(text[..<split])
        if host.hasPrefix("["), host.hasSuffix("]") { host = String(host.dropFirst().dropLast()) }
        guard !host.isEmpty, let port = UInt16(text[text.index(after: split)...]), port > 0 else { throw problem }
        return (host, port)
    }

    private static func bigEndian(_ value: UInt32) -> [UInt8] {
        [UInt8(value >> 24), UInt8(truncatingIfNeeded: value >> 16), UInt8(truncatingIfNeeded: value >> 8),
         UInt8(truncatingIfNeeded: value)]
    }

    private static func constantTimeEqual(_ left: [UInt8], _ right: [UInt8]) -> Bool {
        guard left.count == right.count else { return false }
        return zip(left, right).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0
    }
}

// MARK: Sockets

/// A TCP connection with read and write timeouts.
final class Connection {
    private var socket: Int32

    /// Call `writesFailQuietly` on the socket first.
    private init(socket: Int32, readTimeout: TimeInterval) {
        self.socket = socket
        var time = timeval(tv_sec: Int(readTimeout), tv_usec: Int32((readTimeout - floor(readTimeout)) * 1_000_000))
        setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, &time, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(socket, SOL_SOCKET, SO_SNDTIMEO, &time, socklen_t(MemoryLayout<timeval>.size))
    }

    /// Nil when the other side has already dropped the connection: nobody is there to answer.
    convenience init?(accepted socket: Int32) {
        guard Self.writesFailQuietly(socket) else {
            Darwin.close(socket)
            return nil
        }
        self.init(socket: socket, readTimeout: 5)
    }

    /// Without this, a write after the other side has left ends the app (SIGPIPE) instead of failing.
    /// The system refuses it (false) once the connection is gone, so a write must not follow then.
    private static func writesFailQuietly(_ socket: Int32) -> Bool {
        var on: Int32 = 1
        return setsockopt(socket, SOL_SOCKET, SO_NOSIGPIPE, &on, socklen_t(MemoryLayout<Int32>.size)) == 0
    }

    static func connect(host: String, port: UInt16, timeout: TimeInterval, readTimeout: TimeInterval) throws -> Connection {
        var hints = addrinfo()
        hints.ai_family = AF_UNSPEC
        hints.ai_socktype = SOCK_STREAM
        var results: UnsafeMutablePointer<addrinfo>?
        guard getaddrinfo(host, String(port), &hints, &results) == 0, let first = results else {
            throw VaultError.invalid("Could not reach the other device.")
        }
        defer { freeaddrinfo(results) }
        for pointer in sequence(first: first, next: { $0.pointee.ai_next }) {
            let info = pointer.pointee
            let fd = Darwin.socket(info.ai_family, info.ai_socktype, info.ai_protocol)
            guard fd >= 0 else { continue }
            guard writesFailQuietly(fd) else {
                Darwin.close(fd)
                continue
            }
            let flags = fcntl(fd, F_GETFL, 0)
            _ = fcntl(fd, F_SETFL, flags | O_NONBLOCK)
            var result = Darwin.connect(fd, info.ai_addr, info.ai_addrlen)
            if result != 0 && errno == EINPROGRESS {
                var poller = pollfd(fd: fd, events: Int16(POLLOUT), revents: 0)
                if poll(&poller, 1, Int32(timeout * 1000)) == 1 {
                    var problem: Int32 = 0
                    var size = socklen_t(MemoryLayout<Int32>.size)
                    getsockopt(fd, SOL_SOCKET, SO_ERROR, &problem, &size)
                    result = problem == 0 ? 0 : -1
                }
            }
            if result == 0 {
                _ = fcntl(fd, F_SETFL, flags & ~O_NONBLOCK)
                return Connection(socket: fd, readTimeout: readTimeout)
            }
            Darwin.close(fd)
        }
        throw VaultError.invalid("Could not reach the other device.")
    }

    /// Exactly `count` bytes, or nil if the other side closed or went quiet.
    func read(_ count: Int) -> [UInt8]? {
        var buffer = [UInt8](repeating: 0, count: count)
        var offset = 0
        while offset < count {
            let got = buffer.withUnsafeMutableBytes { raw in
                recv(socket, raw.baseAddress! + offset, count - offset, 0)
            }
            if got <= 0 { return nil }
            offset += got
        }
        return buffer
    }

    func write(_ bytes: [UInt8]) throws {
        var offset = 0
        while offset < bytes.count {
            let sent = bytes.withUnsafeBytes { raw in
                Darwin.send(socket, raw.baseAddress! + offset, bytes.count - offset, 0)
            }
            if sent <= 0 { throw VaultError.invalid("The other device closed the connection.") }
            offset += sent
        }
    }

    /// Stops sending, reads what the other side still sends (at most a second and 64 KiB),
    /// then closes, so an answer already sent is not lost to a reset. The other apps do the same.
    func closePolitely() {
        shutdown(socket, SHUT_WR)
        var time = timeval(tv_sec: 0, tv_usec: 200_000)
        setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, &time, socklen_t(MemoryLayout<timeval>.size))
        let deadline = Date().addingTimeInterval(1)
        var drained = 0
        var buffer = [UInt8](repeating: 0, count: 4096)
        while Date() < deadline, drained < 65_536 {
            let got = buffer.withUnsafeMutableBytes { recv(socket, $0.baseAddress!, 4096, 0) }
            if got <= 0 { break }
            drained += got
        }
        close()
    }

    func close() {
        if socket >= 0 {
            Darwin.close(socket)
            socket = -1
        }
    }

    deinit { close() }
}

/// A TCP listener on one IPv4 address (or all, for 0.0.0.0) and a free port.
final class Listener {
    private var socket: Int32
    let port: UInt16

    init(host: String) throws {
        let fd = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw VaultError.invalid("Could not offer the vault on this network.") }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = 0
        guard inet_pton(AF_INET, host, &address.sin_addr) == 1 else {
            Darwin.close(fd)
            throw VaultError.invalid("Could not offer the vault on this network.")
        }
        let bound = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bound == 0, listen(fd, 4) == 0 else {
            Darwin.close(fd)
            throw VaultError.invalid("Could not offer the vault on this network.")
        }
        var size = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(fd, $0, &size) }
        }
        socket = fd
        port = UInt16(bigEndian: address.sin_port)
    }

    func accept(timeoutMs: Int32) -> Connection? {
        var poller = pollfd(fd: socket, events: Int16(POLLIN), revents: 0)
        guard socket >= 0, poll(&poller, 1, timeoutMs) == 1 else { return nil }
        let fd = Darwin.accept(socket, nil, nil)
        return fd >= 0 ? Connection(accepted: fd) : nil
    }

    /// A connection and the numeric address it came from, for callers that check it first.
    func acceptPeer(timeoutMs: Int32) -> (Connection, String)? {
        var poller = pollfd(fd: socket, events: Int16(POLLIN), revents: 0)
        guard socket >= 0, poll(&poller, 1, timeoutMs) == 1 else { return nil }
        var storage = sockaddr_storage()
        var size = socklen_t(MemoryLayout<sockaddr_storage>.size)
        let fd = withUnsafeMutablePointer(to: &storage) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.accept(socket, $0, &size) }
        }
        guard fd >= 0 else { return nil }
        var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
        let named = withUnsafePointer(to: &storage) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                getnameinfo($0, size, &host, socklen_t(host.count), nil, 0, NI_NUMERICHOST)
            }
        }
        guard let connection = Connection(accepted: fd) else { return nil }
        guard named == 0 else {
            connection.close()
            return nil
        }
        return (connection, String(cString: host))
    }

    func close() {
        if socket >= 0 {
            Darwin.close(socket)
            socket = -1
        }
    }

    deinit { close() }
}

/// The "LPS1" + port broadcast the other apps listen for. Failures are ignored: iOS allows
/// broadcasts only with Apple's multicast entitlement, and the address can always be typed.
final class Beacon {
    private var socket: Int32
    private let packet: [UInt8]

    init(host: String, port: UInt16) {
        packet = Array("LPS1".utf8) + [UInt8(port >> 8), UInt8(truncatingIfNeeded: port)]
        socket = Darwin.socket(AF_INET, SOCK_DGRAM, 0)
        guard socket >= 0 else { return }
        var yes: Int32 = 1
        setsockopt(socket, SOL_SOCKET, SO_BROADCAST, &yes, socklen_t(MemoryLayout<Int32>.size))
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        if inet_pton(AF_INET, host, &address.sin_addr) == 1 {
            // Beacons leave from the address that receivers connect back to.
            _ = withUnsafePointer(to: &address) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    bind(socket, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
        }
    }

    func send() {
        guard socket >= 0 else { return }
        var target = sockaddr_in()
        target.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        target.sin_family = sa_family_t(AF_INET)
        target.sin_port = VaultTransfer.udpPort.bigEndian
        target.sin_addr.s_addr = 0xffff_ffff  // 255.255.255.255
        _ = packet.withUnsafeBytes { raw in
            withUnsafePointer(to: &target) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    sendto(socket, raw.baseAddress, packet.count, 0, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
        }
    }

    func close() {
        if socket >= 0 {
            Darwin.close(socket)
            socket = -1
        }
    }

    deinit { close() }
}
