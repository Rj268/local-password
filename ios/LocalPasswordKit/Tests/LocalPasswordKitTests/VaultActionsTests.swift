import LocalPasswordKit
import XCTest

/// CSV import and export and merging, checked against import_vectors.json and
/// csv_export_vectors.json, which the computer and Android tests also use.
final class VaultActionsTests: XCTestCase {
    private func pairs(_ value: JSONValue?) -> [[String]] {
        (value?.arrayValue ?? []).map { $0.arrayValue?.strings ?? [] }
    }

    func testCsvRowsSkippedAndRenamed() throws {
        let vectors = try SharedFixtures.json("import_vectors.json")
        for key in ["csv", "csv_blank_rows"] {
            let item = try XCTUnwrap(vectors[key]?.objectValue)
            let parsed = try VaultActions.readCsv(try XCTUnwrap(item["text"]?.stringValue))
            XCTAssertEqual(parsed.items.map(\.name), item["names"]?.arrayValue?.strings, key)
            let skipped = (item["skipped"]?.arrayValue ?? []).map { row -> String in
                let cells = row.arrayValue ?? []
                return "\(cells.first?.intValue ?? 0) \(cells.last?.stringValue ?? "")"
            }
            XCTAssertEqual(parsed.skipped.map { "\($0.row) \($0.reason)" }, skipped, key)
            XCTAssertEqual(parsed.renamed.map { [$0.0, $0.1] }, pairs(item["renamed"]), key)
        }
    }

    func testPasswordsAreKeptExactlyAsTheFileHasThem() throws {
        let item = try XCTUnwrap(try SharedFixtures.json("import_vectors.json")["csv_exact_passwords"]?.objectValue)
        let parsed = try VaultActions.readCsv(try XCTUnwrap(item["text"]?.stringValue))
        XCTAssertEqual(parsed.items.map { [$0.name, $0.password] }, pairs(item["passwords"]))
        XCTAssertEqual(parsed.skipped.map(\.row), [5])
        XCTAssertEqual(parsed.skipped.map(\.reason), [SkippedRow.noPassword])
        let padded = try VaultActions.readCsv(try XCTUnwrap(item["padded_text"]?.stringValue))
        XCTAssertEqual(padded.items.map { [$0.name, $0.password] }, pairs(item["padded_passwords"]))
    }

    func testInvalidFieldsSayWhatWasWrong() throws {
        let vectors = try SharedFixtures.json("import_vectors.json")
        let parsed = try VaultActions.readCsv(try XCTUnwrap(vectors["csv"]?.objectValue?["text"]?.stringValue))
        let invalid = parsed.skipped.filter { $0.reason == SkippedRow.invalidField }
        XCTAssertEqual(invalid.count, 1)
        XCTAssertFalse(invalid[0].detail.isEmpty)
    }

    func testMergeReport() throws {
        let vectors = try SharedFixtures.json("import_vectors.json")
        let item = try XCTUnwrap(vectors["merge"]?.objectValue)
        let incoming = try VaultActions.readCsv(try XCTUnwrap(vectors["csv"]?.objectValue?["text"]?.stringValue)).items
        let local = pairs(item["local"]).map { SavedPassword(name: $0[0], password: $0[1]) }
        let (merged, report) = VaultActions.merge(local, incoming)
        XCTAssertEqual(merged.map { [$0.name, $0.password] }, pairs(item["expect"]))
        XCTAssertEqual(report.added, Int(item["added"]?.intValue ?? -1))
        XCTAssertEqual(report.matched, Int(item["matched"]?.intValue ?? -1))
        XCTAssertEqual(report.renamed.map { [$0.0, $0.1] }, pairs(item["renamed"]))
    }

    func testTwoAccountsUnderOneNameAreBothKept() throws {
        let item = try XCTUnwrap(try SharedFixtures.json("import_vectors.json")["merge_accounts"]?.objectValue)
        func logins(_ key: String) -> [SavedPassword] {
            pairs(item[key]).map { SavedPassword(name: $0[0], password: $0[1], username: $0[2]) }
        }
        let (merged, report) = VaultActions.merge(logins("local"), logins("incoming"))
        XCTAssertEqual(merged, logins("expect"))
        XCTAssertEqual(report.added, Int(item["added"]?.intValue ?? -1))
        XCTAssertEqual(report.matched, Int(item["matched"]?.intValue ?? -1))
        XCTAssertEqual(report.renamed.map { [$0.0, $0.1] }, pairs(item["renamed"]))
        let (again, second) = VaultActions.merge(merged, logins("incoming"))
        XCTAssertEqual(again, merged)
        XCTAssertEqual([second.added, second.matched, second.renamed.count], [0, logins("incoming").count, 0])
    }

