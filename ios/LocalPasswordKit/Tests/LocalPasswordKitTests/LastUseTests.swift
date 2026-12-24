import XCTest
@testable import LocalPasswordKit

final class LastUseTests: XCTestCase {
    let before = "2026-01-01T00:00:00Z", now = "2026-12-23T09:30:00Z"

    private func passkey(_ id: String, lastUsed: String = "") -> JSONValue {
        .object(["credential_id": .string(id), "private_key": .string("AAAA"), "rp_id": .string("example.com"),
                 "algorithm": .int(-7), "last_used": .string(lastUsed)])
    }

    func testCopyingALoginChangesOnlyItsLastUse() {
        var mail = SavedPassword(name: "Mail", password: "first-password")
        mail.modified = before
        let bank = SavedPassword(name: "Bank", password: "second-password")
        let used = LastUse.ofLogins([mail, bank], ["Mail": now, "Gone": now])
        XCTAssertEqual(used[0].lastUsed, now)
        XCTAssertEqual(used[0].modified, before)
        XCTAssertEqual(used[1], bank)
        // A later use already saved, such as one another device synced, is kept.
        XCTAssertEqual(LastUse.ofLogins(used, ["Mail": before]), used)
        XCTAssertEqual(LastUse.ofLogins(used, [:]), used)
    }

    func testSigningInWithAPasskeyMarksItAndItsLogin() {
        var mail = SavedPassword(name: "Mail", password: "")
        mail.modified = before
        let unreadable = JSONValue.object(["credential_id": .string("AQID"), "future": .bool(true)])
        mail.extras = [Passkeys.passkeysKey: .array([passkey("AQID"), passkey("BAUG", lastUsed: before), unreadable])]
        let bank = SavedPassword(name: "Bank", password: "second-password")
        let used = LastUse.ofPasskey([mail, bank], credentialId: "AQID", at: now)
        XCTAssertEqual(used[0].extras[Passkeys.passkeysKey],
                       .array([passkey("AQID", lastUsed: now), passkey("BAUG", lastUsed: before), unreadable]))
        XCTAssertEqual(used[0].lastUsed, now)
        XCTAssertEqual(used[0].modified, before)
        XCTAssertEqual(used[1], bank)
        XCTAssertEqual(LastUse.ofPasskey(used, credentialId: "AQID", at: before), used)
        XCTAssertEqual(LastUse.ofPasskey(used, credentialId: "gone", at: now), used)
    }
}
