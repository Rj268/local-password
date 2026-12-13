/// Passkeys saved with a login, as passkeys.py and Passkeys.kt store and check them
/// (docs/PASSKEYS.md), checked against the same passkey_format_vectors.json.
/// Only what reading and writing a vault needs is here; merging comes with sync.
public enum Passkeys {
    public static let passkeysKey = "passkeys"
    public static let deletedKey = "passkeys_deleted"
    public static let es256 = -7
    static let maxTextLength = 200
    static let maxRpIdLength = 253
    static let maxIdLength = 1366
    static let maxKeyLength = 4096
    static let textFields = ["rp_name", "user_name", "user_display_name", "created", "last_used"]

    static func isBase64Url(_ value: JSONValue?, limit: Int) -> Bool {
        guard let text = value?.stringValue, !text.isEmpty, text.unicodeScalars.count <= limit else { return false }
        return text.unicodeScalars.allSatisfy { scalar in
            switch scalar {
            case "A"..."Z", "a"..."z", "0"..."9", "-", "_": return true
            default: return false
            }
        }
    }

    /// True for a passkey this version can list; a malformed one is ignored, not an error.
    public static func isValid(_ value: JSONValue) -> Bool {
        guard let passkey = value.objectValue else { return false }
        guard isBase64Url(passkey["credential_id"], limit: maxIdLength) else { return false }
        guard isBase64Url(passkey["private_key"], limit: maxKeyLength) else { return false }
        guard let rpId = passkey["rp_id"]?.stringValue, !rpId.isEmpty,
              rpId.unicodeScalars.count <= maxRpIdLength, rpId == rpId.lowercased() else { return false }
        if rpId.unicodeScalars.contains(where: { $0.properties.isWhitespace || $0 == "/" || $0 == ":" }) { return false }
        guard case .int = passkey["algorithm"] else { return false }
        if let handle = passkey["user_handle"], handle != .string(""), !isBase64Url(handle, limit: maxIdLength) {
            return false
        }
        for key in textFields {
            guard let field = passkey[key] else { continue }
            guard let text = field.stringValue else { return false }
            if text.unicodeScalars.count > maxTextLength { return false }
            if text.unicodeScalars.contains(where: { $0 == "\n" || $0 == "\r" }) { return false }
        }
        return true
    }

    /// The valid passkeys in an entry's extras, the first one per credential_id.
    public static func passkeys(in extras: [String: JSONValue]) -> [[String: JSONValue]] {
        guard let list = extras[passkeysKey]?.arrayValue else { return [] }
        var found: [[String: JSONValue]] = []
        var seen = Set<String>()
        for item in list where isValid(item) {
            guard let passkey = item.objectValue, let credential = passkey["credential_id"]?.stringValue else { continue }
            if seen.insert(credential).inserted { found.append(passkey) }
        }
        return found
    }

    public static func hasPasskeys(_ extras: [String: JSONValue]) -> Bool {
        !passkeys(in: extras).isEmpty
    }

    /// A login with no password, only passkeys.
    public static func isPasskeyOnly(_ item: SavedPassword) -> Bool {
        item.password.isEmpty && hasPasskeys(item.extras)
    }

    /// isPasskeyOnly for an entry as stored.
    public static func entryIsPasskeyOnly(_ entry: [String: JSONValue]) -> Bool {
        entry["password"] == .string("") && hasPasskeys(entry)
    }

    // MARK: Merging, for sync

    static let maxPasskeys = 50
    static let maxDeleted = 100

    /// credential_id to when it was deleted, from the entry's deletion records.
    static func deletions(in extras: [String: JSONValue]) -> [String: String] {
        var found: [String: String] = [:]
        for row in extras[deletedKey]?.arrayValue ?? [] {
            guard let object = row.objectValue else { continue }
            let credential = object["credential_id"]
            let deletedAt = object["deleted_at"] ?? .string("")
            guard isBase64Url(credential, limit: maxIdLength), let id = credential?.stringValue,
                  let when = deletedAt.stringValue else { continue }
            found[id] = Ordering.later(found[id] ?? "", when)
        }
        return found
    }

    static func deletionRows(_ deleted: [String: String]) -> JSONValue {
        let rows = deleted.sorted { left, right in
            left.value != right.value ? Ordering.less(right.value, left.value) : Ordering.less(right.key, left.key)
        }
        .prefix(maxDeleted)
        .map { JSONValue.object(["credential_id": .string($0.key), "deleted_at": .string($0.value)]) }
        return .array(Array(rows))
    }

    /// The passkey parts of one login merged from several versions, best version first:
    /// "passkeys" and "passkeys_deleted", each present only when its list is not empty.
    /// Passkeys are the union by credential_id, taken from the first version that has them,
    /// with the latest last_used; a deleted credential_id is left out. The list is ordered by
    /// created, then credential_id, so every device writes the same one. As Passkeys.kt.
    static func mergeExtras(_ versions: [[String: JSONValue]]) -> [String: JSONValue] {
        var deleted: [String: String] = [:]
        var order: [String] = []
        var chosen: [String: [String: JSONValue]] = [:]
        for version in versions {
            for (credential, when) in deletions(in: version) {
                deleted[credential] = Ordering.later(deleted[credential] ?? "", when)
            }
            for passkey in passkeys(in: version) {
                guard let credential = passkey["credential_id"]?.stringValue else { continue }
                if var kept = chosen[credential] {
                    let used = passkey["last_used"]?.stringValue ?? ""
                    if Ordering.less(kept["last_used"]?.stringValue ?? "", used) {
                        kept["last_used"] = .string(used)
                        chosen[credential] = kept
                    }
                } else {
                    chosen[credential] = passkey
                    order.append(credential)
                }
            }
        }
        let keys = order.filter { deleted[$0] == nil }.compactMap { chosen[$0] }
            .enumerated()
            .sorted { left, right in
                let leftCreated = left.element["created"]?.stringValue ?? ""
                let rightCreated = right.element["created"]?.stringValue ?? ""
                if leftCreated != rightCreated { return Ordering.less(leftCreated, rightCreated) }
                let leftId = left.element["credential_id"]?.stringValue ?? ""
                let rightId = right.element["credential_id"]?.stringValue ?? ""
                if leftId != rightId { return Ordering.less(leftId, rightId) }
                return left.offset < right.offset
            }
            .prefix(maxPasskeys)
            .map { JSONValue.object($0.element) }
        var merged: [String: JSONValue] = [:]
        if !keys.isEmpty { merged[passkeysKey] = .array(Array(keys)) }
        if !deleted.isEmpty { merged[deletedKey] = deletionRows(deleted) }
        return merged
    }

    /// extras with its passkey lists replaced by mergeExtras(versions).
    static func withMerged(_ extras: [String: JSONValue], versions: [[String: JSONValue]]) -> [String: JSONValue] {
        guard versions.contains(where: { $0[passkeysKey] != nil || $0[deletedKey] != nil }) else { return extras }
        var result = extras.filter { $0.key != passkeysKey && $0.key != deletedKey }
        for (key, value) in mergeExtras(versions) { result[key] = value }
        return result
    }
}

/// String order as Kotlin compares strings (UTF-16 code units), so sync picks the same
/// winner on every device. Stamps are ASCII, where this is plain alphabetical order.
enum Ordering {
    static func less(_ left: String, _ right: String) -> Bool {
        left.utf16.lexicographicallyPrecedes(right.utf16)
    }

    static func later(_ left: String, _ right: String) -> String {
        less(left, right) ? right : left
    }
}
