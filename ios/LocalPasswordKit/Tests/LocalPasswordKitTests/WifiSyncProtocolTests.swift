import CryptoKit
import LocalPasswordKit
import XCTest

/// Sync over Wi-Fi protocol, against wifi_sync_vectors.json, which the desktop and Android
/// tests also check.
final class WifiSyncProtocolTests: XCTestCase {
    private typealias P = WifiSyncProtocol
    private var vectors: [String: JSONValue]!

    override func setUpWithError() throws {
        vectors = try SharedFixtures.json("wifi_sync_vectors.json")
    }

    private func hex(_ bytes: [UInt8]) -> String { SharedFixtures.hexString(bytes) }

    private func unhex(_ object: [String: JSONValue], _ key: String) throws -> [UInt8] {
        SharedFixtures.hex(try XCTUnwrap(object[key]?.stringValue, key))
    }

    private func pattern(_ length: Int) -> [UInt8] { (0..<length).map { UInt8($0 % 251) } }

    private func reader(_ data: [UInt8]) -> (read: (Int) throws -> [UInt8], left: () -> Int) {
        var offset = 0
        return ({ count in
            guard offset + count <= data.count else { throw CocoaError(.fileReadCorruptFile) }
            defer { offset += count }
            return Array(data[offset..<(offset + count)])
        }, { data.count - offset })
    }

    private func held(_ row: [String: JSONValue]) throws -> HeldCopy {
        HeldCopy(device: try XCTUnwrap(row["device"]?.stringValue), written: try XCTUnwrap(row["written"]?.stringValue),
                 sha256: try XCTUnwrap(row["sha256"]?.stringValue))
    }

    private func strings(_ value: JSONValue?) throws -> [String] {
        try XCTUnwrap(value?.arrayValue).map { try XCTUnwrap($0.stringValue) }
    }

    private func pair(_ psk: [UInt8], _ otherPsk: [UInt8]? = nil) throws -> (P.Transport, P.Transport) {
        let initiator = try P.Handshake(initiator: true, psk: psk)
        let responder = try P.Handshake(initiator: false, psk: otherPsk ?? psk)
        _ = try responder.readMessage(try initiator.writeMessage())
        _ = try initiator.readMessage(try responder.writeMessage())
        return (try initiator.transport(), try responder.transport())
    }

    func testConstants() throws {
        XCTAssertEqual(vectors["protocol_name"]?.stringValue, String(decoding: P.protocolName, as: UTF8.self))
        XCTAssertEqual(vectors["prologue"]?.stringValue, hex(P.prologue))
        XCTAssertEqual(vectors["sync_key_info"]?.stringValue, hex(P.syncKeyInfo))
        XCTAssertEqual(vectors["max_chunk"]?.intValue, Int64(P.maxChunk))
    }

    func testNoiseReferenceVector() throws {
        let ref = try XCTUnwrap(vectors["noise_reference"]?.objectValue)
        let prologue = try unhex(ref, "prologue"), psk = try unhex(ref, "psk")
        let initiator = try P.Handshake(initiator: true, psk: psk, prologue: prologue, ephemeral: try unhex(ref, "init_ephemeral"))
        let responder = try P.Handshake(initiator: false, psk: psk, prologue: prologue, ephemeral: try unhex(ref, "resp_ephemeral"))
        let messages = try XCTUnwrap(ref["messages"]?.arrayValue).map { try strings($0) }
        XCTAssertEqual(hex(try initiator.writeMessage(SharedFixtures.hex(messages[0][0]))), messages[0][1])
        XCTAssertEqual(hex(try responder.readMessage(SharedFixtures.hex(messages[0][1]))), messages[0][0])
        XCTAssertEqual(hex(try responder.writeMessage(SharedFixtures.hex(messages[1][0]))), messages[1][1])
        XCTAssertEqual(hex(try initiator.readMessage(SharedFixtures.hex(messages[1][1]))), messages[1][0])
        XCTAssertEqual(hex(initiator.handshakeHash), ref["handshake_hash"]?.stringValue)
        XCTAssertEqual(hex(responder.handshakeHash), ref["handshake_hash"]?.stringValue)
        let sides = [try initiator.transport(), try responder.transport()]
        for index in 2..<messages.count {
            let turn = index % 2
            XCTAssertEqual(hex(try sides[turn].sealMessage(SharedFixtures.hex(messages[index][0]))), messages[index][1])
            XCTAssertEqual(hex(try sides[1 - turn].openMessage(SharedFixtures.hex(messages[index][1]))), messages[index][0])
        }
    }

