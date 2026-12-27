import Foundation

/// How a merge went: entries added (renamed ones included), matched by name and password,
/// and renamed (old name, new name). As MergeReport in Vault.kt.
public struct MergeReport: Equatable {
    public var added = 0
    public var matched = 0
    public var renamed: [(String, String)] = []

    public init(added: Int = 0, matched: Int = 0, renamed: [(String, String)] = []) {
        self.added = added
        self.matched = matched
        self.renamed = renamed
    }

    public static func == (left: MergeReport, right: MergeReport) -> Bool {
        left.added == right.added && left.matched == right.matched
            && left.renamed.map { [$0.0, $0.1] } == right.renamed.map { [$0.0, $0.1] }
    }
}

/// A CSV row left out of an import: its row number (the header is row 1), why, and any detail.
public struct SkippedRow: Equatable {
    public static let noPassword = "no_password"
    public static let multilinePassword = "multiline_password"
    public static let invalidField = "invalid_field"

    public var row: Int
    public var reason: String
    public var detail: String

    public init(row: Int, reason: String, detail: String = "") {
        self.row = row
        self.reason = reason
        self.detail = detail
    }
}

/// A parsed CSV file: the logins to import, the rows skipped, and names renamed because
/// the file repeats them.
public struct CsvImport {
    public var items: [SavedPassword]
    public var skipped: [SkippedRow]
    public var renamed: [(String, String)]
}

/// How the vault list can be ordered, with the values the other apps store.
public enum SavedSort: String, CaseIterable {
    /// Plain A to Z, the default on every app.
    case name = "name"
    /// Logins that need a look first, then favorites. Kept so older saved settings still read.
    case attention = "attention"
    case recent = "recent"
    case changed = "changed"
}

/// Importing, exporting, merging and the other list actions, ported from Vault.kt and
/// checked against import_vectors.json and csv_export_vectors.json.
public enum VaultActions {
    // MARK: Merge

    /// Adds `incoming` to `local`. A login with the same name and account fills in what the local
    /// one lacks; the same name with another password or username is added as "name (imported)".
    public static func merge(_ local: [SavedPassword], _ incoming: [SavedPassword],
                             conflictSuffix: String = " (imported)") -> ([SavedPassword], MergeReport) {
        var merged: [SavedPassword] = []
        var taken: [String: Int] = [:]
        var report = MergeReport()
        for item in local {
            taken[Entries.nameKey(item.name)] = merged.count
            merged.append(item)
        }
        for item in incoming {
            // The name, then "name (imported)", "name (imported 2)"...: the first that is free or
            // already holds this account, so importing a file again adds nothing twice.
            var name = item.name
            var number = 0
            while let slot = taken[Entries.nameKey(name)], !sameAccount(merged[slot], item) {
                number += 1
                name = nameWithSuffix(item.name, conflictSuffix, number)
            }
            if let slot = taken[Entries.nameKey(name)] {
                merged[slot] = mergeMatching(merged[slot], item)
                report.matched += 1
                continue
            }
            taken[Entries.nameKey(name)] = merged.count
            var added = item
            added.name = name
            merged.append(added)
            report.added += 1
            if number > 0 { report.renamed.append((item.name, name)) }
        }
        return (merged, report)
    }

    /// Whether two logins with one name are one account: the same password, and no two different usernames.
    private static func sameAccount(_ local: SavedPassword, _ incoming: SavedPassword) -> Bool {
        if !Entries.same(local.password, incoming.password) || SignIn.codesClash(local, incoming) { return false }
        let usernames = [local, incoming].map { Entries.nameKey(Entries.trim($0.username)) }.filter { !$0.isEmpty }
        return Set(usernames).count < 2
    }

