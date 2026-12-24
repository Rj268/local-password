import Foundation

/// One code to save: the stored key or link, and whose it is.
public struct CodeSetup: Equatable, Hashable {
    public var stored: String
    public var issuer: String
    public var account: String

    public init(stored: String, issuer: String = "", account: String = "") {
        self.stored = stored
        self.issuer = issuer
        self.account = account
    }

    public var title: String { issuer.isEmpty ? account : issuer }
}

/// One of the QR codes Google Authenticator shows; a big export is split over several.
public struct CodeExport: Equatable {
    public var setups: [CodeSetup]
    public var skipped: Int
    public var batchId: Int64
    public var index: Int
    public var size: Int

    public init(setups: [CodeSetup], skipped: Int = 0, batchId: Int64 = 0, index: Int = 0, size: Int = 1) {
        self.setups = setups
        self.skipped = skipped
        self.batchId = batchId
        self.index = index
        self.size = size
    }
}

/// What a scanned QR code, tapped link or typed key holds.
public enum CodeScan: Equatable {
    case setup(CodeSetup)
    case export(CodeExport)
}

/// Where one brought-in code goes: into a saved login, into a new one, or nowhere because it is there already.
public struct CodePlacement: Equatable {
    public var setup: CodeSetup
    public var name: String
    public var isNew = false
    public var already = false
}

/// The parts of a split export scanned so far.
public struct ExportProgress: Equatable {
    public private(set) var parts: [Int: CodeExport] = [:]

    public init() {}

    public var size: Int { parts.values.first?.size ?? 0 }
    public var isComplete: Bool { !parts.isEmpty && parts.count >= size }
    public var missing: Int { max(size - parts.count, 0) }
    public var setups: [CodeSetup] { parts.keys.sorted().flatMap { parts[$0]?.setups ?? [] } }
    public var skipped: Int { parts.values.reduce(0) { $0 + $1.skipped } }

    /// Adds one more part; one from another export starts again with that export.
    public mutating func add(_ part: CodeExport) {
        if let first = parts.values.first, first.batchId != part.batchId || first.size != part.size { parts = [:] }
        parts[part.index] = part
    }
}

/// Setting up website codes (two-factor sign-in) from a QR code or link. No I/O. Matches
/// website_codes.py on the computer; code_vectors.json pins the cases. docs/WEBSITE_CODES.md
/// describes the QR codes Google Authenticator shows to move its codes.
public enum WebsiteCodes {
    /// The name of a new login whose code says nothing about itself; the app gives it in the user's language.
    public static let untitled = "Website code"
    private static let linkPrefix = "otpauth://"
    private static let exportPrefix = "otpauth-migration://"
    private static let maxScanLength = 8000
    private static let maxExportCodes = 200
    private static let maxNameLength = 80
    private static let maxUsernameLength = 200
    private static let algorithms: [UInt64: String] = [0: "SHA1", 1: "SHA1", 2: "SHA256", 3: "SHA512"]
    private static let digitCounts: [UInt64: Int] = [0: 6, 1: 6, 2: 8]
    private static let base32Letters = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
    /// Parts of a host name that say nothing about whose site it is.
    private static let plainLabels: Set<String> = [
        "www", "accounts", "account", "login", "auth", "signin", "app", "my", "id", "co", "com", "org", "net", "",
    ]

    private static var notACode: VaultError {
        .invalid("That QR code is not for two-factor sign-in. Scan the one the site shows when you turn it on.")
    }

    private static var damagedExport: VaultError {
        .invalid("That Google Authenticator QR code could not be read. Show it again there and scan it once more.")
    }

    // MARK: Text

    private static func cut(_ text: String, _ limit: Int) -> String {
        String(String.UnicodeScalarView(text.unicodeScalars.prefix(limit)))
    }

    /// Text from a QR code made safe to show and save: one line, no control characters, cut to fit.
    private static func oneLine(_ text: String, _ limit: Int) -> String {
        let words = text.unicodeScalars.split { scalar in
            switch scalar.properties.generalCategory {
            case .control, .format, .lineSeparator, .paragraphSeparator, .spaceSeparator: return true
            default: return false
            }
        }
        let joined = words.map { String(String.UnicodeScalarView($0)) }.joined(separator: " ")
        return Entries.trim(cut(joined, limit))
    }

