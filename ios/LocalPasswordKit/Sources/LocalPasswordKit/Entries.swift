import Foundation

public struct PasswordRevision: Equatable {
    public var password: String
    public var replacedAt: String

    public init(password: String, replacedAt: String = "") {
        self.password = password
        self.replacedAt = replacedAt
    }
}

/// One saved login, as in the vault's entries (docs/VAULT_FORMAT.md, Entries).
public struct SavedPassword: Equatable {
    public var name: String
    public var password: String
    public var username = ""
    public var url = ""
    public var notes = ""
    public var category = ""
    public var favorite = false
    public var archived = false
    public var created = ""
    public var modified = ""
    public var lastUsed = ""
    public var history: [PasswordRevision] = []
    /// Keys this version does not use, such as "totp" and "passkeys", kept unchanged.
    public var extras: [String: JSONValue] = [:]

    public init(name: String, password: String, username: String = "", url: String = "", notes: String = "",
                category: String = "", favorite: Bool = false, archived: Bool = false, created: String = "",
                modified: String = "", lastUsed: String = "", history: [PasswordRevision] = [],
                extras: [String: JSONValue] = [:]) {
        self.name = name
        self.password = password
        self.username = username
        self.url = url
        self.notes = notes
        self.category = category
        self.favorite = favorite
        self.archived = archived
        self.created = created
        self.modified = modified
        self.lastUsed = lastUsed
        self.history = history
        self.extras = extras
    }
}

/// The entry rules shared with vault_store.py and Vault.kt. Lengths count Unicode code
/// points, as the computer does.
public enum Entries {
    public static let maxPasswordHistory = 5
    /// The plaintext version written normally, and the ones written when a login has only a passkey
    /// or only a website code.
    public static let plaintextVersion: Int64 = 2
    public static let passkeyPlaintextVersion: Int64 = 3
    public static let codePlaintextVersion: Int64 = 4
    static let knownKeys: Set<String> = [
        "name", "password", "username", "url", "notes", "category", "favorite", "archived",
        "created", "modified", "history", "last_used",
    ]

    // MARK: Names

    /// Two names are the same name when their keys match: NFC, upper-cased, then lower-cased,
    /// so Gmail and gmail, or STRASSE and straße, are one name.
    public static func nameKey(_ name: String) -> String {
        name.precomposedStringWithCanonicalMapping.uppercased().lowercased()
    }

    /// Orders by Unicode code point, as the computer compares strings.
    public static func codePointsAscending(_ left: String, _ right: String) -> Bool {
        left.unicodeScalars.lexicographicallyPrecedes(right.unicodeScalars) { $0.value < $1.value }
    }

    /// name (2), name (3), ... the first whose key is not in keys, cut to fit 80 characters.
    public static func numberedName(_ name: String, taken keys: Set<String>) -> String {
        var number = 2
        while true {
            let suffix = " (\(number))"
            let length = name.unicodeScalars.count
            let base = length + suffix.unicodeScalars.count > 80
                ? trimEnd(prefix(name, 80 - suffix.unicodeScalars.count))
                : name
            let candidate = base + suffix
            if !keys.contains(nameKey(candidate)) { return candidate }
            number += 1
        }
    }

    /// Renames entries whose names differ only in letter case. In each group the name that
    /// sorts first by code point stays; the others become "name (2)" and so on, so every
    /// device picks the same renames. Order and stamps are kept.
    public static func distinctNames(_ items: [SavedPassword]) -> [SavedPassword] {
        var order: [String] = []
        var groups: [String: [Int]] = [:]
        for (index, item) in items.enumerated() {
            let key = nameKey(item.name)
            if groups[key] == nil { order.append(key) }
            groups[key, default: []].append(index)
        }
        if groups.values.allSatisfy({ $0.count == 1 }) { return items }
        var keys = Set(order)
        var result = items
        for key in order.sorted(by: codePointsAscending) {
            let members = groups[key]!.sorted { codePointsAscending(items[$0].name, items[$1].name) }
            for index in members.dropFirst() {
                let fresh = numberedName(items[index].name, taken: keys)
                keys.insert(nameKey(fresh))
                result[index].name = fresh
            }
        }
        return result
    }

    // MARK: Fields

    // The length limits are for what the user types and imports. A login read from a vault passes
    // anyLength: one field over a limit must not keep the whole vault closed.

