import LocalPasswordKit
import XCTest

/// Wi-Fi transfer version 2, against transfer_vectors.json, which the desktop and Android
/// tests also check.
final class TransferPakeTests: XCTestCase {
    private var vectors: [String: JSONValue]!

    override func setUpWithError() throws {
        vectors = try SharedFixtures.json("transfer_vectors.json")
    }

    private func hex(_ bytes: [UInt8]) -> String { SharedFixtures.hexString(bytes) }

    private func unhex(_ object: [String: JSONValue], _ key: String) throws -> [UInt8] {
        SharedFixtures.hex(try XCTUnwrap(object[key]?.stringValue, key))
    }

    func testExchangesMatchTheOtherApps() throws {
        XCTAssertEqual(vectors["ci"]?.stringValue, String(decoding: TransferPake.transferCI, as: UTF8.self))
        let cases = try XCTUnwrap(vectors["exchanges"]?.arrayValue).objects
        XCTAssertFalse(cases.isEmpty)
        for vector in cases {
            let code = try XCTUnwrap(vector["code"]?.stringValue)
            let sid = try unhex(vector, "sid")
            XCTAssertEqual(hex(TransferPake.generatorString(prs: Array(code.utf8), ci: TransferPake.transferCI, sid: sid)),
                           vector["generator_string"]?.stringValue)
            let generator = TransferPake.generator(code: code, sid: sid)
            XCTAssertEqual(hex(generator), vector["generator"]?.stringValue, code)
            let receiverScalar = try unhex(vector, "receiver_scalar")
            let receiver = TransferPake.x25519(receiverScalar, generator)
            let sender = TransferPake.x25519(try unhex(vector, "sender_scalar"), generator)
            XCTAssertEqual(hex(receiver), vector["receiver_point"]?.stringValue)
            XCTAssertEqual(hex(sender), vector["sender_point"]?.stringValue)
            let shared = TransferPake.x25519(receiverScalar, sender)
            XCTAssertEqual(hex(shared), vector["shared"]?.stringValue)
            let key = TransferPake.sessionKey(sid: sid, shared: shared, receiverPoint: receiver, senderPoint: sender)
            XCTAssertEqual(hex(key), vector["session_key"]?.stringValue)
            XCTAssertEqual(hex(TransferPake.senderTag(key)), vector["sender_tag"]?.stringValue)
            XCTAssertEqual(hex(TransferPake.receiverTag(key)), vector["receiver_tag"]?.stringValue)
            let payload = try unhex(vector, "payload")
            let sealed = try TransferPake.seal(key: key, sid: sid, payload: payload, nonce: try unhex(vector, "nonce"))
            XCTAssertEqual(hex(sealed), vector["sealed"]?.stringValue)
            XCTAssertEqual(try TransferPake.unseal(key: key, sid: sid, sealed: sealed), payload)
        }
    }

    func testTheDraftsOwnVectors() throws {
        let draft = try XCTUnwrap(vectors["draft"]?.objectValue)
        let sid = try unhex(draft, "sid")
        let ci = try unhex(draft, "ci")
        let prs = Array(try XCTUnwrap(draft["prs"]?.stringValue).utf8)
        XCTAssertEqual(hex(TransferPake.generatorString(prs: prs, ci: ci, sid: sid)), draft["generator_string"]?.stringValue)
        let generator = TransferPake.generator(prs: prs, sid: sid, ci: ci)
        XCTAssertEqual(hex(generator), draft["generator"]?.stringValue)
        let ya = try unhex(draft, "ya"), yb = try unhex(draft, "yb")
        let receiver = TransferPake.x25519(ya, generator)
        let sender = TransferPake.x25519(yb, generator)
        XCTAssertEqual(hex(receiver), draft["Ya"]?.stringValue)
        XCTAssertEqual(hex(sender), draft["Yb"]?.stringValue)
        let shared = TransferPake.x25519(ya, sender)
        XCTAssertEqual(hex(shared), draft["K"]?.stringValue)
        XCTAssertEqual(shared, TransferPake.x25519(yb, receiver))
        let key = TransferPake.sessionKey(sid: sid, shared: shared, receiverPoint: receiver, senderPoint: sender,
                                          receiverData: try unhex(draft, "ada"), senderData: try unhex(draft, "adb"))
        XCTAssertEqual(hex(key), draft["isk_ir"]?.stringValue)
        let scalar = try unhex(draft, "low_order_scalar")
        for point in try XCTUnwrap(draft["low_order"]?.arrayValue).objects {
            XCTAssertEqual(hex(TransferPake.x25519(scalar, try unhex(point, "u"))), point["q"]?.stringValue,
                           point["u"]?.stringValue ?? "")
        }
    }

    func testElligator2MatchesTheOtherApps() throws {
        let cases = try XCTUnwrap(vectors["elligator2"]?.arrayValue).objects
        XCTAssertFalse(cases.isEmpty)
        for vector in cases {
            XCTAssertEqual(hex(TransferPake.elligator2(try unhex(vector, "field_element"))), vector["u"]?.stringValue,
                           vector["field_element"]?.stringValue ?? "")
        }
    }

    func testLowOrderPointsGiveNoSharedKey() throws {
        for point in try XCTUnwrap(vectors["low_order_points"]?.arrayValue).strings {
            XCTAssertEqual(TransferPake.x25519([UInt8](repeating: 0x11, count: 32), SharedFixtures.hex(point)),
                           [UInt8](repeating: 0, count: 32), point)
        }
    }

    func testATamperedVaultIsRefused() throws {
        let key = [UInt8](repeating: 7, count: 64), sid = [UInt8](repeating: 3, count: 16)
        var sealed = try TransferPake.seal(key: key, sid: sid, payload: Array("LPV2 vault".utf8))
        sealed[sealed.count - 1] ^= 1
        XCTAssertThrowsError(try TransferPake.unseal(key: key, sid: sid, sealed: sealed))
        XCTAssertThrowsError(try TransferPake.unseal(key: key, sid: sid, sealed: [1, 2, 3]))
    }
}