    /// The text before and after the first `mark`, or nil when it is not there. Works on code
    /// points, so an accent after the mark does not hide it.
    private static func parted(_ text: String, _ mark: Unicode.Scalar) -> (before: String, after: String)? {
        let scalars = text.unicodeScalars
        guard let at = scalars.firstIndex(of: mark) else { return nil }
        return (String(scalars[..<at]), String(scalars[scalars.index(after: at)...]))
    }

    /// Percent escapes only: a plus sign stays, a broken escape is kept as written, and bytes
    /// that are not UTF-8 become the replacement character.
    static func unescaped(_ text: String) -> String {
        let bytes = Array(text.utf8)
        func hex(_ byte: UInt8) -> UInt8? {
            switch byte {
            case 0x30...0x39: return byte - 0x30
            case 0x41...0x46: return byte - 0x41 + 10
            case 0x61...0x66: return byte - 0x61 + 10
            default: return nil
            }
        }
        var out: [UInt8] = []
        var at = 0
        while at < bytes.count {
            if bytes[at] == 0x25, at + 2 < bytes.count, let high = hex(bytes[at + 1]), let low = hex(bytes[at + 2]) {
                out.append(high << 4 | low)
                at += 3
            } else {
                out.append(bytes[at])
                at += 1
            }
        }
        return String(decoding: out, as: UTF8.self)
    }

    private static func escaped(_ text: String, keepingAt: Bool = false) -> String {
        var out = ""
        for byte in text.utf8 {
            switch byte {
            case 0x30...0x39, 0x41...0x5A, 0x61...0x7A, 0x5F, 0x2E, 0x2D, 0x7E:
                out.unicodeScalars.append(Unicode.Scalar(byte))
            case 0x40 where keepingAt:
                out += "@"
            default:
                out += String(format: "%%%02X", Int(byte))
            }
        }
        return out
    }

    // MARK: Reading

    /// What a scanned QR code, tapped link or typed key sets up. Throws VaultError with words for the user.
    public static func read(_ text: String) throws -> CodeScan {
        let value = Entries.trim(text)
        let lowered = value.lowercased()
        if value.isEmpty || value.utf16.count > maxScanLength { throw notACode }
        if lowered.hasPrefix(exportPrefix) { return .export(try readExport(value)) }
        if !lowered.hasPrefix(linkPrefix) {
            if value.unicodeScalars.contains(":") { throw notACode }
            return .setup(CodeSetup(stored: try Totp.clean(value)))
        }
        if lowered.hasPrefix(linkPrefix + "hotp") {
            throw VaultError.invalid("This site uses counter-based codes, which Local Password does not support.")
        }
        return .setup(labelled(try Totp.clean(value)))
    }

    /// The code to add among the texts of a picture's QR codes. A picture may hold other codes,
    /// but only a link says what it is for. Throws VaultError when none is for two-factor sign-in.
    public static func pick(_ texts: [String]) throws -> CodeScan {
        var problem: Error?
        for text in texts where text.contains("://") {
            do { return try read(text) } catch { problem = problem ?? error }
        }
        throw problem ?? notACode
    }

    /// The names in an otpauth link that Totp.clean has accepted.
    private static func labelled(_ link: String) -> CodeSetup {
        var rest = String(link.unicodeScalars.dropFirst(linkPrefix.unicodeScalars.count))
        rest = parted(rest, "#")?.before ?? rest
        let query = parted(rest, "?")
        let label = unescaped(parted(query?.before ?? rest, "/")?.after ?? "")
        let named = parted(label, ":")
        var issuer = ""
        for pair in (query?.after ?? "").components(separatedBy: "&") {
            guard let option = parted(pair, "="), option.before.lowercased() == "issuer", !option.after.isEmpty else { continue }
            issuer = unescaped(option.after.replacingOccurrences(of: "+", with: " "))
        }
        return CodeSetup(stored: link, issuer: oneLine(issuer.isBlank ? named?.before ?? "" : issuer, maxNameLength),
                         account: oneLine(named?.after ?? label, maxUsernameLength))
    }

