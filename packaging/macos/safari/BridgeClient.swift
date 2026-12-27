import CryptoKit
import Darwin
import Foundation

/// Asks the running Local Password app for one login (Safari extension) or one passkey
/// (AutoFill extension), over the Unix socket the app keeps in the app group folder it shares
/// with both extensions.
///
/// It speaks what browser_bridge.py speaks, which is Python's multiprocessing.connection:
/// every message is a frame with a 4-byte big-endian length, and both sides first prove they
/// hold the random key the app writes next to the socket (HMAC-SHA256 over a fresh challenge,
/// the app's challenge first). The app shows the request and asks the user to approve one
/// login; nothing here can read the vault.
struct BridgeClient {
    static let socketName = ".browser-bridge.sock"
    static let keyName = ".browser-bridge.key"
    static let maxRequest = 64 * 1024
    static let maxResponse = 1024 * 1024
    static let handshakeSeconds = 5
    /// A little longer than the app's own two-minute limit, as for the other browsers.
    static let replySeconds = 125
    static let errors: Set<String> = [
        "cancelled", "no_matching_login", "unlock_failed", "busy", "request_failed", "timed_out",
    ]

    let folder: URL
    /// Gets the connection once it is open, for a caller that may want to end it early (Connection.stop).
    var opened: (Connection) -> Void = { _ in }

    func fill(origin: String) -> [String: Any] {
        ask(["version": 1, "action": "fill", "origin": origin]) { Self.check($0, origin: origin) }
    }

    /// Send [message] to the app and return what [check] makes of its reply, or an error.
    func ask(_ message: [String: Any], check: (Data) -> [String: Any]) -> [String: Any] {
        guard let key = readKey() else { return Self.failure("app_not_running") }
        let connection: Connection
        do {
            connection = try Connection(path: folder.appendingPathComponent(Self.socketName).path)
        } catch {
            return Self.failure("app_not_running")
        }
        defer { connection.close() }
        opened(connection)
        do {
            try connection.setTimeout(seconds: Self.handshakeSeconds)
            try Handshake.answer(connection, key: key)
            try Handshake.deliver(connection, key: key)
            let request = try JSONSerialization.data(withJSONObject: message, options: [.sortedKeys])
            guard request.count <= Self.maxRequest else { return Self.failure("request_failed") }
            try connection.send(request)
        } catch {
            return Self.failure("request_failed")
        }
        do {
            try connection.setTimeout(seconds: Self.replySeconds)
            return check(try connection.receive(limit: Self.maxResponse))
        } catch BridgeError.timedOut {
            return Self.failure("timed_out")
        } catch {
            return Self.failure("request_failed")
        }
    }

    private func readKey() -> SymmetricKey? {
        let url = folder.appendingPathComponent(Self.keyName)
        guard let text = try? String(contentsOf: url, encoding: .ascii) else { return nil }
        let hex = Array(text.trimmingCharacters(in: .whitespacesAndNewlines).utf8)
        guard hex.count == 64 else { return nil }
        var bytes = [UInt8]()
        bytes.reserveCapacity(32)
        var index = 0
        while index < hex.count {
            guard let high = Self.nibble(hex[index]), let low = Self.nibble(hex[index + 1]) else { return nil }
            bytes.append(high << 4 | low)
            index += 2
        }
        return SymmetricKey(data: bytes)
    }

    private static func nibble(_ character: UInt8) -> UInt8? {
        switch character {
        case UInt8(ascii: "0")...UInt8(ascii: "9"): return character - UInt8(ascii: "0")
        case UInt8(ascii: "a")...UInt8(ascii: "f"): return character - UInt8(ascii: "a") + 10
        case UInt8(ascii: "A")...UInt8(ascii: "F"): return character - UInt8(ascii: "A") + 10
        default: return nil
        }
    }

    /// The same checks as browser_bridge.check_response: one login for this origin, or a known error.
    static func check(_ reply: Data, origin: String) -> [String: Any] {
        guard let message = try? JSONSerialization.jsonObject(with: reply) as? [String: Any],
              let ok = message["ok"] as? NSNumber, CFGetTypeID(ok) == CFBooleanGetTypeID()
        else { return failure("request_failed") }
        if ok.boolValue {
            guard Set(message.keys) == ["ok", "origin", "username", "password"],
                  message["origin"] as? String == origin,
                  let username = message["username"] as? String,
                  let password = message["password"] as? String, !password.isEmpty
            else { return failure("request_failed") }
            return ["ok": true, "origin": origin, "username": username, "password": password]
        }
        if let error = message["error"] as? String, errors.contains(error) {
            return failure(error)
        }
        return failure("request_failed")
    }

    static func failure(_ error: String) -> [String: Any] {
        ["ok": false, "error": error]
    }
}

enum BridgeError: Error {
    case unavailable
    case failed
    case timedOut
}

/// Python's multiprocessing.connection handshake, as answered by Client(authkey=...).
enum Handshake {
    static let challenge = Data("#CHALLENGE#".utf8)
    static let welcome = Data("#WELCOME#".utf8)
    static let failure = Data("#FAILURE#".utf8)
    static let digest = Data("{sha256}".utf8)
    static let randomLength = 40