    static func mergeMatching(_ local: SavedPassword, _ incoming: SavedPassword) -> SavedPassword {
        var filled = local.extras
        for (key, value) in incoming.extras where filled[key] == nil { filled[key] = value }
        var result = local
        result.extras = Passkeys.withMerged(filled, versions: [local.extras, incoming.extras])
        result.username = local.username.isBlank ? incoming.username : local.username
        result.url = local.url.isBlank ? incoming.url : local.url
        result.notes = local.notes.isBlank ? incoming.notes : local.notes
        result.category = local.category.isBlank ? incoming.category : local.category
        result.favorite = local.favorite || incoming.favorite
        result.archived = local.archived && incoming.archived
        result.created = local.created.isEmpty ? incoming.created : local.created
        result.modified = laterOrEither(local.modified, incoming.modified)
        result.lastUsed = laterOrEither(local.lastUsed, incoming.lastUsed)
        result.history = mergeHistories(local.history, incoming.history, current: local.password)
        return result
    }

    private static func laterOrEither(_ left: String, _ right: String) -> String {
        if !left.isEmpty && !right.isEmpty { return Ordering.later(left, right) }
        return left.isEmpty ? right : left
    }

    static func mergeHistories(_ left: [PasswordRevision], _ right: [PasswordRevision],
                               current: String) -> [PasswordRevision] {
        var merged: [PasswordRevision] = []
        for revision in left + right {
            guard let secret = try? Entries.passwordLine(revision.password) else { continue }
            if Entries.same(secret, current) || merged.contains(where: { Entries.same($0.password, secret) }) { continue }
            merged.append(PasswordRevision(password: secret, replacedAt: revision.replacedAt))
            if merged.count >= Entries.maxPasswordHistory { break }
        }
        return merged
    }

    /// "name (copy)", then "name (copy 2)", "name (copy 3)"..., each cut to fit 80 characters.
    private static func nameWithSuffix(_ name: String, _ suffix: String, _ number: Int) -> String {
        var numbered = suffix
        if number > 1 {
            numbered = suffix.hasSuffix(")") ? String(suffix.dropLast()) + " \(number))" : suffix + " \(number)"
        }
        return Entries.trimEnd(Entries.prefix(name, 80 - numbered.unicodeScalars.count)) + numbered
    }

    /// name + suffix, numbered until its key is not taken.
    static func uniqueName(_ name: String, taken: [String: Int], suffix: String) -> String {
        var number = 1
        while taken[Entries.nameKey(nameWithSuffix(name, suffix, number))] != nil { number += 1 }
        return nameWithSuffix(name, suffix, number)
    }

    // MARK: Duplicate and history

    /// A copy of `item` named "name (copy)" at the top of the list, without passkeys,
    /// history or the last-used date.
    public static func duplicate(_ items: [SavedPassword], _ item: SavedPassword,
                                 now: String = Edits.utcNow()) throws -> [SavedPassword] {
        guard items.contains(where: { $0.name == item.name }) else { throw VaultError.invalid("That login is gone.") }
        if Passkeys.isPasskeyOnly(item) {
            throw VaultError.invalid("This login has only a passkey, so there is no password to copy.")
        }
        var taken: [String: Int] = [:]
        for (index, entry) in items.enumerated() { taken[Entries.nameKey(entry.name)] = index }
        var fresh = item
        fresh.name = uniqueName(item.name, taken: taken, suffix: " (copy)")
        fresh.archived = false
        fresh.created = now
        fresh.modified = now
        fresh.lastUsed = ""
        fresh.history = []
        fresh.extras.removeValue(forKey: Passkeys.passkeysKey)
        fresh.extras.removeValue(forKey: Passkeys.deletedKey)
        return [fresh] + items
    }

    /// Makes the previous password at `index` the current one again; the current one moves into history.
    public static func restorePassword(_ items: [SavedPassword], _ item: SavedPassword, _ revision: PasswordRevision,
                                       now: String = Edits.utcNow()) throws -> [SavedPassword] {
        guard item.history.contains(revision) else { throw VaultError.invalid("That previous password is gone.") }
        let secret = try Entries.passwordLine(revision.password)
        if Entries.same(secret, item.password) { throw VaultError.invalid("That is already the current password.") }
        var next = try Edits.withChangedPassword(item, secret, now: now)
        next.history = next.history.filter { !Entries.same($0.password, secret) }
        return [try Entries.normalize(next, anyLength: true)] + items.filter { $0.name != item.name }
    }

