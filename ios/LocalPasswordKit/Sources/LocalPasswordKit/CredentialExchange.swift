import CryptoKit
import Foundation

/// Why a transfer can't be read at all: kind is "version", "too_many", "too_large" or "unreadable".
public struct CredentialExchangeError: Error, Equatable {
    public let kind: String
    public let message: String
}

/// Logins and passkeys in the FIDO Credential Exchange Format (CXF), version 1: what one
/// password manager hands another on the phone. The reference is credential_exchange.py;
/// the rules are in docs/CREDENTIAL_EXCHANGE.md and credential_exchange_vectors.json holds
/// the cases all three apps check.
public enum CredentialExchange {
    public static let formatMajor: Int64 = 1
    public static let formatMinor: Int64 = 0
    public static let exporterRpId = "localpassword.org"
    public static let exporterName = "Local Password"
    public static let maxItems = 5000
    public static let maxJsonBytes = 32 * 1024 * 1024
    static let maxDepth = 64
    static let futureSlackSeconds: Int64 = 24 * 60 * 60

    public static let skipNoPassword = "no_password"
    public static let skipMultilinePassword = "multiline_password"
    public static let skipInvalidField = "invalid_field"
    public static let skipNothingToKeep = "nothing_to_keep"

    public struct SkippedItem: Equatable {
        public var title: String
        public var reason: String
        public var detail: String
    }

    public struct Import {
        public var items: [SavedPassword]
        public var skipped: [SkippedItem]
        public var renamed: [(String, String)]
        /// Credential type (such as "credit-card") to how many were not kept.
        public var notKept: [String: Int]
    }

    // MARK: Times