    public static func cleanName(_ name: String, anyLength: Bool = false) throws -> String {
        if hasLineBreak(name) { throw VaultError.invalid("The name must be a single line.") }
        let cleaned = words(name).joined(separator: " ")
        if cleaned.isEmpty { throw VaultError.invalid("Name this password so you can recognize it later.") }
        if cleaned.unicodeScalars.count > 80 && !anyLength {
            throw VaultError.invalid("The name must be 80 characters or fewer.")
        }
        return cleaned
    }

    public static func cleanUsername(_ value: String, anyLength: Bool = false) throws -> String {
        let text = trim(value)
        if text.unicodeScalars.count > 200 && !anyLength {
            throw VaultError.invalid("The username must be 200 characters or fewer.")
        }
        return text
    }

    public static func cleanUrl(_ value: String, anyLength: Bool = false) throws -> String {
        let text = trim(value)
        if text.unicodeScalars.count > 500 && !anyLength {
            throw VaultError.invalid("The URL must be 500 characters or fewer.")
        }
        return text
    }

    public static func cleanNotes(_ value: String, anyLength: Bool = false) throws -> String {
        let text = trim(value.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n"))
        if text.unicodeScalars.count > 2000 && !anyLength {
            throw VaultError.invalid("Notes must be 2000 characters or fewer.")
        }
        return text
    }

    public static func cleanCategory(_ value: String, anyLength: Bool = false) throws -> String {
        let text = words(value).joined(separator: " ")
        if text.unicodeScalars.count > 40 && !anyLength {
            throw VaultError.invalid("The category must be 40 characters or fewer.")
        }
        return text
    }

    static func passwordLine(_ password: String) throws -> String {
        if password.isEmpty || hasLineBreak(password) {
            throw VaultError.invalid("A password must be a single line.")
        }
        return password
    }

    /// The password as saved: empty only for a login that has a passkey or a website code instead.
    static func storedPassword(_ item: SavedPassword) throws -> String {
        if item.password.isEmpty && SignIn.needsNoPassword(item.extras) { return "" }
        return try passwordLine(item.password)
    }

    public static func normalize(_ item: SavedPassword, anyLength: Bool = false) throws -> SavedPassword {
        var result = item
        result.name = try cleanName(item.name, anyLength: anyLength)
        result.password = try storedPassword(item)
        result.username = try cleanUsername(item.username, anyLength: anyLength)
        result.url = try cleanUrl(item.url, anyLength: anyLength)
        result.notes = try cleanNotes(item.notes, anyLength: anyLength)
        result.category = try cleanCategory(item.category, anyLength: anyLength)
        result.created = trim(item.created)
        result.modified = trim(item.modified)
        result.lastUsed = trim(item.lastUsed)
        var seen = Set<ExactText>()
        result.history = item.history.compactMap { revision -> PasswordRevision? in
            guard let password = try? passwordLine(revision.password),
                  seen.insert(ExactText(password)).inserted else { return nil }
            return PasswordRevision(password: password, replacedAt: trim(revision.replacedAt))
        }
        result.history = Array(result.history.prefix(maxPasswordHistory))
        result.extras = item.extras.filter { !knownKeys.contains($0.key) }
        return result
    }

    // MARK: Reading

    /// The entries of a decrypted payload: {"version": 2 to 4, "entries": [...], "meta": {...}},
    /// written from 1.37.0, or the bare list earlier releases wrote.
    public static func entriesArray(_ value: JSONValue) throws -> [JSONValue] {
        switch value {
        case .array(let list):
            return list
        case .object(let wrapper):
            guard case .int(let version) = wrapper["version"] else { throw VaultError.damaged }
            if version < plaintextVersion { throw VaultError.damaged }
            if version > codePlaintextVersion { throw VaultError.newerVault }
            if let meta = wrapper["meta"], meta.objectValue == nil { throw VaultError.damaged }
            guard let entries = wrapper["entries"]?.arrayValue else { throw VaultError.damaged }
            return entries
        default:
            throw VaultError.damaged
        }
    }

    /// The saved logins in a decrypted payload. An exact repeat of a name is dropped, and
    /// names that differ only in letter case are renamed.
    public static func parse(_ data: Data) throws -> [SavedPassword] {
        let list = try entriesArray(try JSONValue.parse(data))
        var saved: [SavedPassword] = []
        var used = Set<ExactText>()
        for value in list {
            guard let object = value.objectValue else { throw VaultError.damaged }
            let item = try entry(from: object)
            if used.insert(ExactText(item.name)).inserted { saved.append(item) }
        }
        return distinctNames(saved)
    }

    public static func parse(_ text: String) throws -> [SavedPassword] {
        try parse(Data(text.utf8))
    }

    public static func entry(from object: [String: JSONValue]) throws -> SavedPassword {
        guard let name = object["name"]?.stringValue, !name.isEmpty,
              let password = object["password"]?.stringValue else { throw VaultError.damaged }
        func text(_ key: String) -> String { object[key]?.stringValue ?? "" }
        func flag(_ key: String) -> Bool { object[key] == .bool(true) }
        var history: [PasswordRevision] = []
        for row in object["history"]?.arrayValue ?? [] {
            guard let revision = row.objectValue, let old = revision["password"]?.stringValue, !old.isEmpty,
                  let secret = try? passwordLine(old), !history.contains(where: { same($0.password, secret) }) else { continue }
            history.append(PasswordRevision(password: secret, replacedAt: trim(revision["replaced_at"]?.stringValue ?? "")))
            if history.count >= maxPasswordHistory { break }
        }
        return try normalize(SavedPassword(
            name: name, password: password, username: text("username"), url: text("url"), notes: text("notes"),
            category: text("category"), favorite: flag("favorite"), archived: flag("archived"),
            created: text("created"), modified: text("modified"), lastUsed: text("last_used"),
            history: history, extras: object.filter { !knownKeys.contains($0.key) }
        ), anyLength: true)
    }

    // MARK: Writing

    public static func json(for item: SavedPassword) throws -> [String: JSONValue] {
        var object: [String: JSONValue] = [
            "name": .string(try cleanName(item.name, anyLength: true)),
            "password": .string(try storedPassword(item)),
        ]
        if !item.username.isEmpty { object["username"] = .string(try cleanUsername(item.username, anyLength: true)) }
        if !item.url.isEmpty { object["url"] = .string(try cleanUrl(item.url, anyLength: true)) }
        if !item.notes.isEmpty { object["notes"] = .string(try cleanNotes(item.notes, anyLength: true)) }
        if !item.category.isEmpty { object["category"] = .string(try cleanCategory(item.category, anyLength: true)) }
        if item.favorite { object["favorite"] = .bool(true) }
        if item.archived { object["archived"] = .bool(true) }
        if !item.created.isEmpty { object["created"] = .string(item.created) }
        if !item.modified.isEmpty { object["modified"] = .string(item.modified) }
        if !item.lastUsed.isEmpty { object["last_used"] = .string(item.lastUsed) }
        if !item.history.isEmpty {
            object["history"] = .array(item.history.map { revision in
                var row: [String: JSONValue] = ["password": .string(revision.password)]
                if !revision.replacedAt.isEmpty { row["replaced_at"] = .string(revision.replacedAt) }
                return .object(row)
            })
        }
        for (key, value) in item.extras where !knownKeys.contains(key) {
            object[key] = value
        }
        return object
    }

    /// {"version": 2, "entries": [...], "meta": {}}, or version 3 when a login has only a passkey
    /// and 4 when one has only a website code.
    public static func encode(_ items: [SavedPassword]) throws -> Data {
        let entries = try items.map { try json(for: $0) }
        let version = [plaintextVersion, passkeyPlaintextVersion, codePlaintextVersion][SignIn.fileLevel(entries)]
        let wrapper: JSONValue = .object([
            "version": .int(version),
            "entries": .array(entries.map { .object($0) }),
            "meta": .object([:]),
        ])
        return try wrapper.encoded()
    }

    // MARK: Text helpers

    /// Whether two texts are the same letter by letter. Swift's == also accepts another spelling of
    /// an accented letter, which is a different password to a website and to the other apps.
    static func same(_ left: String, _ right: String) -> Bool { ExactText(left) == ExactText(right) }

    static func hasLineBreak(_ text: String) -> Bool {
        text.unicodeScalars.contains { $0 == "\n" || $0 == "\r" }
    }

    static func trim(_ text: String) -> String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func words(_ text: String) -> [String] {
        text.unicodeScalars.split(whereSeparator: { $0.properties.isWhitespace }).map { String(String.UnicodeScalarView($0)) }
    }

    static func prefix(_ text: String, _ count: Int) -> String {
        String(String.UnicodeScalarView(text.unicodeScalars.prefix(count)))
    }

    static func trimEnd(_ text: String) -> String {
        var scalars = Array(text.unicodeScalars)
        while let last = scalars.last, last.properties.isWhitespace { scalars.removeLast() }
        return String(String.UnicodeScalarView(scalars))
    }
}
