import Foundation
import LocalPasswordKit

/// The test files the desktop and Android tests already use, read from the repository,
/// so all three apps are checked against the same cases.
enum SharedFixtures {
    static let root = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent()  // LocalPasswordKitTests
        .deletingLastPathComponent()  // Tests
        .deletingLastPathComponent()  // LocalPasswordKit
        .deletingLastPathComponent()  // ios
        .deletingLastPathComponent()  // repository
    static let resources = root.appendingPathComponent("android/vault/src/test/resources")

    static func bytes(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: resources.appendingPathComponent(name)))
    }

    static func json(_ name: String) throws -> [String: JSONValue] {
        guard let object = try JSONValue.parse(Data(contentsOf: resources.appendingPathComponent(name))).objectValue else {
            throw VaultError.damaged
        }
        return object
    }

    static func hex(_ text: String) -> [UInt8] {
        var bytes: [UInt8] = []
        var index = text.startIndex
        while index < text.endIndex {
            let next = text.index(index, offsetBy: 2)
            bytes.append(UInt8(text[index..<next], radix: 16)!)
            index = next
        }
        return bytes
    }

    static func hexString(_ bytes: [UInt8]) -> String {
        bytes.map { String(format: "%02x", $0) }.joined()
    }
}

extension Array where Element == JSONValue {
    var objects: [[String: JSONValue]] { compactMap(\.objectValue) }
    var strings: [String] { compactMap(\.stringValue) }
}