    static func seconds(_ stamp: String) -> Int64? {
        let text = Entries.trim(stamp)
        guard text.range(of: #"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"#, options: .regularExpression) != nil else { return nil }
        let format = ISO8601DateFormatter()
        format.formatOptions = [.withInternetDateTime]
        guard let date = format.date(from: text) else { return nil }
        return Int64(date.timeIntervalSince1970)
    }

    static func iso(_ seconds: Int64) -> String {
        Edits.utcNow(Date(timeIntervalSince1970: TimeInterval(seconds)))
    }

    static func itemTime(_ value: JSONValue?, now: String) -> String {
        guard let limit = seconds(now) else { return now }
        guard case .int(let number)? = value else { return now }
        if number < 0 || number > limit + futureSlackSeconds { return now }
        return iso(number)
    }

    // MARK: Export

    static func field(_ value: String, _ type: String) -> JSONValue {
        .object(["fieldType": .string(type), "value": .string(value)])
    }

    static func base32(_ data: [UInt8]) -> String {
        let alphabet = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
        var out = ""
        var buffer = 0
        var bits = 0
        for byte in data {
            buffer = (buffer << 8) | Int(byte)
            bits += 8
            while bits >= 5 {
                bits -= 5
                out.append(alphabet[(buffer >> bits) & 31])
            }
            buffer &= (1 << bits) - 1
        }
        if bits > 0 { out.append(alphabet[(buffer << (5 - bits)) & 31]) }
        return out
    }

    static func exportItem(_ item: SavedPassword) -> JSONValue {
        var credentials: [JSONValue] = []
        if !item.username.isEmpty || !item.password.isEmpty {
            var basic: [String: JSONValue] = ["type": .string("basic-auth")]
            if !item.username.isEmpty { basic["username"] = field(item.username, "string") }
            if !item.password.isEmpty { basic["password"] = field(item.password, "concealed-string") }
            credentials.append(.object(basic))
        }
        if let code = Totp.of(item) {
            credentials.append(.object([
                "type": .string("totp"),
                "secret": .string(base32(code.secret)),
                "period": .int(Int64(code.period)),
                "digits": .int(Int64(code.digits)),
                "algorithm": .string(code.algorithm.lowercased()),
            ]))
        }
        if !item.notes.isEmpty {
            credentials.append(.object(["type": .string("note"), "content": field(item.notes, "string")]))
        }
        for passkey in Passkeys.passkeys(in: item.extras) {
            credentials.append(.object([
                "type": .string("passkey"),
                "credentialId": passkey["credential_id"] ?? .string(""),
                "rpId": passkey["rp_id"] ?? .string(""),
                "username": .string(passkey["user_name"]?.stringValue ?? ""),
                "userDisplayName": .string(passkey["user_display_name"]?.stringValue ?? ""),
                "userHandle": .string(passkey["user_handle"]?.stringValue ?? ""),
                "key": passkey["private_key"] ?? .string(""),
            ]))
        }
        let digest = Array(SHA256.hash(data: Data(item.name.utf8)))
        var out: [String: JSONValue] = [
            "id": .string(PasskeySigning.b64url(Array(digest.prefix(16)))),
            "title": .string(item.name),
            "credentials": .array(credentials),
        ]
        if let created = seconds(item.created) { out["creationAt"] = .int(created) }
        if let modified = seconds(item.modified) { out["modifiedAt"] = .int(modified) }
        if item.favorite { out["favorite"] = .bool(true) }
        if !item.url.isEmpty { out["scope"] = .object(["urls": .array([.string(item.url)]), "androidApps": .array([])]) }
        if !item.category.isEmpty { out["tags"] = .array([.string(item.category)]) }
        return .object(out)
    }

    /// Every entry, archived ones too, as one CXF account. Password history is not part of CXF.
    public static func exportHeader(_ items: [SavedPassword], accountId: [UInt8], now: String = Edits.utcNow()) -> JSONValue {
        let account: JSONValue = .object([
            "id": .string(PasskeySigning.b64url(accountId)),
            "username": .string(""),
            "email": .string(""),
            "collections": .array([]),
            "items": .array(items.map(exportItem)),
        ])
        return .object([
            "version": .object(["major": .int(formatMajor), "minor": .int(formatMinor)]),
            "exporterRpId": .string(exporterRpId),
            "exporterDisplayName": .string(exporterName),
            "timestamp": .int(seconds(now) ?? 0),
            "accounts": .array([account]),
        ])
    }

    // MARK: Import

    static func unreadable() -> CredentialExchangeError {
        CredentialExchangeError(kind: "unreadable", message: "Those logins could not be read. Try the transfer again.")
    }

    static func text(_ value: JSONValue?) -> String { value?.stringValue ?? "" }

    static func words(_ value: String) -> String { Entries.words(value).joined(separator: " ") }

    static func objects(_ value: JSONValue?) -> [[String: JSONValue]] {
        (value?.arrayValue ?? []).compactMap { $0.objectValue }
    }

    static func strings(_ value: JSONValue?) -> [String] {
        (value?.arrayValue ?? []).compactMap { $0.stringValue }
    }

    static func fieldValue(_ credential: [String: JSONValue], _ key: String) -> String {
        text(credential[key]?.objectValue?["value"])
    }

    static func fromB64url(_ value: String) throws -> [UInt8] {
        var trimmed = value
        while trimmed.hasSuffix("=") { trimmed.removeLast() }
        guard !value.isEmpty, value.range(of: "^[A-Za-z0-9_-]+=*$", options: .regularExpression) != nil else {
            throw unreadable()
        }
        return try PasskeySigning.fromB64url(trimmed)
    }

    static func storedTotp(_ credential: [String: JSONValue]) -> String {
        var secret = Entries.trim(text(credential["secret"])).uppercased()
        while secret.hasSuffix("=") { secret.removeLast() }
        let named = text(credential["algorithm"]).uppercased()
        let algorithm = named.isEmpty ? "SHA1" : named
        var digits: Int64 = 6
        var period: Int64 = 30
        if let value = credential["digits"] {
            guard let number = value.intValue else { return "" }
            digits = number
        }
        if let value = credential["period"] {
            guard let number = value.intValue else { return "" }
            period = number
        }
        let stored = algorithm == "SHA1" && digits == 6 && period == 30
            ? secret
            : "otpauth://totp/?secret=\(secret)&algorithm=\(algorithm)&digits=\(digits)&period=\(period)"
        return (try? Totp.clean(stored)) ?? ""
    }

    static func isP256(_ key: String) -> Bool {
        guard let der = try? fromB64url(key) else { return false }
        return (try? P256.Signing.PrivateKey(derRepresentation: Data(der))) != nil
    }

    static func storedPasskey(_ credential: [String: JSONValue], created: String) -> [String: JSONValue]? {
        guard let credentialId = try? PasskeySigning.b64url(fromB64url(text(credential["credentialId"]))),
              let userHandle = try? PasskeySigning.b64url(fromB64url(text(credential["userHandle"]))),
              let key = try? PasskeySigning.b64url(fromB64url(text(credential["key"]))) else { return nil }
        let rpId = Entries.trim(text(credential["rpId"])).lowercased()
        let passkey: [String: JSONValue] = [
            "credential_id": .string(credentialId),
            "rp_id": .string(rpId),
            "rp_name": .string(rpId),
            "user_handle": .string(userHandle),
            "user_name": .string(words(text(credential["username"]))),
            "user_display_name": .string(words(text(credential["userDisplayName"]))),
            "algorithm": .int(Int64(Passkeys.es256)),
            "private_key": .string(key),
            "created": .string(created),
            "last_used": .string(""),
        ]
        guard Passkeys.isValid(.object(passkey)), isP256(key) else { return nil }
        return passkey
    }

    static func unique(_ label: String, used: Set<String>, renamed: inout [(String, String)]) -> String {
        if !used.contains(Entries.nameKey(label)) { return label }
        var number = 2
        while true {
            let suffix = " (\(number))"
            let head = Entries.prefix(label, 80 - suffix.count)
            let fresh = (try? Entries.cleanName(Entries.trimEnd(head) + suffix)) ?? label + suffix
            if !used.contains(Entries.nameKey(fresh)) {
                renamed.append((label, fresh))
                return fresh
            }
            number += 1
        }
    }

    /// True when the text nests arrays and objects deeper than any real transfer does.
    static func tooDeep(_ text: String) -> Bool {
        var depth = 0
        var inString = false
        var escaped = false
        for byte in text.utf8 {
            if inString {
                if escaped {
                    escaped = false
                } else if byte == UInt8(ascii: "\\") {
                    escaped = true
                } else if byte == UInt8(ascii: "\"") {
                    inString = false
                }
            } else {
                switch byte {
                case UInt8(ascii: "\""): inString = true
                case UInt8(ascii: "["), UInt8(ascii: "{"):
                    depth += 1
                    if depth > maxDepth { return true }
                case UInt8(ascii: "]"), UInt8(ascii: "}"): depth -= 1
                default: break
                }
            }
        }
        return false
    }

    /// Reads a CXF header (the JSON one password manager hands another) into vault entries.
    public static func read(_ json: String, now: String = Edits.utcNow()) throws -> Import {
        if json.utf8.count > maxJsonBytes {
            throw CredentialExchangeError(kind: "too_large", message: "That transfer is too large to import.")
        }
        if tooDeep(json) { throw unreadable() }
        guard let header = (try? JSONValue.parse(Data(json.utf8)))?.objectValue else { throw unreadable() }
        guard case .int(formatMajor)? = header["version"]?.objectValue?["major"] else {
            throw CredentialExchangeError(
                kind: "version", message: "These logins use a newer transfer format. Update Local Password and try again.")
        }
        guard let accounts = header["accounts"]?.arrayValue else { throw unreadable() }
        let rawItems = accounts.flatMap { objects($0.objectValue?["items"]) }
        if rawItems.count > maxItems {
            throw CredentialExchangeError(kind: "too_many", message: "That transfer has more than \(maxItems) items.")
        }
        var items: [SavedPassword] = []
        var skipped: [SkippedItem] = []
        var renamed: [(String, String)] = []
        var notKept: [String: Int] = [:]
        var used = Set<String>()
        var unnamed = 0
        func count(_ kind: String, _ by: Int = 1) { notKept[kind, default: 0] += by }
        for raw in rawItems {
            let title = words(text(raw["title"]))
            let credentials = objects(raw["credentials"])
            let basics = credentials.filter { $0["type"] == .string("basic-auth") }
            let codes = credentials.filter { $0["type"] == .string("totp") }
            let notes = credentials.filter { $0["type"] == .string("note") }
            let keys = credentials.filter { $0["type"] == .string("passkey") }
            for credential in credentials {
                let kind = text(credential["type"]).isEmpty ? "unknown" : text(credential["type"])
                if !["basic-auth", "totp", "note", "passkey"].contains(kind) { count(kind) }
            }
            if basics.count > 1 { count("basic-auth", basics.count - 1) }
            if codes.count > 1 { count("totp", codes.count - 1) }
            let created = itemTime(raw["creationAt"], now: now)
            let modified = itemTime(raw["modifiedAt"], now: now)
            var savedKeys: [[String: JSONValue]] = []
            for credential in keys {
                let passkey = storedPasskey(credential, created: created)
                if passkey == nil || savedKeys.count >= Passkeys.maxPasskeys {
                    count("passkey")
                } else if let passkey, !savedKeys.contains(where: { $0["credential_id"] == passkey["credential_id"] }) {
                    savedKeys.append(passkey)
                }
            }
            let password = basics.first.map { fieldValue($0, "password") } ?? ""
            if password.isEmpty && savedKeys.isEmpty && codes.prefix(1).allSatisfy({ storedTotp($0).isEmpty }) {
                let reason = !basics.isEmpty || !keys.isEmpty ? skipNoPassword : skipNothingToKeep
                skipped.append(SkippedItem(title: title, reason: reason, detail: ""))
                continue
            }
            if password.contains("\n") || password.contains("\r") {
                skipped.append(SkippedItem(title: title, reason: skipMultilinePassword, detail: ""))
                continue
            }
            let urls = strings(raw["scope"]?.objectValue?["urls"])
                .filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
            let url = urls.first ?? savedKeys.first.map { "https://" + text($0["rp_id"]) } ?? ""
            var username = basics.first.map { fieldValue($0, "username") } ?? ""
            if username.isEmpty, let first = savedKeys.first { username = text(first["user_name"]) }
            let tags = strings(raw["tags"]).filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
            var extras: [String: JSONValue] = [:]
            if let code = codes.first {
                let stored = storedTotp(code)
                if stored.isEmpty { count("totp") } else { extras[Totp.key] = .string(stored) }
            }
            if !savedKeys.isEmpty { extras[Passkeys.passkeysKey] = .array(savedKeys.map { .object($0) }) }
            let label: String
            if let cleaned = try? Entries.cleanName(title) {
                label = cleaned
            } else if !url.isEmpty, let fromUrl = try? Entries.cleanName(url) {
                label = fromUrl
            } else {
                unnamed += 1
                label = (try? Entries.cleanName("Imported \(unnamed)")) ?? "Imported"
            }
            var entry: SavedPassword
            do {
                let noteText = notes.map { fieldValue($0, "content") }
                    .filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
                    .joined(separator: "\n\n")
                entry = SavedPassword(
                    name: label,
                    password: password,
                    username: try Entries.cleanUsername(username),
                    url: try Entries.cleanUrl(url),
                    notes: try Entries.cleanNotes(noteText),
                    category: try tags.first.map { try Entries.cleanCategory($0) } ?? "",
                    favorite: raw["favorite"] == .bool(true),
                    created: created,
                    modified: modified,
                    extras: extras)
            } catch let error as VaultError {
                skipped.append(SkippedItem(title: title, reason: skipInvalidField, detail: error.message))
                continue
            }
            entry.name = unique(entry.name, used: used, renamed: &renamed)
            used.insert(Entries.nameKey(entry.name))
            items.append(entry)
        }
        return Import(items: items, skipped: skipped, renamed: renamed, notKept: notKept)
    }
}
