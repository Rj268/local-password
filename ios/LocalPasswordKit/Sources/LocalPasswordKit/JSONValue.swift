import Foundation

/// A JSON value that keeps whole numbers apart from fractions and booleans, as the
/// vault format needs ("version" must be the whole number 2 or 3, not 2.5 or true).
/// Entries keep the keys this version does not know as JSONValue, so they are written
/// back unchanged.
public indirect enum JSONValue: Equatable {
    case null
    case bool(Bool)
    case int(Int64)
    case double(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    /// From what JSONSerialization returns.
    public init(any value: Any) throws {
        switch value {
        case is NSNull:
            self = .null
        case let number as NSNumber:
            if CFGetTypeID(number) == CFBooleanGetTypeID() {
                self = .bool(number.boolValue)
            } else if CFNumberIsFloatType(number as CFNumber) {
                self = .double(number.doubleValue)
            } else {
                self = .int(number.int64Value)
            }
        case let text as String:
            self = .string(text)
        case let list as [Any]:
            self = .array(try list.map { try JSONValue(any: $0) })
        case let object as [String: Any]:
            var result: [String: JSONValue] = [:]
            for (key, item) in object { result[key] = try JSONValue(any: item) }
            self = .object(result)
        default:
            throw VaultError.damaged
        }
    }

    /// For JSONSerialization.
    public var any: Any {
        switch self {
        case .null: return NSNull()
        case .bool(let value): return value
        case .int(let value): return NSNumber(value: value)
        case .double(let value): return NSNumber(value: value)
        case .string(let value): return value
        case .array(let list): return list.map { $0.any }
        case .object(let object): return object.mapValues { $0.any }
        }
    }

    public static func parse(_ data: Data) throws -> JSONValue {
        let value: Any
        do {
            value = try JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed])
        } catch {
            throw VaultError.damaged
        }
        return try JSONValue(any: value)
    }

    /// Compact JSON with sorted keys, so the same entries always give the same bytes.
    public func encoded() throws -> Data {
        try JSONSerialization.data(withJSONObject: any, options: [.sortedKeys, .withoutEscapingSlashes, .fragmentsAllowed])
    }

    public var stringValue: String? {
        if case .string(let value) = self { return value }
        return nil
    }

    public var objectValue: [String: JSONValue]? {
        if case .object(let value) = self { return value }
        return nil
    }

    public var arrayValue: [JSONValue]? {
        if case .array(let value) = self { return value }
        return nil
    }

    public var intValue: Int64? {
        if case .int(let value) = self { return value }
        return nil
    }

    /// A number, whether JSON wrote it with a decimal point or not.
    public var doubleValue: Double? {
        switch self {
        case .double(let value): return value
        case .int(let value): return Double(value)
        default: return nil
        }
    }

    public var boolValue: Bool? {
        if case .bool(let value) = self { return value }
        return nil
    }
}