    /// Prove to the app that this side holds the key.
    static func answer(_ connection: Connection, key: SymmetricKey) throws {
        let frame = try connection.receive(limit: 256)
        guard frame.starts(with: challenge) else { throw BridgeError.failed }
        let message = Data(frame.dropFirst(challenge.count))
        // Only the current protocol: the app's Python always names its digest.
        guard message.starts(with: digest), message.count >= digest.count + 20 else { throw BridgeError.failed }
        let mac = HMAC<SHA256>.authenticationCode(for: message, using: key)
        try connection.send(digest + Data(mac))
        guard try connection.receive(limit: 256) == welcome else { throw BridgeError.failed }
    }

    /// Check that the app holds the key too, so nothing else can pose as it.
    static func deliver(_ connection: Connection, key: SymmetricKey) throws {
        let random = SymmetricKey(size: SymmetricKeySize(bitCount: randomLength * 8)).withUnsafeBytes { Data($0) }
        let message = digest + random
        try connection.send(challenge + message)
        let response = try connection.receive(limit: 256)
        guard response.starts(with: digest),
              HMAC<SHA256>.isValidAuthenticationCode(
                  Data(response.dropFirst(digest.count)), authenticating: message, using: key)
        else {
            try? connection.send(failure)
            throw BridgeError.failed
        }
        try connection.send(welcome)
    }
}

/// A Unix stream socket that sends and receives length-prefixed frames.
final class Connection {
    private let descriptor: Int32
    private let lock = NSLock()
    private var closed = false

    init(path: String) throws {
        var address = sockaddr_un()
        let bytes = Array(path.utf8)
        guard bytes.count < MemoryLayout.size(ofValue: address.sun_path) else { throw BridgeError.unavailable }
        address.sun_family = sa_family_t(AF_UNIX)
        address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
        withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: bytes) }
        let descriptor = socket(AF_UNIX, SOCK_STREAM, 0)
        guard descriptor >= 0 else { throw BridgeError.unavailable }
        // A write after the app has closed the connection then fails instead of ending the extension.
        // Set first: macOS refuses it once the other side has left.
        var on: Int32 = 1
        setsockopt(descriptor, SOL_SOCKET, SO_NOSIGPIPE, &on, socklen_t(MemoryLayout<Int32>.size))
        let connected = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(descriptor, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard connected == 0 else {
            Darwin.close(descriptor)
            throw BridgeError.unavailable
        }
        self.descriptor = descriptor
    }

    func close() {
        lock.lock()
        defer { lock.unlock() }
        guard !closed else { return }
        closed = true
        Darwin.close(descriptor)
    }

    /// End the connection from another thread: a read that waits there returns, and the app sees that
    /// nobody waits for its answer any more.
    func stop() {
        lock.lock()
        defer { lock.unlock() }
        if !closed { shutdown(descriptor, SHUT_RDWR) }
    }

    /// Each later read or write gives up after [seconds] without progress.
    func setTimeout(seconds: Int) throws {
        var value = timeval(tv_sec: seconds, tv_usec: 0)
        let size = socklen_t(MemoryLayout<timeval>.size)
        guard setsockopt(descriptor, SOL_SOCKET, SO_RCVTIMEO, &value, size) == 0,
              setsockopt(descriptor, SOL_SOCKET, SO_SNDTIMEO, &value, size) == 0
        else { throw BridgeError.failed }
    }

    func send(_ payload: Data) throws {
        guard payload.count <= Int(Int32.max) else { throw BridgeError.failed }
        var length = UInt32(payload.count).bigEndian
        try write(withUnsafeBytes(of: &length) { Data($0) } + payload)
    }

    func receive(limit: Int) throws -> Data {
        let header = try read(count: 4)
        let length = header.reduce(UInt32(0)) { $0 << 8 | UInt32($1) }
        // Python marks frames over 2 GiB with -1 and an 8-byte length; none is that large here.
        guard length <= UInt32(limit) else { throw BridgeError.failed }
        return try read(count: Int(length))
    }

    private func write(_ data: Data) throws {
        try data.withUnsafeBytes { (buffer: UnsafeRawBufferPointer) in
            var offset = 0
            while offset < buffer.count {
                let sent = Darwin.send(descriptor, buffer.baseAddress! + offset, buffer.count - offset, 0)
                if sent > 0 {
                    offset += sent
                } else if sent < 0 && errno == EINTR {
                    continue
                } else if sent < 0 && (errno == EAGAIN || errno == EWOULDBLOCK) {
                    throw BridgeError.timedOut
                } else {
                    throw BridgeError.failed
                }
            }
        }
    }

    private func read(count: Int) throws -> Data {
        var data = Data(count: count)
        guard count > 0 else { return data }
        try data.withUnsafeMutableBytes { (buffer: UnsafeMutableRawBufferPointer) in
            var offset = 0
            while offset < count {
                let received = recv(descriptor, buffer.baseAddress! + offset, count - offset, 0)
                if received > 0 {
                    offset += received
                } else if received < 0 && errno == EINTR {
                    continue
                } else if received < 0 && (errno == EAGAIN || errno == EWOULDBLOCK) {
                    throw BridgeError.timedOut
                } else {
                    // 0 means the app closed the connection.
                    throw BridgeError.failed
                }
            }
        }
        return data
    }
}
