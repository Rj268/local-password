import CryptoKit
import Foundation

/// The other device broke the protocol, or does not hold this vault.
public struct WifiSyncProtocolError: Error, Equatable {
    public let message: String
    public init(_ message: String) { self.message = message }
}

/// A device copy this device holds: when it was written and its SHA-256.
public struct HeldCopy: Equatable {
    public let device: String
    public let written: String
    public let sha256: String
    public init(device: String, written: String, sha256: String) {
        self.device = device
        self.written = written
        self.sha256 = sha256
    }
}

/// Sync over Wi-Fi, protocol only: keys, handshake, records and the copy exchange rules.
/// No sockets. Matches wifi_sync_protocol.py and WifiSyncProtocol.kt;
/// wifi_sync_vectors.json holds the shared test cases. See docs/WIFI_SYNC.md.
///
/// Handshake: Noise NNpsk0 with X25519, AES-GCM and SHA-256, the sync key as the
/// pre-shared key. Records: one type byte, a 4-byte big-endian body length and the body,
/// cut into Noise transport messages of at most 65535 bytes, each sent after a 2-byte
/// big-endian length.
public enum WifiSyncProtocol {
    public static let protocolName = Array("Noise_NNpsk0_25519_AESGCM_SHA256".utf8)
    public static let prologue = Array("LocalPassword Wi-Fi sync v1".utf8)
    public static let syncKeyInfo = Array("LocalPassword Wi-Fi sync v1".utf8)
    static let beaconLabel = Array("beacon".utf8)
    public static let serviceType = "_localpassword._tcp"
    /// Join over Wi-Fi: a device waiting to add another one (Add a device) announces this type.
    public static let joinServiceType = "_lpjoin._tcp"
    public static let beaconNonceBytes = 16
    public static let beaconTagBytes = 16
    public static let keyBytes = 32
    public static let tagOverhead = 16
    public static let maxMessage = 65535
    public static let maxChunk = maxMessage - tagOverhead
    public static let headerBytes = 5

    public static let recordInventory = 1
    public static let recordWant = 2
    public static let recordCopy = 3
    public static let recordDone = 4

    public static let maxCopyBytes = 16 * 1024 * 1024
    public static let maxListBytes = 256 * 1024
    public static let maxDevices = 256
    static let limits: [Int: Int] = [recordInventory: maxListBytes, recordWant: maxListBytes,
                                     recordCopy: maxCopyBytes, recordDone: 0]
    static let damaged = WifiSyncProtocolError("A list from the other device is damaged.")

    static func hmac(_ key: [UInt8], _ data: [UInt8]) -> [UInt8] {
        Array(HMAC<SHA256>.authenticationCode(for: data, using: SymmetricKey(data: key)))
    }

    static func sha256(_ data: [UInt8]) -> [UInt8] { Array(SHA256.hash(data: data)) }

    public static func sha256Hex(_ blob: [UInt8]) -> String { sha256(blob).map { String(format: "%02x", $0) }.joined() }

    public static func randomBytes(_ count: Int) -> [UInt8] {
        var bytes = [UInt8](repeating: 0, count: count)
        var generator = SystemRandomNumberGenerator()
        for index in bytes.indices { bytes[index] = UInt8.random(in: 0...255, using: &generator) }
        return bytes
    }

    /// HKDF-SHA256 (RFC 5869) of the vault key, salted with the vault's envelope prefix.
    public static func syncKey(vaultKey: [UInt8], sealedPrefix: [UInt8]) -> [UInt8] {
        precondition(vaultKey.count == keyBytes, "The vault key must be 32 bytes.")
        let prk = hmac(sha256(sealedPrefix), vaultKey)
        return hmac(prk, syncKeyInfo + [1])
    }

    /// The sync key of an unlocked vault.
    public static func syncKey(_ opened: OpenVault) throws -> [UInt8] {
        guard !opened.isReadOnly else { throw VaultError.readOnly }
        return syncKey(vaultKey: opened.dataKey, sealedPrefix: Vault.sealedPrefix(opened))
    }