    func testSyncKeysAndBeacons() throws {
        for row in try XCTUnwrap(vectors["sync_keys"]?.arrayValue).objects {
            XCTAssertEqual(hex(P.syncKey(vaultKey: try unhex(row, "vault_key"), sealedPrefix: try unhex(row, "sealed_prefix"))),
                           row["sync_key"]?.stringValue)
        }
        for row in try XCTUnwrap(vectors["beacons"]?.arrayValue).objects {
            let key = try unhex(row, "sync_key"), nonce = try unhex(row, "nonce"), tag = try unhex(row, "tag")
            XCTAssertEqual(hex(P.beaconTag(key: key, nonce: nonce)), row["tag"]?.stringValue)
            XCTAssertTrue(P.beaconMatches(key: key, nonce: nonce, tag: tag))
            XCTAssertFalse(P.beaconMatches(key: [UInt8](repeating: 0, count: 32), nonce: nonce, tag: tag))
        }
    }

    func testSessions() throws {
        for vector in try XCTUnwrap(vectors["sessions"]?.arrayValue).objects {
            let psk = try unhex(vector, "psk")
            let initiator = try P.Handshake(initiator: true, psk: psk, ephemeral: try unhex(vector, "init_ephemeral"))
            let responder = try P.Handshake(initiator: false, psk: psk, ephemeral: try unhex(vector, "resp_ephemeral"))
            let message1 = try initiator.writeMessage()
            XCTAssertEqual(hex(message1), vector["message1"]?.stringValue)
            XCTAssertEqual(try responder.readMessage(message1), [])
            let message2 = try responder.writeMessage()
            XCTAssertEqual(hex(message2), vector["message2"]?.stringValue)
            XCTAssertEqual(try initiator.readMessage(message2), [])
            XCTAssertEqual(hex(initiator.handshakeHash), vector["handshake_hash"]?.stringValue)
            let sides = ["initiator": try initiator.transport(), "responder": try responder.transport()]
            for row in try XCTUnwrap(vector["records"]?.arrayValue).objects {
                let from = try XCTUnwrap(row["from"]?.stringValue)
                let sender = try XCTUnwrap(sides[from])
                let receiver = try XCTUnwrap(sides[from == "initiator" ? "responder" : "initiator"])
                let kind = Int(try XCTUnwrap(row["kind"]?.intValue))
                let body = try row["body"] != nil ? unhex(row, "body") : pattern(Int(XCTUnwrap(row["pattern_length"]?.intValue)))
                let frames = try sender.sealRecord(kind: kind, body: body)
                if row["frames"] != nil {
                    XCTAssertEqual(hex(frames), row["frames"]?.stringValue)
                } else {
                    XCTAssertEqual(Int64(frames.count), row["frames_length"]?.intValue)
                    XCTAssertEqual(hex(Array(SHA256.hash(data: frames))), row["frames_sha256"]?.stringValue)
                }
                let input = reader(frames)
                let record = try receiver.openRecord(input.read)
                XCTAssertEqual(record.kind, kind)
                XCTAssertEqual(record.body, body)
                XCTAssertEqual(input.left(), 0)
            }
        }
    }

    func testWanted() throws {
        for vector in try XCTUnwrap(vectors["wanted"]?.arrayValue).objects {
            let mine = try XCTUnwrap(vector["mine"]?.arrayValue).objects.map(held)
            let theirs = try XCTUnwrap(vector["theirs"]?.arrayValue).objects.map(held)
            XCTAssertEqual(P.wanted(mine: mine, theirs: theirs, ownDevice: try XCTUnwrap(vector["own"]?.stringValue)),
                           try strings(vector["want"]), vector["about"]?.stringValue ?? "")
        }
    }

    func testInventoriesAndWants() throws {
        let inventories = try XCTUnwrap(vectors["inventories"]?.objectValue)
        for vector in try XCTUnwrap(inventories["valid"]?.arrayValue).objects {
            let expected = try XCTUnwrap(vector["copies"]?.arrayValue).objects.map(held)
            XCTAssertEqual(try P.decodeInventory(Array(try XCTUnwrap(vector["body"]?.stringValue).utf8)), expected)
            XCTAssertEqual(try P.decodeInventory(try P.encodeInventory(expected)), expected)
        }
        for body in try strings(inventories["invalid"]) {
            XCTAssertThrowsError(try P.decodeInventory(Array(body.utf8)), body)
        }
        let wants = try XCTUnwrap(vectors["wants"]?.objectValue)
        let offered = try XCTUnwrap(wants["offered"]?.arrayValue).objects.map(held)
        for vector in try XCTUnwrap(wants["valid"]?.arrayValue).objects {
            XCTAssertEqual(try P.decodeWant(Array(try XCTUnwrap(vector["body"]?.stringValue).utf8), offered: offered),
                           try strings(vector["want"]))
        }
        for body in try strings(wants["invalid"]) {
            XCTAssertThrowsError(try P.decodeWant(Array(body.utf8), offered: offered), body)
        }
        let b = String(repeating: "b", count: 16)
        XCTAssertEqual(try P.decodeWant(try P.encodeWant([b]), offered: offered), [b])
    }

