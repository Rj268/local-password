import Foundation
import XCTest
@testable import LocalPasswordKit

/// CredentialExchange against credential_exchange_vectors.json, the cases the desktop and
/// Android apps check too.
final class CredentialExchangeTests: XCTestCase {
    private func entryJson(_ item: SavedPassword) -> JSONValue {
        .object([
            "name": .string(item.name),
            "password": .string(item.password),
            "username": .string(item.username),
            "url": .string(item.url),
            "notes": .string(item.notes),
            "category": .string(item.category),
            "favorite": .bool(item.favorite),
            "created": .string(item.created),
            "modified": .string(item.modified),
            "extras": .object(item.extras),
        ])
    }

    private func entry(_ object: [String: JSONValue]) -> SavedPassword {
        SavedPassword(
            name: object["name"]?.stringValue ?? "",
            password: object["password"]?.stringValue ?? "",
            username: object["username"]?.stringValue ?? "",
            url: object["url"]?.stringValue ?? "",
            notes: object["notes"]?.stringValue ?? "",
            category: object["category"]?.stringValue ?? "",
            favorite: object["favorite"]?.boolValue ?? false,
            archived: object["archived"]?.boolValue ?? false,
            created: object["created"]?.stringValue ?? "",
            modified: object["modified"]?.stringValue ?? "",
            extras: object["extras"]?.objectValue ?? [:])
    }

    func testImports() throws {
        let vectors = try SharedFixtures.json("credential_exchange_vectors.json")
        let now = vectors["now"]?.stringValue ?? ""
        for value in vectors["imports"]?.arrayValue ?? [] {
            let testCase = try XCTUnwrap(value.objectValue)
            let name = testCase["name"]?.stringValue ?? "?"
            let input = testCase["input"]?.stringValue ?? ""
            if let kind = testCase["error"]?.stringValue {
                XCTAssertThrowsError(try CredentialExchange.read(input, now: now), name) { error in
                    XCTAssertEqual((error as? CredentialExchangeError)?.kind, kind, name)
                }
                continue
            }
            let result = try CredentialExchange.read(input, now: now)
            XCTAssertEqual(.array(result.items.map(entryJson)), testCase["items"], name)
            XCTAssertEqual(
                .array(result.skipped.map { .array([.string($0.title), .string($0.reason)]) }), testCase["skipped"], name)
            XCTAssertEqual(.array(result.renamed.map { .array([.string($0.0), .string($0.1)]) }), testCase["renamed"], name)
            XCTAssertEqual(.object(result.notKept.mapValues { .int(Int64($0)) }), testCase["not_kept"], name)
        }
    }

    func testExports() throws {
        let vectors = try SharedFixtures.json("credential_exchange_vectors.json")
        let now = vectors["now"]?.stringValue ?? ""
        for value in vectors["exports"]?.arrayValue ?? [] {
            let testCase = try XCTUnwrap(value.objectValue)
            let name = testCase["name"]?.stringValue ?? "?"
            let entries = (testCase["entries"]?.arrayValue ?? []).compactMap { $0.objectValue }.map(entry)
            let account = try PasskeySigning.fromB64url(testCase["account_id"]?.stringValue ?? "")
            let header = CredentialExchange.exportHeader(entries, accountId: account, now: now)
            XCTAssertEqual(header, testCase["header"], name)
            let text = String(decoding: try header.encoded(), as: UTF8.self)
            let back = try CredentialExchange.read(text, now: now)
            XCTAssertEqual(.array(back.items.map(entryJson)), testCase["read_back"], name)
        }
    }

    /// The export vectors through Apple's transfer types and back read the same as the plain JSON.
    func testExportsThroughAppleTypes() throws {
        #if canImport(AuthenticationServices)
        guard #available(iOS 26.0, macOS 26.0, *) else { throw XCTSkip("Needs iOS 26 or macOS 26") }
        let vectors = try SharedFixtures.json("credential_exchange_vectors.json")
        let now = vectors["now"]?.stringValue ?? ""
        let date = Date(timeIntervalSince1970: TimeInterval(try XCTUnwrap(CredentialExchange.seconds(now))))
        for value in vectors["exports"]?.arrayValue ?? [] {
            let testCase = try XCTUnwrap(value.objectValue)
            let name = testCase["name"]?.stringValue ?? "?"
            let entries = (testCase["entries"]?.arrayValue ?? []).compactMap { $0.objectValue }.map(entry)
            let account = try PasskeySigning.fromB64url(testCase["account_id"]?.stringValue ?? "")
            let apple = try AppleCredentialExchange.exported(entries, accountId: account, now: date)
            XCTAssertEqual(apple.exporterRelyingPartyIdentifier, CredentialExchange.exporterRpId, name)
            let back = try CredentialExchange.read(try AppleCredentialExchange.json(from: apple), now: now)
            XCTAssertEqual(.array(back.items.map(entryJson)), testCase["read_back"], name)
            let plain = try CredentialExchange.read(
                String(decoding: try XCTUnwrap(testCase["header"]).encoded(), as: UTF8.self), now: now)
            XCTAssertEqual(back.notKept, plain.notKept, name)
            XCTAssertEqual(back.skipped.map(\.title), plain.skipped.map(\.title), name)
        }
        #else
        throw XCTSkip("AuthenticationServices is not available")
        #endif
    }

    func testTooManyItemsIsRefused() throws {
        let item: JSONValue = .object(["id": .string("aQ"), "title": .string("x"), "credentials": .array([])])
        let header: JSONValue = .object([
            "version": .object(["major": .int(1), "minor": .int(0)]),
            "accounts": .array([.object(["items": .array(Array(repeating: item, count: CredentialExchange.maxItems + 1))])]),
        ])
        let text = String(decoding: try header.encoded(), as: UTF8.self)
        XCTAssertThrowsError(try CredentialExchange.read(text)) { error in
            XCTAssertEqual((error as? CredentialExchangeError)?.kind, "too_many")
        }
    }
}
