import Foundation
import LocalPasswordKit
import XCTest

/// name_vectors.json and passkey_format_vectors.json, shared with the computer and Android.
final class SharedRuleTests: XCTestCase {
    func testNameRule() throws {
        let vectors = try SharedFixtures.json("name_vectors.json")
        for pair in vectors["same"]!.arrayValue! {
            let names = pair.arrayValue!.strings
            XCTAssertEqual(Entries.nameKey(names[0]), Entries.nameKey(names[1]), "\(names)")
        }
        for pair in vectors["different"]!.arrayValue! {
            let names = pair.arrayValue!.strings
            XCTAssertNotEqual(Entries.nameKey(names[0]), Entries.nameKey(names[1]), "\(names)")
        }
        let distinct = vectors["distinct"]!.objectValue!
        let renamed = Entries.distinctNames(distinct["names"]!.arrayValue!.strings.map { SavedPassword(name: $0, password: "x") })
        XCTAssertEqual(renamed.map(\.name), distinct["expect"]!.arrayValue!.strings)
        for item in decodeCases(vectors["decode"]!) {
            let read = try Entries.parse(item["plaintext"]!.stringValue!)
            let expected = item["expect"]!.arrayValue!.map { $0.arrayValue!.strings }
            XCTAssertEqual(read.map { [$0.name, $0.password] }, expected, item["why"]?.stringValue ?? "")
        }
    }

    /// "decode" is one case or a list of them.
    func decodeCases(_ value: JSONValue) -> [[String: JSONValue]] {
        if let one = value.objectValue { return [one] }
        return (value.arrayValue ?? []).objects
    }

    func testPasskeyRecords() throws {
        let vectors = try SharedFixtures.json("passkey_format_vectors.json")
        for item in vectors["valid"]!.arrayValue!.objects {
            XCTAssertEqual(Passkeys.isValid(item["passkey"]!), item["valid"] == .bool(true), item["why"]!.stringValue!)
        }
        for item in vectors["lists"]!.arrayValue!.objects {
            let ids = Passkeys.passkeys(in: item["extras"]!.objectValue!).compactMap { $0["credential_id"]?.stringValue }
            XCTAssertEqual(ids, item["credential_ids"]!.arrayValue!.strings, item["why"]!.stringValue!)
        }
        for item in vectors["passkey_only"]!.arrayValue!.objects {
            XCTAssertEqual(Passkeys.entryIsPasskeyOnly(item["entry"]!.objectValue!), item["passkey_only"] == .bool(true),
                           item["why"]!.stringValue!)
        }
    }
}