    func testADeviceWithoutTheVaultFailsTheFirstMessage() throws {
        let initiator = try P.Handshake(initiator: true, psk: [UInt8](repeating: 1, count: 32))
        let responder = try P.Handshake(initiator: false, psk: [UInt8](repeating: 2, count: 32))
        XCTAssertThrowsError(try responder.readMessage(try initiator.writeMessage()))
    }

    func testTamperedCutAndReorderedRecordsAreRefused() throws {
        var (sender, receiver) = try pair([UInt8](repeating: 7, count: 32))
        var frames = try sender.sealRecord(kind: P.recordCopy, body: [UInt8](repeating: 0, count: 100_000))
        frames[10] ^= 1
        XCTAssertThrowsError(try receiver.openRecord(reader(frames).read))
        (sender, receiver) = try pair([UInt8](repeating: 7, count: 32))
        let whole = try sender.sealRecord(kind: P.recordCopy, body: [UInt8](repeating: 0, count: 100_000))
        XCTAssertThrowsError(try receiver.openRecord(reader(Array(whole.dropLast(5))).read))
        (sender, receiver) = try pair([UInt8](repeating: 8, count: 32))
        let first = try sender.sealRecord(kind: P.recordInventory, body: Array("{}".utf8))
        let second = try sender.sealRecord(kind: P.recordWant, body: Array("{}".utf8))
        XCTAssertThrowsError(try receiver.openRecord(reader(second + first).read))
    }

    func testOversizedRecords() throws {
        let (sender, receiver) = try pair([UInt8](repeating: 9, count: 32))
        XCTAssertThrowsError(try sender.sealRecord(kind: P.recordInventory, body: [UInt8](repeating: 0, count: P.maxListBytes + 1)))
        XCTAssertThrowsError(try sender.sealRecord(kind: P.recordDone, body: [1]))
        let length = UInt32(P.maxCopyBytes + 1)
        let header: [UInt8] = [UInt8(P.recordCopy), UInt8(length >> 24), UInt8((length >> 16) & 0xff),
                               UInt8((length >> 8) & 0xff), UInt8(length & 0xff)]
        let forged = try sender.sealMessage(header)
        XCTAssertThrowsError(try receiver.openRecord(reader([UInt8(forged.count >> 8), UInt8(forged.count & 0xff)] + forged).read))
    }

    func testInitiatorChoiceIsOneSided() {
        let a: [UInt8] = [0x7f] + [UInt8](repeating: 0, count: 15)
        let b: [UInt8] = [0x80] + [UInt8](repeating: 0, count: 15)
        XCTAssertTrue(P.initiates(own: a, peer: b))
        XCTAssertFalse(P.initiates(own: b, peer: a))
    }

    func testAcceptCopyRules() throws {
        let opened = try Vault.create(passphrase: "shared-passphrase", recoveryKey: "one two three four five six seven eight",
                                      items: [], n: 1 << 14).vault
        let other = try Vault.create(passphrase: "another-passphrase", recoveryKey: "one two three four five six seven eight",
                                     items: [], n: 1 << 14).vault
        let device = String(repeating: "b", count: 16)
        func blob(_ written: String, _ key: OpenVault) throws -> [UInt8] {
            try Vault.sealBytes(key, plaintext: try FolderSync.encode(DeviceCopy(device: device, written: written, entries: [], deleted: [:])))
        }
        let first = try blob("2026-12-01T10:00:00Z", opened)
        XCTAssertEqual(P.acceptCopy(first, opened: opened, device: device, current: nil)?.written, "2026-12-01T10:00:00Z")
        XCTAssertNil(P.acceptCopy(first, opened: opened, device: String(repeating: "c", count: 16), current: nil))
        XCTAssertNil(P.acceptCopy(try blob("2026-12-01T10:00:00Z", other), opened: opened, device: device, current: nil))
        let current = HeldCopy(device: device, written: "2026-12-01T10:00:00Z", sha256: P.sha256Hex(first))
        XCTAssertNil(P.acceptCopy(first, opened: opened, device: device, current: current))
        XCTAssertNotNil(P.acceptCopy(try blob("2026-12-01T10:00:01Z", opened), opened: opened, device: device, current: current))
        var tampered = first
        tampered[tampered.count - 1] ^= 1
        XCTAssertNil(P.acceptCopy(tampered, opened: opened, device: device, current: nil))
        XCTAssertEqual(try P.syncKey(opened), try P.syncKey(opened))
        XCTAssertNotEqual(try P.syncKey(opened), try P.syncKey(other))
    }
}