    // MARK: Passkeys

    /// Removes one passkey and records its deletion, so sync removes it on other devices too.
    /// A login left with no password and no passkey is removed. As Passkeys.withoutPasskey.
    public static func deletePasskey(_ items: [SavedPassword], loginName: String, credentialId: String,
                                     now: String = Edits.utcNow()) throws -> [SavedPassword] {
        guard let login = items.first(where: { $0.name == loginName }) else {
            throw VaultError.invalid("That login is gone.")
        }
        var deleted = Passkeys.deletions(in: login.extras)
        deleted[credentialId] = Ordering.later(deleted[credentialId] ?? "", now)
        let remaining = Passkeys.passkeys(in: login.extras).filter { $0["credential_id"]?.stringValue != credentialId }
        var changed = login
        changed.extras = login.extras.filter { $0.key != Passkeys.passkeysKey && $0.key != Passkeys.deletedKey }
        if !remaining.isEmpty { changed.extras[Passkeys.passkeysKey] = .array(remaining.map { .object($0) }) }
        changed.extras[Passkeys.deletedKey] = Passkeys.deletionRows(deleted)
        changed.modified = now
        if changed.password.isEmpty && remaining.isEmpty && !SignIn.hasCode(changed.extras) {
            return items.filter { $0.name != loginName }
        }
        return items.map { $0.name == loginName ? changed : $0 }
    }

    // MARK: Sorting and filtering

    /// Logins in the chosen order. Attention order puts logins that need a look first,
    /// then favourites, then by name. `needsAttention` comes from the security checkup.
    public static func sorted(_ items: [SavedPassword], by mode: SavedSort,
                              needsAttention: (SavedPassword) -> Bool = { _ in false }) -> [SavedPassword] {
        let byName: (SavedPassword, SavedPassword) -> Bool = { lowered($0.name).lexicographicallyPrecedes(lowered($1.name)) }
        switch mode {
        case .name:
            return items.enumerated().sorted { left, right in
                let (x, y) = (lowered(left.element.name), lowered(right.element.name))
                if x != y { return x.lexicographicallyPrecedes(y) }
                if left.element.name != right.element.name {
                    return left.element.name.lexicographicallyPrecedes(right.element.name)
                }
                return left.offset < right.offset
            }.map(\.element)
        case .recent:
            return stampedFirst(items, \.lastUsed, byName)
        case .changed:
            return stampedFirst(items, \.modified, byName)
        case .attention:
            let keyed = items.map { ($0, needsAttention($0)) }
            return keyed.enumerated().sorted { (left: (offset: Int, element: (SavedPassword, Bool)), right: (offset: Int, element: (SavedPassword, Bool))) -> Bool in
                let (a, b) = (left.element, right.element)
                if a.1 != b.1 { return a.1 }
                if a.0.favorite != b.0.favorite { return a.0.favorite }
                let (x, y) = (lowered(a.0.name), lowered(b.0.name))
                if x != y { return x.lexicographicallyPrecedes(y) }
                return left.offset < right.offset
            }.map { $0.element.0 }
        }
    }

    private static func stampedFirst(_ items: [SavedPassword], _ stamp: KeyPath<SavedPassword, String>,
                                     _ byName: (SavedPassword, SavedPassword) -> Bool) -> [SavedPassword] {
        let stamped = items.filter { !$0[keyPath: stamp].isEmpty }.sorted { left, right in
            let (a, b) = (left[keyPath: stamp], right[keyPath: stamp])
            if a != b { return Ordering.less(b, a) }
            return byName(left, right)
        }
        let plain = items.filter { $0[keyPath: stamp].isEmpty }.sorted(by: byName)
        return stamped + plain
    }

    private static func lowered(_ text: String) -> [UInt16] {
        Array(text.lowercased().utf16)
    }

