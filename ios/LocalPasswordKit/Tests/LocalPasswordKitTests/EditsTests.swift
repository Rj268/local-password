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
        items = try Edits.update(items, opened: items[0], with: edited, now: now)
        XCTAssertEqual(items[0].password, "second-password")
        XCTAssertEqual(items[0].username, "me@example.com")
        XCTAssertEqual(items[0].history, [PasswordRevision(password: "first-password", replacedAt: now)])
        XCTAssertEqual(items[0].created, "2026-01-01T00:00:00Z")
        XCTAssertEqual(items[0].modified, now)
        for number in 3...9 {
            edited = items[0]
            edited.password = "password-number-\(number)"
            items = try Edits.update(items, opened: items[0], with: edited, now: now)
        }
        XCTAssertEqual(items[0].history.count, Entries.maxPasswordHistory)
        XCTAssertEqual(items[0].history.first?.password, "password-number-8")
    }

    /// "é" can be one letter, or an "e" and an accent. To a website and the other apps these are two passwords.
    func testTwoSpellingsOfAnAccentAreTwoPasswords() throws {
        let one = "caf\u{E9}-caf\u{E9}"
        let other = "cafe\u{301}-cafe\u{301}"
        XCTAssertEqual(one, other, "Swift's == does not tell them apart")
        func bytes(_ items: [SavedPassword]) -> [[UInt8]] { items.map { Array($0.password.utf8) } }
        func history(_ item: SavedPassword) -> [[UInt8]] { item.history.map { Array($0.password.utf8) } }
        let opened = SavedPassword(name: "Mail", password: one)
        var edited = opened
        edited.password = other
        let saved = try Edits.update([opened], opened: opened, with: edited, now: now)
        XCTAssertEqual(bytes(saved), [Array(other.utf8)])
        XCTAssertEqual(history(saved[0]), [Array(one.utf8)])
        let third = try Edits.withChangedPassword(saved[0], "third", now: now)
        XCTAssertEqual(history(try Entries.parse(Entries.encode([third]))[0]), [Array(other.utf8), Array(one.utf8)])
        let restored = try VaultActions.restorePassword(saved, saved[0], saved[0].history[0], now: now)
        XCTAssertEqual(bytes(restored), [Array(one.utf8)])
        XCTAssertEqual(history(restored[0]), [Array(other.utf8)])
        let merged = VaultActions.merge([opened], [SavedPassword(name: "Mail", password: other)]).0
        XCTAssertEqual(bytes(merged), [Array(one.utf8), Array(other.utf8)])
    }

    func testEditingKeepsFieldsTheEditorDoesNotShow() throws {
        var saved = SavedPassword(name: "Mail", password: "first-password")
        saved.extras = ["totp": .object(["secret": .string("JBSWY3DPEHPK3PXP")])]
        var items = [saved]
        var edited = SavedPassword(name: "Mail (work)", password: "first-password")
        edited.notes = "work account"
        items = try Edits.update(items, opened: items[0], with: edited, now: now)
        XCTAssertEqual(items.count, 1)
        XCTAssertEqual(items[0].name, "Mail (work)")
        XCTAssertEqual(items[0].extras["totp"], saved.extras["totp"])
        XCTAssertTrue(items[0].history.isEmpty)
    }

    func testAnEditWritesOnlyWhatChangedInTheForm() throws {
        let opened = SavedPassword(name: "Shop", password: "old", username: "sam", url: "https://shop.example",
                                   notes: "note", category: "Shopping", created: "2024-01-01T00:00:00Z",
                                   extras: ["totp": .string("GEZDGNBVGY3TQOJQ"), "future": .string("1")])
        // What a sync saved while the form was open.
        var latest = try Edits.withChangedPassword(opened, "newer", now: "2026-12-13T09:00:00Z")
        latest.notes = "note from the laptop"
        latest.url = "https://shop.example/login"
        latest.archived = true
        latest.extras["future"] = .string("2")
        let other = SavedPassword(name: "Mail", password: "secret")

        var edited = opened
        edited.name = "Shop 2"
        edited.username = "sam@shop.example"
        edited.favorite = true
        let saved = try Edits.update([other, latest], opened: opened, with: edited, twoStepKey: "", now: now)
        XCTAssertEqual(saved.count, 2)
        XCTAssertEqual(saved[1], other)
        XCTAssertEqual([saved[0].name, saved[0].username, saved[0].password], ["Shop 2", "sam@shop.example", "newer"])
        XCTAssertEqual([saved[0].notes, saved[0].url], ["note from the laptop", "https://shop.example/login"])
        XCTAssertEqual([saved[0].favorite, saved[0].archived], [true, true])
        XCTAssertEqual([saved[0].category, saved[0].created], ["Shopping", "2024-01-01T00:00:00Z"])
        XCTAssertEqual(saved[0].extras, ["future": .string("2")], "the two-step key was removed in the form")
        XCTAssertEqual(saved[0].history.map(\.password), ["old"])

        edited = opened
        edited.password = "typed"
        let typed = try Edits.update([latest, other], opened: opened, with: edited, now: now)[0]
        XCTAssertEqual([typed.password] + typed.history.map(\.password), ["typed", "newer", "old"])
        XCTAssertEqual(typed.extras, latest.extras)
    }

    func testAFieldSavedOverItsLimitStaysAndBlocksNothingElse() throws {
        let long = SavedPassword(name: String(repeating: "n", count: 81), password: "old",
                                 username: String(repeating: "u", count: 201), url: String(repeating: "h", count: 501),
                                 notes: String(repeating: "\u{1F511}", count: 2002),
                                 category: String(repeating: "c", count: 41))
        XCTAssertEqual(try Entries.parse(try Entries.encode([long])), [long])
        XCTAssertEqual(try Entries.entry(from: try FolderSync.entryJson(long)), long)
        let changed = try Edits.withChangedPassword(long, "new", now: now)
        XCTAssertEqual([changed.name, changed.password, changed.notes], [long.name, "new", long.notes])
        var edited = changed
        edited.url = "https://a.example"
        let saved = try Edits.update([changed], opened: changed, with: edited, now: now)[0]
        XCTAssertEqual([saved.url, saved.notes, saved.username], ["https://a.example", long.notes, long.username])

        let fields: [(Int, WritableKeyPath<SavedPassword, String>)] = [
            (80, \.name), (200, \.username), (500, \.url), (2000, \.notes), (40, \.category),
        ]
        for (limit, field) in fields {
            var full = long
            full[keyPath: field] = String(repeating: "\u{1F511}", count: limit)
            XCTAssertEqual(try Edits.update([long], opened: long, with: full, now: now)[0][keyPath: field],
                           full[keyPath: field], "an emoji is one character")
            full[keyPath: field] += "\u{1F511}"
            XCTAssertThrowsError(try Edits.update([long], opened: long, with: full, now: now)) {
                XCTAssertTrue("\($0)".contains("\(limit) characters or fewer"), "\($0)")
            }
        }
    }

    func testRenamingOntoAnotherLoginIsRefused() throws {
        let items = [SavedPassword(name: "Mail", password: "first-password"),
                     SavedPassword(name: "Bank", password: "second-password")]
        var edited = items[0]
        edited.name = "bank"
        XCTAssertThrowsError(try Edits.update(items, opened: items[0], with: edited, now: now))
        let gone = SavedPassword(name: "Gone", password: "first-password")
        XCTAssertThrowsError(try Edits.update(items, opened: gone, with: edited, now: now))
        XCTAssertEqual(Edits.remove(items, name: "Mail").map(\.name), ["Bank"])
    }
}
