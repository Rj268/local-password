import LocalPasswordKit
import XCTest

/// Setting up website codes against code_vectors.json, which test_website_codes.py and
/// WebsiteCodesTest.kt also read.
final class WebsiteCodesTests: XCTestCase {
    private let key = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
    private let other = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    private let now = "2026-12-24T10:00:00Z"
    private var vectors: [String: JSONValue] = [:]

    override func setUpWithError() throws {
        vectors = try SharedFixtures.json("code_vectors.json")
    }

    private func cases(_ section: String) throws -> [[String: JSONValue]] {
        try XCTUnwrap(vectors[section]?.arrayValue).objects
    }

    private func text(_ row: [String: JSONValue], _ name: String) -> String { row[name]?.stringValue ?? "" }

    private func setup(_ row: [String: JSONValue]) -> CodeSetup {
        CodeSetup(stored: text(row, "stored"), issuer: text(row, "issuer"), account: text(row, "account"))
    }

    private func items(_ row: [String: JSONValue]) throws -> [SavedPassword] {
        try XCTUnwrap(row["items"]?.arrayValue).objects.map { item in
            SavedPassword(name: text(item, "name"), password: "secret", username: text(item, "username"),
                          url: text(item, "url"), archived: item["archived"] == .bool(true),
                          extras: item["extras"]?.objectValue ?? [:])
        }
    }

    private func codeOnly(_ name: String = "Forum", _ code: String? = nil) -> SavedPassword {
        SavedPassword(name: name, password: "", extras: ["totp": .string(code ?? key)])
    }

    func testReadingCodes() throws {
        let rows = try cases("read")
        XCTAssertGreaterThanOrEqual(rows.count, 30)
        for row in rows {
            let why = text(row, "why")
            let expect = try XCTUnwrap(row["expect"]?.objectValue)
            if let error = expect["error"]?.stringValue {
                XCTAssertThrowsError(try WebsiteCodes.read(text(row, "text")), why) { thrown in
                    XCTAssertEqual((thrown as? VaultError)?.message, error, why)
                }
                continue
            }
            let found = try WebsiteCodes.read(text(row, "text"))
            if let wanted = expect["setup"]?.objectValue {
                XCTAssertEqual(found, .setup(setup(wanted)), why)
            } else {
                let wanted = try XCTUnwrap(expect["export"]?.objectValue)
                XCTAssertEqual(found, .export(CodeExport(
                    setups: try XCTUnwrap(wanted["setups"]?.arrayValue).objects.map(setup),
                    skipped: Int(wanted["skipped"]?.intValue ?? -1), batchId: wanted["batch_id"]?.intValue ?? -1,
                    index: Int(wanted["index"]?.intValue ?? -1), size: Int(wanted["size"]?.intValue ?? -1))), why)
            }
        }
    }

    func testChoosingALogin() throws {
        for row in try cases("match") {
            let why = text(row, "why")
            let saved = try items(row)
            let code = CodeSetup(stored: key, issuer: text(row, "issuer"), account: text(row, "account"))
            XCTAssertEqual(WebsiteCodes.suggested(for: code, in: saved)?.name, row["suggested"]?.stringValue, why)
            XCTAssertEqual(WebsiteCodes.logins(for: code, in: saved).map(\.name), row["order"]?.arrayValue?.strings, why)
            XCTAssertEqual(WebsiteCodes.newLoginName(for: code, in: saved), text(row, "new_name"), why)
        }
    }

    func testPlacingMany() throws {
        for row in try cases("place") {
            let saved = try items(row)
            let placed = try WebsiteCodes.place(try XCTUnwrap(row["setups"]?.arrayValue).objects.map(setup), in: saved)
            let expect = try XCTUnwrap(row["expect"]?.arrayValue).objects
            XCTAssertEqual(placed.map(\.name), expect.map { text($0, "name") })
            XCTAssertEqual(placed.map(\.setup.stored), expect.map { text($0, "stored") })
            XCTAssertEqual(placed.map(\.isNew), expect.map { $0["is_new"] == .bool(true) })
            XCTAssertEqual(placed.map(\.already), expect.map { $0["already"] == .bool(true) })
            let result = try WebsiteCodes.saving(placed, in: saved, now: now)
            for place in placed {
                XCTAssertEqual(result.first { $0.name == place.name }.map(Totp.text), place.setup.stored)
            }
            XCTAssertEqual(result.count, saved.count + placed.filter(\.isNew).count)
        }
    }

    func testFileLevels() throws {
        for row in try cases("level") {
            let entries = try XCTUnwrap(row["entries"]?.arrayValue).objects
            XCTAssertEqual(Int64(SignIn.fileLevel(entries)), row["level"]?.intValue, text(row, "why"))
        }
    }