    static func base32(_ secret: [UInt8]) -> String {
        var out = ""
        var buffer = 0
        var bits = 0
        for byte in secret {
            buffer = buffer << 8 | Int(byte)
            bits += 8
            while bits >= 5 {
                bits -= 5
                out.append(base32Letters[(buffer >> bits) & 31])
            }
            buffer &= (1 << bits) - 1
        }
        if bits > 0 { out.append(base32Letters[(buffer << (5 - bits)) & 31]) }
        return out
    }

    /// An otpauth link for a key, shortened to fit by leaving out names.
    public static func makeLink(secret: [UInt8], issuer: String, account: String, algorithm: String = "SHA1",
                                digits: Int = 6) -> String {
        var options = "secret=" + base32(secret)
        if algorithm != "SHA1" { options += "&algorithm=" + algorithm }
        if digits != 6 { options += "&digits=\(digits)" }
        var label = escaped(account, keepingAt: true)
        var full = options
        if !issuer.isEmpty {
            label = escaped(issuer) + ":" + label
            full += "&issuer=" + escaped(issuer)
        }
        let link = "otpauth://totp/" + label + "?" + full
        return link.utf8.count <= Totp.maxLength ? link : "otpauth://totp/?" + options
    }

    // MARK: Google Authenticator's export (protobuf messages in base64)

    private struct Malformed: Error {}

    private enum Field {
        case number(UInt64)
        case bytes([UInt8])

        func small() throws -> UInt64 {
            guard case .number(let value) = self else { throw Malformed() }
            return value
        }

        func raw() throws -> [UInt8] {
            guard case .bytes(let value) = self else { throw Malformed() }
            return value
        }

        func text() throws -> String {
            guard let text = String(bytes: try raw(), encoding: .utf8) else { throw Malformed() }
            return text
        }
    }

    /// The whole numbers and byte strings of one message.
    private static func fields(_ data: [UInt8]) throws -> [(number: UInt64, value: Field)] {
        var found: [(number: UInt64, value: Field)] = []
        var at = 0
        func varint() throws -> UInt64 {
            var value: UInt64 = 0
            var shift: UInt64 = 0
            while true {
                if at >= data.count || shift > 63 { throw Malformed() }
                let byte = data[at]
                at += 1
                value |= UInt64(byte & 0x7f) << shift
                if byte & 0x80 == 0 { return value }
                shift += 7
            }
        }
        while at < data.count {
            let tag = try varint()
            let kind = tag & 7
            if kind == 0 {
                found.append((tag >> 3, .number(try varint())))
                continue
            }
            let length: UInt64
            switch kind {
            case 1: length = 8
            case 2: length = try varint()
            case 5: length = 4
            default: throw Malformed()
            }
            if length > UInt64(data.count - at) { throw Malformed() }
            if kind == 2 { found.append((tag >> 3, .bytes(Array(data[at..<at + Int(length)])))) }
            at += Int(length)
        }
        return found
    }

    /// One code, or nil for a kind Local Password cannot show (counter-based, or MD5).
    private static func exported(_ row: [UInt8]) throws -> CodeSetup? {
        var secret: [UInt8] = []
        var name = ""
        var issuer = ""
        var algorithm: UInt64 = 0
        var digits: UInt64 = 0
        var kind: UInt64 = 0
        for field in try fields(row) {
            switch field.number {
            case 1: secret = try field.value.raw()
            case 2: name = try field.value.text()
            case 3: issuer = try field.value.text()
            case 4: algorithm = try field.value.small()
            case 5: digits = try field.value.small()
            case 6: kind = try field.value.small()
            default: break
            }
        }
        guard kind == 0 || kind == 2, let algorithmName = algorithms[algorithm], let digitCount = digitCounts[digits] else {
            return nil
        }
        if let named = parted(name, ":"),
           issuer.isEmpty || Entries.trim(named.before).lowercased() == Entries.trim(issuer).lowercased() {
            name = named.after
            if issuer.isEmpty { issuer = named.before }
        }
        issuer = oneLine(issuer, maxNameLength)
        name = oneLine(name, maxUsernameLength)
        let link = makeLink(secret: secret, issuer: issuer, account: name, algorithm: algorithmName, digits: digitCount)
        guard (try? Totp.parse(link)) != nil else { return nil }
        return CodeSetup(stored: link, issuer: issuer, account: name)
    }