    public static func beaconTag(key: [UInt8], nonce: [UInt8]) -> [UInt8] {
        precondition(nonce.count == beaconNonceBytes, "A beacon nonce is 16 bytes.")
        return Array(hmac(key, beaconLabel + nonce).prefix(beaconTagBytes))
    }

    public static func beaconMatches(key: [UInt8], nonce: [UInt8], tag: [UInt8]) -> Bool {
        guard nonce.count == beaconNonceBytes, tag.count == beaconTagBytes else { return false }
        let expected = beaconTag(key: key, nonce: nonce)
        return zip(expected, tag).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0
    }

    public static func newBeaconNonce() -> [UInt8] { randomBytes(beaconNonceBytes) }

    /// The device whose beacon nonce sorts first (as unsigned bytes) connects; the other listens.
    public static func initiates(own: [UInt8], peer: [UInt8]) -> Bool { own.lexicographicallyPrecedes(peer) }

    static func hkdf(_ chainingKey: [UInt8], _ ikm: [UInt8], _ outputs: Int) -> [[UInt8]] {
        let temp = hmac(chainingKey, ikm)
        var out = [hmac(temp, [1])]
        if outputs >= 2 {
            for index in 2...outputs { out.append(hmac(temp, out[out.count - 1] + [UInt8(index)])) }
        }
        return out
    }

    public final class CipherState {
        private let key: SymmetricKey?
        private var counter: UInt64 = 0

        init(_ key: [UInt8]? = nil) {
            self.key = key.map { SymmetricKey(data: $0) }
        }

        private func nonce() throws -> AES.GCM.Nonce {
            guard counter < UInt64.max else { throw WifiSyncProtocolError("Too many messages.") }
            var bytes: [UInt8] = [0, 0, 0, 0]
            for shift in stride(from: 56, through: 0, by: -8) { bytes.append(UInt8((counter >> UInt64(shift)) & 0xff)) }
            return try AES.GCM.Nonce(data: bytes)
        }

        func encrypt(_ ad: [UInt8], _ plaintext: [UInt8]) throws -> [UInt8] {
            guard let key else { return plaintext }
            let box = try AES.GCM.seal(plaintext, using: key, nonce: try nonce(), authenticating: ad)
            counter += 1
            return Array(box.ciphertext) + Array(box.tag)
        }

        func decrypt(_ ad: [UInt8], _ ciphertext: [UInt8]) throws -> [UInt8] {
            guard let key else { return ciphertext }
            guard ciphertext.count >= tagOverhead else { throw WifiSyncProtocolError("A message is too short.") }
            let plain: [UInt8]
            do {
                let box = try AES.GCM.SealedBox(nonce: try nonce(), ciphertext: ciphertext.dropLast(tagOverhead),
                                                tag: ciphertext.suffix(tagOverhead))
                plain = Array(try AES.GCM.open(box, using: key, authenticating: ad))
            } catch let error as WifiSyncProtocolError {
                throw error
            } catch {
                throw WifiSyncProtocolError("The other device does not hold this vault.")
            }
            counter += 1
            return plain
        }
    }

    final class SymmetricState {
        var h: [UInt8]
        var ck: [UInt8]
        var cipher = CipherState()

        init() {
            h = protocolName.count == 32 ? protocolName : sha256(protocolName)
            ck = h
        }

        func mixHash(_ data: [UInt8]) { h = sha256(h + data) }

        func mixKey(_ ikm: [UInt8]) {
            let out = hkdf(ck, ikm, 2)
            ck = out[0]
            cipher = CipherState(out[1])
        }

        func mixKeyAndHash(_ ikm: [UInt8]) {
            let out = hkdf(ck, ikm, 3)
            ck = out[0]
            mixHash(out[1])
            cipher = CipherState(out[2])
        }