    func testSplitExportsArePutTogetherInOrder() {
        func part(_ index: Int) -> CodeExport {
            CodeExport(setups: [CodeSetup(stored: key, issuer: "\(index)")], batchId: 5, index: index, size: 3)
        }
        var progress = ExportProgress()
        for index in [2, 0, 0] { progress.add(part(index)) }
        XCTAssertFalse(progress.isComplete)
        XCTAssertEqual(progress.missing, 1)
        progress.add(part(1))
        XCTAssertTrue(progress.isComplete)
        XCTAssertEqual(progress.setups.map(\.issuer), ["0", "1", "2"])
        progress.add(CodeExport(setups: [CodeSetup(stored: key, issuer: "new")], skipped: 1, batchId: 6))
        XCTAssertEqual(progress.setups.map(\.issuer), ["new"])
        XCTAssertEqual(progress.skipped, 1)
        XCTAssertTrue(progress.isComplete)
    }

    func testACodeIsSavedInTheChosenOrANewLogin() throws {
        let saved = [SavedPassword(name: "Bank", password: "a"), SavedPassword(name: "GitHub", password: "b", notes: "n")]
        let code = CodeSetup(stored: key, issuer: "GitHub", account: "alex")
        let changed = try WebsiteCodes.saving(code, into: "GitHub", in: saved, now: now)
        XCTAssertEqual(changed.name, "GitHub")
        XCTAssertEqual(changed.items.map(\.name), ["GitHub", "Bank"])
        XCTAssertEqual([changed.items[0].password, changed.items[0].notes, changed.items[0].modified], ["b", "n", now])
        XCTAssertEqual(Totp.text(changed.items[0]), key)
        let added = try WebsiteCodes.saving(code, into: nil, in: saved, now: now)
        XCTAssertEqual(added.name, "GitHub (2)")
        XCTAssertTrue(SignIn.isCodeOnly(added.items[0]))
        XCTAssertEqual(added.items[0].username, "alex")
        XCTAssertThrowsError(try WebsiteCodes.saving(code, into: "Gone", in: saved, now: now))
    }

    func testALinkWithVeryLongNamesStillFits() throws {
        let link = WebsiteCodes.makeLink(secret: Array(repeating: 7, count: 60), issuer: String(repeating: "é", count: 80),
                                         account: String(repeating: "é", count: 200))
        XCTAssertLessThanOrEqual(link.count, Totp.maxLength)
        XCTAssertNoThrow(try Totp.parse(link))
    }

    func testTheCodesList() {
        let code: [String: JSONValue] = ["totp": .string(key)]
        let saved = [
            codeOnly("b"), SavedPassword(name: "a", password: "x", extras: code), SavedPassword(name: "c", password: "x"),
            SavedPassword(name: "d", password: "x", archived: true, extras: code),
            SavedPassword(name: "e", password: "x", extras: ["totp": .string("bad")]),
        ]
        XCTAssertEqual(WebsiteCodes.codeLogins(saved).map(\.name), ["a", "b"])
    }

    func testTheVaultVersionRisesOnlyWhenNeeded() throws {
        let both = SavedPassword(name: "Mail", password: "secret", extras: ["totp": .string(key)])
        XCTAssertEqual(try JSONValue.parse(try Entries.encode([both])).objectValue?["version"], .int(2))
        XCTAssertEqual(try JSONValue.parse(try Entries.encode([both, codeOnly()])).objectValue?["version"], .int(4))
    }

    func testAnImportNeverLosesADifferentCode() {
        XCTAssertEqual(VaultActions.merge([codeOnly()], [codeOnly()]).0.count, 1)
        let both = VaultActions.merge([codeOnly()], [codeOnly("Forum", other)]).0
        XCTAssertEqual(both.map(\.name), ["Forum", "Forum (imported)"])
        XCTAssertEqual(both.map(Totp.text), [key, other])
    }

    func testAPictureWithSeveralCodesGivesTheOneForSignIn() throws {
        let link = "otpauth://totp/Shop:sam?secret=\(key)&issuer=Shop"
        guard case .setup(let setup) = try WebsiteCodes.pick(["WIFI:S:home;;", "https://example.com", link]) else {
            return XCTFail("Not read as one code.")
        }
        XCTAssertEqual(setup.issuer, "Shop")
        XCTAssertThrowsError(try WebsiteCodes.pick(["otpauth://hotp/Shop?secret=\(key)&counter=1", "https://example.com"])) {
            XCTAssertTrue("\($0)".contains("counter-based"))
        }
        XCTAssertThrowsError(try WebsiteCodes.pick([key])) { XCTAssertTrue("\($0)".contains("not for two-factor")) }
    }
}
