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
}