        func encryptAndHash(_ plaintext: [UInt8]) throws -> [UInt8] {
            let sealed = try cipher.encrypt(h, plaintext)
            mixHash(sealed)
            return sealed
        }

        func decryptAndHash(_ ciphertext: [UInt8]) throws -> [UInt8] {
            let plain = try cipher.decrypt(h, ciphertext)
            mixHash(ciphertext)
            return plain
        }

        func split() -> (CipherState, CipherState) {
            let out = hkdf(ck, [], 2)
            return (CipherState(out[0]), CipherState(out[1]))
        }
    }

    static func dh(_ privateKey: Curve25519.KeyAgreement.PrivateKey, _ publicKey: [UInt8]) throws -> [UInt8] {
        var masked = publicKey
        masked[31] &= 0x7f
        let bad = WifiSyncProtocolError("The other device sent a bad key.")
        guard let other = try? Curve25519.KeyAgreement.PublicKey(rawRepresentation: masked),
              let secret = try? privateKey.sharedSecretFromKeyAgreement(with: other) else { throw bad }
        let bytes = secret.withUnsafeBytes { Array($0) }
        guard bytes.contains(where: { $0 != 0 }) else { throw bad }
        return bytes
    }

    /// One side of NNpsk0: the initiator writes message 1, the responder message 2.
    public final class Handshake {
        private let initiator: Bool
        private let psk: [UInt8]
        private let state = SymmetricState()
        private let ephemeral: Curve25519.KeyAgreement.PrivateKey
        private var remote: [UInt8]?
        private var step = 0

        public init(initiator: Bool, psk: [UInt8], prologue: [UInt8] = WifiSyncProtocol.prologue,
                    ephemeral: [UInt8]? = nil) throws {
            guard psk.count == keyBytes else { throw WifiSyncProtocolError("The pre-shared key must be 32 bytes.") }
            self.initiator = initiator
            self.psk = psk
            if let ephemeral {
                self.ephemeral = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: ephemeral)
            } else {
                self.ephemeral = Curve25519.KeyAgreement.PrivateKey()
            }
            state.mixHash(prologue)
        }

        public var finished: Bool { step == 2 }
        public var handshakeHash: [UInt8] { state.h }

        private func writeE() -> [UInt8] {
            let pub = Array(ephemeral.publicKey.rawRepresentation)
            state.mixHash(pub)
            state.mixKey(pub)
            return pub
        }

        private func readE(_ message: [UInt8]) throws -> [UInt8] {
            guard message.count >= 32 else { throw WifiSyncProtocolError("The handshake was cut short.") }
            let e = Array(message.prefix(32))
            remote = e
            state.mixHash(e)
            state.mixKey(e)
            return Array(message.dropFirst(32))
        }

        public func writeMessage(_ payload: [UInt8] = []) throws -> [UInt8] {
            let out: [UInt8]
            if initiator && step == 0 {
                state.mixKeyAndHash(psk)
                out = writeE()
            } else if !initiator && step == 1, let remote {
                out = writeE()
                state.mixKey(try dh(ephemeral, remote))
            } else {
                throw WifiSyncProtocolError("Out of turn.")
            }
            step += 1
            return out + (try state.encryptAndHash(payload))
        }

        public func readMessage(_ message: [UInt8]) throws -> [UInt8] {
            guard message.count <= maxMessage else { throw WifiSyncProtocolError("The handshake is too long.") }
            let rest: [UInt8]
            if !initiator && step == 0 {
                state.mixKeyAndHash(psk)
                rest = try readE(message)
            } else if initiator && step == 1 {
                rest = try readE(message)
                state.mixKey(try dh(ephemeral, remote ?? []))
            } else {
                throw WifiSyncProtocolError("Out of turn.")
            }
            step += 1
            return try state.decryptAndHash(rest)
        }

