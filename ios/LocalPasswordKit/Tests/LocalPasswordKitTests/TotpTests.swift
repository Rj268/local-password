import LocalPasswordKit
import XCTest

/// One-time codes against totp_vectors.json, which totp.py and TotpTest.kt also read.
final class TotpTests: XCTestCase {
    private var vectors: [String: JSONValue] = [:]

    override func setUpWithError() throws {
        vectors = try SharedFixtures.json("totp_vectors.json")
    }

    func testCodesMatchTheSharedVectors() throws {
        for item in try XCTUnwrap(vectors["codes"]?.arrayValue) {
            let object = try XCTUnwrap(item.objectValue)
            let setup = try XCTUnwrap(object["setup"]?.stringValue)
            let got = Totp.code(try Totp.parse(setup), at: try XCTUnwrap(object["time"]?.intValue))
            XCTAssertEqual(got.code, object["code"]?.stringValue, setup)
            XCTAssertEqual(Int64(got.secondsLeft), object["seconds_left"]?.intValue, setup)
        }
    }

    func testStoredFormIsNormalizedLikeTheOtherApps() throws {
        for item in try XCTUnwrap(vectors["stored"]?.arrayValue) {
            let object = try XCTUnwrap(item.objectValue)
            let input = try XCTUnwrap(object["input"]?.stringValue)
            XCTAssertEqual(try Totp.clean(input), object["stored"]?.stringValue, input)
        }
    }

    func testUnusableSetupKeysAreRejected() throws {
        for item in try XCTUnwrap(vectors["rejected"]?.arrayValue) {
            let text = try XCTUnwrap(item.stringValue)
            XCTAssertThrowsError(try Totp.parse(text), text)
            XCTAssertThrowsError(try Totp.clean(text), text)
        }
    }

    func testEntriesKeepTheKeyInExtras() throws {
        let key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        var site = SavedPassword(name: "Site", password: "secret")
        site.extras = ["other": .int(1)]
        let item = try Totp.withKey(site, setupKey: key.lowercased())
        XCTAssertEqual(item.extras, ["other": .int(1), "totp": .string(key)])
        XCTAssertNotNil(Totp.of(item))
        XCTAssertEqual(try Totp.withKey(item, setupKey: "  ").extras, ["other": .int(1)])
        var broken = SavedPassword(name: "Site", password: "secret")
        broken.extras = ["totp": .string("nope")]
        XCTAssertNil(Totp.of(broken))
        XCTAssertEqual(Totp.grouped("123456"), "123 456")
        XCTAssertEqual(Totp.grouped("12345678"), "1234 5678")
    }

    func testAnEditCanChangeTheKeyAndKeepsItOtherwise() throws {
        let key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        var items = [try Totp.withKey(SavedPassword(name: "Mail", password: "pw"), setupKey: key)]
        let edited = SavedPassword(name: "Mail", password: "pw", notes: "work")
        items = try Edits.update(items, previousName: "Mail", with: edited, now: "2026-12-13T09:00:00Z")
        XCTAssertEqual(Totp.text(items[0]), key)
        items = try Edits.update(items, previousName: "Mail", with: edited, twoStepKey: "", now: "2026-12-13T09:00:00Z")
        XCTAssertEqual(Totp.text(items[0]), "")
        XCTAssertThrowsError(try Edits.update(items, previousName: "Mail", with: edited, twoStepKey: "nope"))
    }
}