    func testMergeRenamesEachClash() {
        let (merged, report) = VaultActions.merge(
            [SavedPassword(name: "A", password: "1")],
            [SavedPassword(name: "a", password: "2"), SavedPassword(name: "A", password: "1"),
             SavedPassword(name: "A", password: "3")])
        XCTAssertEqual(merged.map(\.name), ["A", "a (imported)", "A (imported 2)"])
        XCTAssertEqual(report.renamed.count, 2)
        XCTAssertEqual(report.matched, 1)
    }

    func testMergeFillsInTheMatchingLogin() {
        let local = SavedPassword(name: "Mail", password: "same", modified: "2026-01-01T00:00:00Z",
                                  history: [PasswordRevision(password: "old", replacedAt: "x")])
        let incoming = SavedPassword(name: "mail", password: "same", username: "ada", url: "https://mail.example",
                                     favorite: true, modified: "2026-02-01T00:00:00Z",
                                     history: [PasswordRevision(password: "same"), PasswordRevision(password: "older")])
        let (merged, _) = VaultActions.merge([local], [incoming])
        XCTAssertEqual(merged.count, 1)
        XCTAssertEqual(merged[0].name, "Mail")
        XCTAssertEqual(merged[0].username, "ada")
        XCTAssertEqual(merged[0].url, "https://mail.example")
        XCTAssertTrue(merged[0].favorite)
        XCTAssertEqual(merged[0].modified, "2026-02-01T00:00:00Z")
        XCTAssertEqual(merged[0].history.map(\.password), ["old", "older"])
    }

    func testCsvExport() throws {
        let vectors = try SharedFixtures.json("csv_export_vectors.json")
        for row in vectors["cells"]?.arrayValue?.objects ?? [] {
            XCTAssertEqual(VaultActions.spreadsheetSafeCell(row["value"]!.stringValue!), row["safe"]!.stringValue!)
        }
        let items = (vectors["entries"]?.arrayValue?.objects ?? []).map { row in
            SavedPassword(name: row["name"]!.stringValue!, password: row["password"]!.stringValue!,
                          username: row["username"]!.stringValue!, url: row["url"]!.stringValue!,
                          notes: row["notes"]!.stringValue!, category: row["category"]!.stringValue!)
        }
        XCTAssertEqual(try VaultActions.formatCsv(items), vectors["export"]?.stringValue)
        XCTAssertEqual(try VaultActions.formatCsv(items, spreadsheetSafe: true), vectors["safe_export"]?.stringValue)
        XCTAssertThrowsError(try VaultActions.formatCsv([]))
    }

    func testExportReadsBack() throws {
        let items = [SavedPassword(name: "Quote \"me\", please", password: "p,w", username: "ada",
                                   notes: "one\r\ntwo", category: "Work")]
        let parsed = try VaultActions.readCsv(try VaultActions.formatCsv(items), now: "2026-01-01T00:00:00Z")
        XCTAssertEqual(parsed.items.map(\.name), ["Quote \"me\", please"])
        XCTAssertEqual(parsed.items.map(\.password), ["p,w"])
        XCTAssertEqual(parsed.items.map(\.category), ["Work"])
    }

    func testCsvErrors() {
        XCTAssertThrowsError(try VaultActions.readCsv("\u{FEFF}  \n"))
        XCTAssertThrowsError(try VaultActions.readCsv("name,url\nA,https://a.example\n"))
        XCTAssertThrowsError(try VaultActions.readCsv("name,password\nA,\n"))
    }

    func testDuplicate() throws {
        let original = SavedPassword(name: "Mail", password: "pw", archived: true, lastUsed: "2026-01-01T00:00:00Z",
                                     history: [PasswordRevision(password: "old")])
        let items = try VaultActions.duplicate([original, SavedPassword(name: "mail (copy)", password: "x")],
                                               original, now: "2026-03-01T00:00:00Z")
        XCTAssertEqual(items.map(\.name), ["Mail (copy 2)", "Mail", "mail (copy)"])
        XCTAssertFalse(items[0].archived)
        XCTAssertEqual(items[0].lastUsed, "")
        XCTAssertTrue(items[0].history.isEmpty)
        XCTAssertEqual(items[0].created, "2026-03-01T00:00:00Z")
        XCTAssertThrowsError(try VaultActions.duplicate([], original))
    }