        public func transport() throws -> Transport {
            guard finished else { throw WifiSyncProtocolError("The handshake is not finished.") }
            let (first, second) = state.split()
            return initiator ? Transport(send: first, receive: second) : Transport(send: second, receive: first)
        }
    }

    public final class Transport {
        private let send: CipherState
        private let receive: CipherState

        init(send: CipherState, receive: CipherState) {
            self.send = send
            self.receive = receive
        }

        public func sealMessage(_ plaintext: [UInt8]) throws -> [UInt8] { try send.encrypt([], plaintext) }

        public func openMessage(_ ciphertext: [UInt8]) throws -> [UInt8] { try receive.decrypt([], ciphertext) }

        /// The frames for one record: each a 2-byte length and a Noise transport message.
        public func sealRecord(kind: Int, body: [UInt8]) throws -> [UInt8] {
            guard let limit = limits[kind], body.count <= limit else { throw WifiSyncProtocolError("Record too large.") }
            let length = UInt32(body.count)
            let plain = [UInt8(kind), UInt8(length >> 24), UInt8((length >> 16) & 0xff),
                         UInt8((length >> 8) & 0xff), UInt8(length & 0xff)] + body
            var frames: [UInt8] = []
            frames.reserveCapacity(plain.count + (plain.count / maxChunk + 1) * (tagOverhead + 2))
            var start = 0
            while start < plain.count {
                let sealed = try sealMessage(Array(plain[start..<min(plain.count, start + maxChunk)]))
                frames.append(UInt8(sealed.count >> 8))
                frames.append(UInt8(sealed.count & 0xff))
                frames.append(contentsOf: sealed)
                start += maxChunk
            }
            return frames
        }

        private func readFrame(_ readExact: (Int) throws -> [UInt8]) throws -> [UInt8] {
            let head = try readExact(2)
            let size = Int(head[0]) << 8 | Int(head[1])
            guard size >= tagOverhead else { throw WifiSyncProtocolError("A message is too short.") }
            return try openMessage(try readExact(size))
        }

        /// Read one record. readExact(n) returns exactly n bytes or throws.
        public func openRecord(_ readExact: (Int) throws -> [UInt8]) throws -> (kind: Int, body: [UInt8]) {
            let first = try readFrame(readExact)
            guard first.count >= headerBytes else { throw WifiSyncProtocolError("A record is too short.") }
            let kind = Int(first[0])
            let length = Int(first[1]) << 24 | Int(first[2]) << 16 | Int(first[3]) << 8 | Int(first[4])
            guard let limit = limits[kind], length <= limit else {
                throw WifiSyncProtocolError("A record is too large or of an unknown kind.")
            }
            let total = headerBytes + length
            var plain = first
            while plain.count < total {
                guard plain.count % maxChunk == 0 else { throw WifiSyncProtocolError("A record was cut short.") }
                plain += try readFrame(readExact)
            }
            guard plain.count == total else { throw WifiSyncProtocolError("A record has extra bytes.") }
            return (kind, Array(plain.dropFirst(headerBytes)))
        }
    }

    static func isHex(_ text: String, count: Int) -> Bool {
        let bytes = Array(text.utf8)
        return bytes.count == count && bytes.allSatisfy { ($0 >= 0x30 && $0 <= 0x39) || ($0 >= 0x61 && $0 <= 0x66) }
    }

    /// YYYY-MM-DDTHH:MM:SS, then up to six fraction digits, then Z; ASCII digits only.
    static func isStamp(_ text: String) -> Bool {
        let bytes = Array(text.utf8)
        let shape = Array("dddd-dd-ddTdd:dd:dd".utf8)
        guard bytes.count >= shape.count + 1, bytes.last == UInt8(ascii: "Z") else { return false }
        func digit(_ byte: UInt8) -> Bool { byte >= 0x30 && byte <= 0x39 }
        for (byte, want) in zip(bytes, shape) {
            if want == UInt8(ascii: "d") ? !digit(byte) : byte != want { return false }
        }
        let fraction = bytes[shape.count..<(bytes.count - 1)]
        if fraction.isEmpty { return true }
        return fraction.first == UInt8(ascii: ".") && (2...7).contains(fraction.count) && fraction.dropFirst().allSatisfy(digit)
    }

    public static func encodeInventory(_ copies: [HeldCopy]) throws -> [UInt8] {
        let rows = copies.sorted { $0.device.utf8.lexicographicallyPrecedes($1.device.utf8) }.map {
            JSONValue.object(["device": .string($0.device), "written": .string($0.written), "sha256": .string($0.sha256)])
        }
        return Array(try JSONValue.object(["v": .int(1), "copies": .array(rows)]).encoded())
    }

    static func object(_ body: [UInt8]) throws -> [String: JSONValue] {
        guard let data = try? JSONValue.parse(Data(body)).objectValue else { throw damaged }
        guard data["v"] == .int(1) else {
            throw WifiSyncProtocolError("The other device runs a different version of Wi-Fi sync.")
        }
        return data
    }

    public static func decodeInventory(_ body: [UInt8]) throws -> [HeldCopy] {
        guard let rows = try object(body)["copies"]?.arrayValue, rows.count <= maxDevices else { throw damaged }
        var held: [HeldCopy] = []
        var seen = Set<String>()
        for row in rows {
            guard let row = row.objectValue,
                  let device = row["device"]?.stringValue, isHex(device, count: 16),
                  let written = row["written"]?.stringValue, isStamp(written),
                  let digest = row["sha256"]?.stringValue, isHex(digest, count: 64),
                  seen.insert(device).inserted else { throw damaged }
            held.append(HeldCopy(device: device, written: written, sha256: digest))
        }
        return held
    }

    public static func encodeWant(_ devices: [String]) throws -> [UInt8] {
        let rows = devices.sorted { $0.utf8.lexicographicallyPrecedes($1.utf8) }.map { JSONValue.string($0) }
        return Array(try JSONValue.object(["v": .int(1), "want": .array(rows)]).encoded())
    }

    /// The devices the other side asked for; each must be one this side offered.
    public static func decodeWant(_ body: [UInt8], offered: [HeldCopy]) throws -> [String] {
        guard let rows = try object(body)["want"]?.arrayValue, rows.count <= maxDevices else { throw damaged }
        let names = Set(offered.map(\.device))
        var out: [String] = []
        for row in rows {
            guard let device = row.stringValue, !out.contains(device) else { throw damaged }
            guard names.contains(device) else {
                throw WifiSyncProtocolError("The other device asked for a copy that was not offered.")
            }
            out.append(device)
        }
        return out
    }

    /// Copies to ask for: devices this side lacks, or holds an older copy of. This device's
    /// own copy is never taken from another; it is the only writer of it.
    public static func wanted(mine: [HeldCopy], theirs: [HeldCopy], ownDevice: String) -> [String] {
        var have: [String: HeldCopy] = [:]
        for copy in mine { have[copy.device] = copy }
        return theirs.filter { copy in
            guard copy.device != ownDevice else { return false }
            guard let current = have[copy.device] else { return true }
            return current.written.utf8.lexicographicallyPrecedes(copy.written.utf8) && copy.sha256 != current.sha256
        }.map(\.device).sorted { $0.utf8.lexicographicallyPrecedes($1.utf8) }
    }

    /// The DeviceCopy in a received blob, or nil when it must be dropped.
    public static func acceptCopy(_ blob: [UInt8], opened: OpenVault, device: String, current: HeldCopy?) -> DeviceCopy? {
        guard blob.count <= maxCopyBytes,
              let raw = try? Vault.sameKeyBytes(blob, opened),
              let copy = try? FolderSync.decode(raw),
              copy.device == device, isStamp(copy.written) else { return nil }
        if let current, !current.written.utf8.lexicographicallyPrecedes(copy.written.utf8) { return nil }
        return copy
    }
}