    /// The categories in use, case-insensitively once each, in name order.
    public static func categories(_ items: [SavedPassword]) -> [String] {
        var seen: [String: String] = [:]
        for item in items {
            let category = Entries.trim(item.category)
            if category.isEmpty { continue }
            let key = Entries.nameKey(category)
            if seen[key] == nil { seen[key] = category }
        }
        return seen.values.sorted { $0.lowercased() < $1.lowercased() }
    }

    // MARK: CSV

    private static let nameKeys = ["name", "title", "account", "entry"]
    private static let usernameKeys = ["username", "user", "login", "login_username", "email"]
    private static let passwordKeys = ["password", "pass", "passwd", "login_password"]
    private static let urlKeys = ["url", "website", "web site", "login_uri", "uri", "href"]
    private static let notesKeys = ["notes", "note", "comments", "extra"]
    private static let categoryKeys = ["category", "folder", "group", "grouping"]
    /// Bitwarden login_totp, 1Password OTPAuth, KeePassXC TOTP, LastPass totp.
    private static let totpKeys = ["totp", "login_totp", "otpauth", "otp"]

    /// Reads a CSV export from another password manager or browser.
    public static func readCsv(_ text: String, now: String = Edits.utcNow()) throws -> CsvImport {
        var raw = text
        while raw.unicodeScalars.first == "\u{FEFF}" { raw.unicodeScalars.removeFirst() }
        if Entries.trim(raw).isEmpty { throw VaultError.invalid("That CSV file is empty.") }
        let rows = csvRows(raw)
        guard let header = rows.first else { throw VaultError.invalid("That CSV file has no header row.") }
        let headers = header.map { Entries.trim($0).lowercased() }
        if !headers.contains(where: { passwordKeys.contains($0) }) {
            throw VaultError.invalid("That CSV file needs a password column.")
        }
        let padded = Set(header.filter { $0 != Entries.trim($0) }.map { Entries.trim($0).lowercased() })
        var items: [SavedPassword] = []
        var skipped: [SkippedRow] = []
        var renamed: [(String, String)] = []
        var used: [String: Int] = [:]
        var unnamed = 0
        for (offset, cells) in rows.dropFirst().enumerated() {
            let number = offset + 2
            var row: [String: String] = [:]
            for (index, key) in headers.enumerated() where !key.isEmpty {
                row[key] = index < cells.count ? cells[index] : ""
            }
            let password = cell(row, passwordKeys, padded: padded)
            let code = importedTotp(cell(row, totpKeys))
            if password.isEmpty && (code[Totp.key]?.stringValue).flatMap({ try? Totp.parse($0) }) == nil {
                skipped.append(SkippedRow(row: number, reason: SkippedRow.noPassword))
                continue
            }
            if Entries.hasLineBreak(password) {
                skipped.append(SkippedRow(row: number, reason: SkippedRow.multilinePassword))
                continue
            }
            var name = cell(row, nameKeys)
            if name.isEmpty {
                unnamed += 1
                let url = cell(row, urlKeys)
                name = url.isEmpty ? "Imported \(unnamed)" : url
            }
            let label: String
            if let cleaned = try? Entries.cleanName(name) {
                label = cleaned
            } else {
                unnamed += 1
                label = try Entries.cleanName("Imported \(unnamed)")
            }
            var entry: SavedPassword
            do {
                entry = try Entries.normalize(SavedPassword(
                    name: label, password: password, username: cell(row, usernameKeys),
                    url: cell(row, urlKeys), notes: cell(row, notesKeys), category: cell(row, categoryKeys),
                    created: now, modified: now, extras: code))
            } catch let error as VaultError {
                skipped.append(SkippedRow(row: number, reason: SkippedRow.invalidField, detail: error.message))
                continue
            }
            if used[Entries.nameKey(entry.name)] != nil {
                let fresh = uniqueName(entry.name, taken: used, suffix: " (imported)")
                renamed.append((entry.name, fresh))
                entry.name = fresh
            }
            used[Entries.nameKey(entry.name)] = 0
            items.append(entry)
        }
        if items.isEmpty { throw VaultError.invalid("No password rows were found in that CSV file.") }
        return CsvImport(items: items, skipped: skipped, renamed: renamed)
    }