    func testRestorePassword() throws {
        let item = SavedPassword(name: "Mail", password: "new",
                                 history: [PasswordRevision(password: "old", replacedAt: "2026-01-01T00:00:00Z")])
        let items = try VaultActions.restorePassword([item], item, item.history[0], now: "2026-04-01T00:00:00Z")
        XCTAssertEqual(items[0].password, "old")
        XCTAssertEqual(items[0].history.map(\.password), ["new"])
        let other = PasswordRevision(password: "older", replacedAt: "2025-01-01T00:00:00Z")
        XCTAssertThrowsError(try VaultActions.restorePassword([item], item, other))
    }

    func testSorting() {
        let items = [
            SavedPassword(name: "beta", password: "1", modified: "2026-01-02T00:00:00Z"),
            SavedPassword(name: "Alpha", password: "1", favorite: true),
            SavedPassword(name: "gamma", password: "1", lastUsed: "2026-05-01T00:00:00Z"),
            SavedPassword(name: "delta", password: "1", modified: "2026-03-01T00:00:00Z",
                          lastUsed: "2026-04-01T00:00:00Z"),
        ]
        XCTAssertEqual(VaultActions.sorted(items, by: .name).map(\.name), ["Alpha", "beta", "delta", "gamma"])
        // Name is plain A to Z: a favorite or a login that needs a look does not jump ahead.
        let zed = SavedPassword(name: "Zed", password: "1", favorite: true)
        XCTAssertEqual(VaultActions.sorted(items + [zed], by: .name).map(\.name), ["Alpha", "beta", "delta", "gamma", "Zed"])
        XCTAssertEqual(VaultActions.sorted(items, by: .attention).map(\.name), ["Alpha", "beta", "delta", "gamma"])
        XCTAssertEqual(VaultActions.sorted(items, by: .attention, needsAttention: { $0.name == "gamma" }).map(\.name),
                       ["gamma", "Alpha", "beta", "delta"])
        XCTAssertEqual(VaultActions.sorted(items, by: .recent).map(\.name), ["gamma", "delta", "Alpha", "beta"])
        XCTAssertEqual(VaultActions.sorted(items, by: .changed).map(\.name), ["delta", "beta", "Alpha", "gamma"])
    }

    func testCategories() {
        let items = [SavedPassword(name: "a", password: "1", category: "Work"),
                     SavedPassword(name: "b", password: "1", category: "work"),
                     SavedPassword(name: "c", password: "1", category: "Bank"),
                     SavedPassword(name: "d", password: "1")]
        XCTAssertEqual(VaultActions.categories(items), ["Bank", "Work"])
    }

    func testDeletePasskey() throws {
        let passkey = { (id: String) -> JSONValue in
            .object(["credential_id": .string(id), "rp_id": .string("example.com"), "user_handle": .string("dXNlcg"),
                     "user_name": .string("ada"), "private_key": .string("AAAA"), "algorithm": .int(-7),
                     "created": .string("2026-01-01T00:00:00Z")])
        }
        let both = SavedPassword(name: "Site", password: "pw",
                                 extras: [Passkeys.passkeysKey: .array([passkey("AQ"), passkey("Ag")])])
        let items = try VaultActions.deletePasskey([both], loginName: "Site", credentialId: "AQ",
                                                   now: "2026-06-01T00:00:00Z")
        XCTAssertEqual(Passkeys.passkeys(in: items[0].extras).compactMap { $0["credential_id"]?.stringValue }, ["Ag"])
        XCTAssertNotNil(items[0].extras[Passkeys.deletedKey])

        let only = SavedPassword(name: "Only", password: "", extras: [Passkeys.passkeysKey: .array([passkey("AQ")])])
        XCTAssertTrue(try VaultActions.deletePasskey([only], loginName: "Only", credentialId: "AQ").isEmpty)
        // A website code is worth keeping the login for.
        var withCode = only
        withCode.extras["totp"] = .string("JBSWY3DPEHPK3PXP")
        let kept = try VaultActions.deletePasskey([withCode], loginName: "Only", credentialId: "AQ")
        XCTAssertEqual(kept.map(\.name), ["Only"])
    }
}