    /// The codes in one Google Authenticator export QR code.
    private static func readExport(_ link: String) throws -> CodeExport {
        let query = parted(parted(link, "#")?.before ?? link, "?")?.after ?? ""
        var data = ""
        for pair in query.components(separatedBy: "&") {
            guard let option = parted(pair, "="), option.before.lowercased() == "data" else { continue }
            // Some readers leave the base64 as it is, with + for itself rather than for a space.
            data = unescaped(option.after).replacingOccurrences(of: " ", with: "+")
                .replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        }
        while data.hasSuffix("=") { data.removeLast() }
        while data.count % 4 != 0 { data += "=" }
        guard !data.isEmpty, let payload = Data(base64Encoded: data) else { throw damagedExport }
        var result = CodeExport(setups: [])
        var index: UInt64 = 0
        var size: UInt64 = 1
        do {
            for field in try fields(Array(payload)) {
                switch field.number {
                case 1:
                    if let setup = try exported(try field.value.raw()) { result.setups.append(setup) } else { result.skipped += 1 }
                case 3: size = max(try field.value.small(), 1)
                case 4: index = try field.value.small()
                case 5: result.batchId = Int64(bitPattern: try field.value.small())
                default: break
                }
            }
        } catch is Malformed {
            throw damagedExport
        }
        if result.setups.isEmpty && result.skipped == 0 || result.setups.count > maxExportCodes || size > 100 || index >= size {
            throw damagedExport
        }
        result.index = Int(index)
        result.size = Int(size)
        return result
    }

    // MARK: Which login a code belongs to

    /// Letters and digits only, in lower case: "Git Hub" and "github" are one name.
    private static func squeezed(_ text: String) -> String {
        let kept = text.precomposedStringWithCompatibilityMapping.lowercased().unicodeScalars.filter { scalar in
            switch scalar.properties.generalCategory {
            case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter, .decimalNumber: return true
            default: return false
            }
        }
        return String(String.UnicodeScalarView(kept))
    }

    /// The telling parts of a web address: ["example"] for www.example.com/login.
    private static func hostLabels(_ text: String) -> Set<String> {
        let value = Entries.trim(text).lowercased()
        if value.isEmpty || value.unicodeScalars.contains(where: { $0.properties.isWhitespace }) { return [] }
        var rest = Substring(value)
        if let scheme = value.range(of: "://") { rest = value[scheme.upperBound...] }
        rest = rest.prefix { $0 != "/" && $0 != "?" && $0 != "#" }
        if let at = rest.lastIndex(of: "@") { rest = rest[rest.index(after: at)...] }
        rest = rest.prefix { $0 != ":" }
        let labels = rest.trimmingCharacters(in: CharacterSet(charactersIn: ".")).components(separatedBy: ".")
        guard labels.count >= 2, let last = labels.last, last.isEmpty || !last.allSatisfy(\.isNumber) else { return [] }
        return Set(labels.dropLast().map(squeezed)).subtracting(plainLabels)
    }

    /// How surely this login is for the code's site: 2 the same, 1 a longer name that starts with it, 0 no.
    private static func siteStrength(_ item: SavedPassword, _ setup: CodeSetup) -> Int {
        let issuer = squeezed(setup.issuer)
        if issuer.isEmpty { return 0 }
        let wanted = hostLabels(setup.issuer).union([issuer])
        if wanted.contains(squeezed(item.name)) || !hostLabels(item.url).isDisjoint(with: wanted)
            || !hostLabels(item.name).isDisjoint(with: wanted) {
            return 2
        }
        let words = Entries.words(item.name)
        return words.indices.dropFirst().contains { squeezed(words[..<$0].joined(separator: " ")) == issuer } ? 1 : 0
    }

    private static func sameAccount(_ item: SavedPassword, _ setup: CodeSetup) -> Bool {
        !setup.account.isBlank && Entries.trim(item.username).lowercased() == Entries.trim(setup.account).lowercased()
    }

    private static func canHold(_ item: SavedPassword) -> Bool {
        !item.archived && !RecoveryWords.isRecoveryWords(item)
    }

    /// Every login a code can go into, the likeliest first and the rest by name.
    public static func logins(for setup: CodeSetup, in items: [SavedPassword]) -> [SavedPassword] {
        let ranked = items.filter(canHold).map { item -> (rank: Int, key: String, item: SavedPassword) in
            let strength = siteStrength(item, setup)
            let same = strength > 0 && sameAccount(item, setup)
            return (strength * 2 + (same ? 1 : 0), Entries.nameKey(item.name), item)
        }
        return ranked.sorted { left, right in
            left.rank != right.rank ? left.rank > right.rank : Entries.codePointsAscending(left.key, right.key)
        }.map { $0.item }
    }

