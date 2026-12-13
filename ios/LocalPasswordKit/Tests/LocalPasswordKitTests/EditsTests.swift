import LocalPasswordKit
import XCTest

final class EditsTests: XCTestCase {
    let now = "2026-12-13T09:30:00Z"

    func testTimesAreWrittenAsTheOtherAppsWriteThem() {
        XCTAssertEqual(Edits.utcNow(Date(timeIntervalSince1970: 1_797_154_200)), "2026-12-13T09:30:00Z")
    }

    func testAddingKeepsNamesUniqueIgnoringCase() throws {
        let items = try Edits.add([], SavedPassword(name: "Mail", password: "hunter2-hunter2"), now: now)
        XCTAssertEqual(items.first?.created, now)
        XCTAssertEqual(items.first?.modified, now)
        XCTAssertThrowsError(try Edits.add(items, SavedPassword(name: "MAIL", password: "other-password"), now: now))
        XCTAssertThrowsError(try Edits.add(items, SavedPassword(name: "Bank", password: "two\nlines"), now: now))
    }

    func testChangingThePasswordKeepsTheOldOneInHistory() throws {
        var items = try Edits.add([], SavedPassword(name: "Mail", password: "first-password"), now: "2026-01-01T00:00:00Z")
        var edited = items[0]
        edited.password = "second-password"
        edited.username = "me@example.com"
        items = try Edits.update(items, previousName: "Mail", with: edited, now: now)
        XCTAssertEqual(items[0].password, "second-password")
        XCTAssertEqual(items[0].username, "me@example.com")
        XCTAssertEqual(items[0].history, [PasswordRevision(password: "first-password", replacedAt: now)])
        XCTAssertEqual(items[0].created, "2026-01-01T00:00:00Z")
        XCTAssertEqual(items[0].modified, now)
        for number in 3...9 {
            edited = items[0]
            edited.password = "password-number-\(number)"
            items = try Edits.update(items, previousName: "Mail", with: edited, now: now)
        }
        XCTAssertEqual(items[0].history.count, Entries.maxPasswordHistory)
        XCTAssertEqual(items[0].history.first?.password, "password-number-8")
    }

    func testEditingKeepsFieldsTheEditorDoesNotShow() throws {
        var saved = SavedPassword(name: "Mail", password: "first-password")
        saved.extras = ["totp": .object(["secret": .string("JBSWY3DPEHPK3PXP")])]
        var items = [saved]
        var edited = SavedPassword(name: "Mail (work)", password: "first-password")
        edited.notes = "work account"
        items = try Edits.update(items, previousName: "Mail", with: edited, now: now)
        XCTAssertEqual(items.count, 1)
        XCTAssertEqual(items[0].name, "Mail (work)")
        XCTAssertEqual(items[0].extras["totp"], saved.extras["totp"])
        XCTAssertTrue(items[0].history.isEmpty)
    }

    func testRenamingOntoAnotherLoginIsRefused() throws {
        let items = [SavedPassword(name: "Mail", password: "first-password"),
                     SavedPassword(name: "Bank", password: "second-password")]
        var edited = items[0]
        edited.name = "bank"
        XCTAssertThrowsError(try Edits.update(items, previousName: "Mail", with: edited, now: now))
        XCTAssertThrowsError(try Edits.update(items, previousName: "Gone", with: edited, now: now))
        XCTAssertEqual(Edits.remove(items, name: "Mail").map(\.name), ["Bank"])
    }
}