    /// An imported two-step key; one that cannot be read is kept as written, for fixing in Edit.
    static func importedTotp(_ text: String) -> [String: JSONValue] {
        if text.isEmpty { return [:] }
        if let clean = try? Totp.clean(text) { return [Totp.key: .string(clean)] }
        return [Totp.key: .string(Entries.prefix(text, Totp.maxLength))]
    }

    /// Logins as a plaintext CSV other managers can import. With spreadsheetSafe, cells a
    /// spreadsheet would run as formulas start with an apostrophe.
    public static func formatCsv(_ items: [SavedPassword], spreadsheetSafe: Bool = false) throws -> String {
        if items.isEmpty { throw VaultError.invalid("There are no logins to export.") }
        var out = csvLine(["name", "username", "password", "url", "notes", "category", "totp"])
        for item in items {
            let cells = [item.name, item.username, item.password, item.url, item.notes, item.category, Totp.text(item)]
            out += csvLine(spreadsheetSafe ? cells.map(spreadsheetSafeCell) : cells)
        }
        return out
    }

    /// A cell starting with one of these runs as a formula in Excel or LibreOffice
    /// (OWASP "CSV injection"), including the full-width forms.
    private static let formulaStarts: Set<Unicode.Scalar> = ["=", "+", "-", "@", "\t", "\r",
                                                             "\u{FF1D}", "\u{FF0B}", "\u{FF0D}", "\u{FF20}"]

    public static func spreadsheetSafeCell(_ value: String) -> String {
        guard let first = value.unicodeScalars.first, formulaStarts.contains(first) else { return value }
        return "'" + value
    }

    private static func csvLine(_ fields: [String]) -> String {
        fields.map { field in
            field.unicodeScalars.contains(where: { $0 == "," || $0 == "\"" || $0 == "\n" || $0 == "\r" })
                ? "\"" + field.replacingOccurrences(of: "\"", with: "\"\"") + "\""
                : field
        }.joined(separator: ",") + "\n"
    }

    /// The first of these columns that has text. With `padded`, the spaces at its ends are kept, since they
    /// belong to a password, unless the column is one of those: its header has spaces around it too, as in a
    /// file written by hand ("name, password").
    private static func cell(_ row: [String: String], _ keys: [String], padded: Set<String>? = nil) -> String {
        for key in keys {
            let value = row[key] ?? "", trimmed = Entries.trim(value)
            if trimmed.isEmpty { continue }
            guard let padded, !padded.contains(key) else { return trimmed }
            return value.trimmingCharacters(in: CharacterSet(charactersIn: "\r\n"))
        }
        return ""
    }

    /// RFC 4180 rows, read scalar by scalar so "\r\n" splits like the other apps. Rows with
    /// every cell empty are left out, except the header.
    static func csvRows(_ text: String) -> [[String]] {
        var rows: [[String]] = []
        var field = String.UnicodeScalarView()
        var row: [String] = []
        var inQuotes = false
        let scalars = Array(text.unicodeScalars)
        var index = 0
        func endRow() {
            row.append(String(field))
            field = String.UnicodeScalarView()
            if row.contains(where: { !$0.isEmpty }) || rows.isEmpty { rows.append(row) }
            row = []
        }
        while index < scalars.count {
            let ch = scalars[index]
            if inQuotes && ch == "\"" {
                if index + 1 < scalars.count && scalars[index + 1] == "\"" {
                    field.append("\"")
                    index += 1
                } else {
                    inQuotes = false
                }
            } else if !inQuotes && ch == "\"" {
                inQuotes = true
            } else if !inQuotes && ch == "," {
                row.append(String(field))
                field = String.UnicodeScalarView()
            } else if !inQuotes && (ch == "\n" || ch == "\r") {
                endRow()
                if ch == "\r" && index + 1 < scalars.count && scalars[index + 1] == "\n" { index += 1 }
            } else {
                field.append(ch)
            }
            index += 1
        }
        if !field.isEmpty || !row.isEmpty { endRow() }
        return rows
    }
}

extension String {
    var isBlank: Bool { Entries.trim(self).isEmpty }
}