    /// The one login this code is most likely for, or nil when there is none or it is a toss-up.
    public static func suggested(for setup: CodeSetup, in items: [SavedPassword]) -> SavedPassword? {
        let ranked = items.filter(canHold).compactMap { item -> (rank: Int, item: SavedPassword)? in
            let strength = siteStrength(item, setup)
            return strength == 0 ? nil : (sameAccount(item, setup) ? 10 + strength : strength, item)
        }
        guard let best = ranked.map({ $0.rank }).max() else { return nil }
        let first = ranked.filter { $0.rank == best }
        return first.count == 1 ? first[0].item : nil
    }

    public static func newLoginName(for setup: CodeSetup, in items: [SavedPassword]) -> String {
        let title = setup.title.isEmpty ? untitled : setup.title
        let base = (try? Entries.cleanName(cut(title, maxNameLength))) ?? untitled
        let keys = Set(items.map { Entries.nameKey($0.name) })
        return keys.contains(Entries.nameKey(base)) ? Entries.numberedName(base, taken: keys) : base
    }

    /// The items with the code saved in the login called `name`, or in a new login; and that
    /// login's name. The changed or new login comes first, as edits do.
    public static func saving(_ setup: CodeSetup, into name: String?, in items: [SavedPassword],
                              now: String) throws -> (items: [SavedPassword], name: String) {
        let stored = try Totp.clean(setup.stored)
        guard let name else {
            let entry = SavedPassword(name: newLoginName(for: setup, in: items), password: "", username: setup.account,
                                      created: now, modified: now, extras: [Totp.key: .string(stored)])
            return ([entry] + items, entry.name)
        }
        guard let index = items.firstIndex(where: { $0.name == name }) else { throw VaultError.invalid("That login is gone.") }
        var rest = items
        var changed = rest.remove(at: index)
        changed.extras[Totp.key] = .string(stored)
        changed.modified = now
        return ([changed] + rest, changed.name)
    }

    /// Where each brought-in code goes, without asking about each one. A code joins a login only
    /// when it is clearly the one: the same site, the same or no user name, and no code yet.
    /// Anything less sure becomes a new login, so no saved code is ever replaced.
    public static func place(_ setups: [CodeSetup], in items: [SavedPassword]) throws -> [CodePlacement] {
        var placed: [CodePlacement] = []
        var names = items
        var filled = Set<String>()
        var seen: [TotpConfig] = []
        for setup in setups {
            let config = try Totp.parse(setup.stored)
            if let saved = items.first(where: { Totp.of($0) == config }) {
                placed.append(CodePlacement(setup: setup, name: saved.name, already: true))
                continue
            }
            if seen.contains(config) { continue }
            seen.append(config)
            let free = items.filter { item in
                !filled.contains(item.name) && item.extras[Totp.key]?.stringValue == nil
                    && (item.username.isBlank || setup.account.isEmpty || sameAccount(item, setup))
            }
            if let match = suggested(for: setup, in: free) {
                filled.insert(match.name)
                placed.append(CodePlacement(setup: setup, name: match.name))
                continue
            }
            let name = newLoginName(for: setup, in: names)
            names.append(SavedPassword(name: name, password: ""))
            placed.append(CodePlacement(setup: setup, name: name, isNew: true))
        }
        return placed
    }

    /// The items with every code from `place` saved.
    public static func saving(_ placed: [CodePlacement], in items: [SavedPassword], now: String) throws -> [SavedPassword] {
        var result = items
        for place in placed where !place.already {
            result = try saving(place.setup, into: place.isNew ? nil : place.name, in: result, now: now).items
        }
        return result
    }

    /// The logins the Codes view lists: not archived, with a code this version can show, by name.
    public static func codeLogins(_ items: [SavedPassword]) -> [SavedPassword] {
        items.filter { !$0.archived && Totp.of($0) != nil }
            .sorted { Entries.codePointsAscending(Entries.nameKey($0.name), Entries.nameKey($1.name)) }
    }
}
