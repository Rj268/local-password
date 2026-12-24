import CryptoKit
import Foundation

/// Recovery words entries: a wallet seed phrase or another app's recovery words, kept in the
/// password field one space apart, with "kind": "recovery_words". They are never offered in
/// AutoFill, never sent to the breach check, and never counted as weak or reused.
/// As RecoveryWords.kt, checked against recovery_words_vectors.json.
public enum RecoveryWords {
    public static let kindKey = "kind"
    public static let kind = "recovery_words"
    public static let maxWords = 48
    public static let maxLength = 1000

    public static func isRecoveryWords(_ item: SavedPassword) -> Bool {
        item.extras[kindKey] == .string(kind)
    }

    /// True for an entry with a password: not recovery words, not a login with only a passkey or a code.
    public static func holdsPassword(_ item: SavedPassword) -> Bool {
        !item.password.isEmpty && !isRecoveryWords(item)
    }

    public static func passwordEntries(_ items: [SavedPassword]) -> [SavedPassword] {
        items.filter(holdsPassword)
    }

    public static func marked(_ extras: [String: JSONValue]) -> [String: JSONValue] {
        var result = extras
        result[kindKey] = .string(kind)
        return result
    }

    /// The characters Python's str.split() splits on.
    static func isSpace(_ scalar: Unicode.Scalar) -> Bool {
        switch scalar.value {
        case 0x09...0x0D, 0x1C...0x20, 0x85, 0xA0, 0x1680, 0x2000...0x200A, 0x2028, 0x2029, 0x202F, 0x205F, 0x3000:
            return true
        default:
            return false
        }
    }

    /// "1." or "12)" or "3:" at the start of a word, ASCII digits only.
    static func withoutNumbering(_ word: [Unicode.Scalar]) -> [Unicode.Scalar] {
        var index = 0
        while index < word.count, index < 2, PassphrasePolicy.isDigit(word[index].value) { index += 1 }
        let marks: [Unicode.Scalar] = [".", ")", ":"]
        guard index > 0, index < word.count, marks.contains(word[index]) else { return word }
        return Array(word[(index + 1)...])
    }

    /// The stored form: the words in order, one space apart, with list numbering and trailing
    /// commas or semicolons removed. A bare number stays.
    public static func clean(_ text: String) throws -> String {
        let pieces = Array(text.unicodeScalars).split(whereSeparator: isSpace)
        let words: [String] = pieces.compactMap { piece in
            var word = withoutNumbering(Array(piece))
            while let last = word.last, last == "," || last == ";" { word.removeLast() }
            return word.isEmpty ? nil : String(String.UnicodeScalarView(word))
        }
        if words.isEmpty { throw VaultError.invalid("Enter the recovery words to save.") }
        let joined = words.joined(separator: " ")
        if words.count > maxWords || joined.unicodeScalars.count > maxLength {
            throw VaultError.invalid("That is more than \(maxWords) words. Save each set of recovery words as its own entry.")
        }
        return joined
    }

    public static func words(_ stored: String) -> [String] {
        stored.split(separator: " ").map(String.init)
    }
}

/// Strength for the health checks, as StrengthCheck.kt: bits from the character classes,
/// lowered to the pattern-aware estimate when it finds a common password, word, keyboard run,
/// sequence, year or repeat, and only under the line a vault passphrase must clear.
public enum Strength {
    public static let patternWeakBits = Double(PassphrasePolicy.minBits)

    public static func bits(_ password: String, words: Set<String> = Generator.vocabulary) -> Double {
        let charset = Generator.passwordStrengthBits(password)
        let pattern = PassphrasePolicy.estimateBits(password, words: words)
        return pattern < patternWeakBits && pattern < charset ? pattern : charset
    }

    public static func isWeak(_ item: SavedPassword, words: Set<String> = Generator.vocabulary) -> Bool {
        bits(item.password, words: words) < Generator.strongBits
    }
}

/// The counts the Security checkup shows.
public struct PasswordHealth: Equatable {
    public var weak = 0
    public var reused = 0
    public var older = 0
    public var attention = 0
    public var breached = 0

    public init(weak: Int = 0, reused: Int = 0, older: Int = 0, attention: Int = 0, breached: Int = 0) {
        self.weak = weak
        self.reused = reused
        self.older = older
        self.attention = attention
        self.breached = breached
    }
}

/// Review filters for the Security checkup, as HealthReview.kt.
public enum HealthReview: String, CaseIterable {
    case all, weak, reused, older, breached
}

/// Weak, reused and older passwords, worked out on the device. As the health rules in Vault.kt.
public struct Health {
    public static let staleDays = 180

    public let items: [SavedPassword]
    public let today: Date
    public let breached: Set<String>
    private var weakNames: Set<String> = []
    private var reusedGroups: [String: [String]] = [:]

    /// `breached` holds the SHA-1 (upper-case hex) of passwords a breach check found.
    public init(items: [SavedPassword], today: Date = Date(), breached: Set<String> = []) {
        self.items = items
        self.today = today
        self.breached = breached
        for item in RecoveryWords.passwordEntries(items) {
            if Strength.isWeak(item) { weakNames.insert(item.name) }
            reusedGroups[item.password, default: []].append(item.name)
        }
        reusedGroups = reusedGroups.filter { $0.value.count > 1 }
    }

    public func isWeak(_ item: SavedPassword) -> Bool { weakNames.contains(item.name) && RecoveryWords.holdsPassword(item) }

    /// The other logins with the same password.
    public func reusedWith(_ item: SavedPassword) -> [String] {
        guard RecoveryWords.holdsPassword(item) else { return [] }
        return (reusedGroups[item.password] ?? []).filter { $0 != item.name }
    }

    public func isBreached(_ item: SavedPassword) -> Bool {
        RecoveryWords.holdsPassword(item) && breached.contains(BreachCheck.sha1Hex(item.password))
    }

    /// The day the password last changed: modified, else created.
    public static func changedDay(_ item: SavedPassword) -> Date? {
        let stamp = item.modified.count >= 10 ? item.modified : item.created
        guard stamp.count >= 10 else { return nil }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "UTC")
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.date(from: String(stamp.prefix(10)))
    }

    public func isOlder(_ item: SavedPassword) -> Bool {
        guard RecoveryWords.holdsPassword(item), let changed = Health.changedDay(item) else { return false }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        let days = calendar.dateComponents([.day], from: changed, to: calendar.startOfDay(for: today)).day ?? 0
        return days >= Health.staleDays
    }

    public func needsAttention(_ item: SavedPassword) -> Bool {
        RecoveryWords.holdsPassword(item)
            && (isWeak(item) || !reusedWith(item).isEmpty || isOlder(item) || isBreached(item))
    }

    public func matches(_ item: SavedPassword, _ review: HealthReview) -> Bool {
        guard RecoveryWords.holdsPassword(item) else { return false }
        switch review {
        case .all: return needsAttention(item)
        case .weak: return isWeak(item)
        case .reused: return !reusedWith(item).isEmpty
        case .older: return isOlder(item)
        case .breached: return isBreached(item)
        }
    }

    /// Counts over logins that are not archived.
    public var summary: PasswordHealth {
        let active = RecoveryWords.passwordEntries(items.filter { !$0.archived })
        let scoped = Health(items: active, today: today, breached: breached)
        var groups: Set<String> = []
        for item in active where !scoped.reusedWith(item).isEmpty { groups.insert(item.password) }
        return PasswordHealth(
            weak: active.filter(scoped.isWeak).count,
            reused: groups.count,
            older: active.filter(scoped.isOlder).count,
            attention: active.filter(scoped.needsAttention).count,
            breached: active.filter(scoped.isBreached).count)
    }
}

/// Breach counts by password SHA-1, and how many distinct passwords could not be checked.
public struct BreachResults {
    public var counts: [String: Int] = [:]
    public var failed = 0
    public var problem: Error?
}

/// Have I Been Pwned range checks (k-anonymity), as BreachCheck.kt. Only the first five hex
/// characters of a password's SHA-1 are passed to `fetch`; the rest is matched here.
/// One range request's outcome: the response body, or the error that stopped it.
struct RangeAnswer: @unchecked Sendable {
    let prefix: String
    let body: String?
    let error: Error?
}

public enum BreachCheck {
    public static let rangeUrl = "https://api.pwnedpasswords.com/range/"
    public static let maxRangeBytes = 2 * 1024 * 1024
    public static let workers = 4

    public static func sha1Hex(_ password: String) -> String {
        Insecure.SHA1.hash(data: Data(password.utf8)).map { String(format: "%02X", $0) }.joined()
    }

    public static func validPrefix(_ prefix: String) -> Bool {
        prefix.unicodeScalars.count == 5 && prefix.uppercased().unicodeScalars.allSatisfy {
            PassphrasePolicy.isDigit($0.value) || PassphrasePolicy.inRange($0.value, "A", "F")
        }
    }

    /// The breach count for a SHA-1 suffix in a range response, or 0. An unreadable count still means found.
    public static func matchRange(_ body: String, suffix: String) -> Int {
        let want = suffix.trimmingCharacters(in: .whitespaces).uppercased()
        for raw in body.split(omittingEmptySubsequences: true, whereSeparator: { $0 == "\n" || $0 == "\r\n" || $0 == "\r" }) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            guard let colon = line.firstIndex(of: ":"),
                  line[..<colon].trimmingCharacters(in: .whitespaces).uppercased() == want else { continue }
            guard let count = Int(line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)) else { return 1 }
            return max(count, 0)
        }
        return 0
    }

    /// Checks each distinct password, a few ranges at a time. A range that cannot be fetched does
    /// not stop the others: its passwords count as failed and the first error is kept.
    public static func check(_ passwords: [String],
                             fetch: @escaping @Sendable (String) async throws -> String) async -> BreachResults {
        var seen: Set<String> = []
        let digests = passwords.map(sha1Hex).filter { seen.insert($0).inserted }
        var byPrefix: [String: [String]] = [:]
        var order: [String] = []
        for digest in digests {
            let prefix = String(digest.prefix(5))
            if byPrefix[prefix] == nil { order.append(prefix) }
            byPrefix[prefix, default: []].append(digest)
        }
        var results = BreachResults()
        // Answers and errors are kept apart. Built with Swift 6.3 (Xcode 26) in release mode, a
        // successful Result<String, Error> read back from a dictionary came out as nil.
        var bodies: [String: String] = [:]
        var errors: [String: Error] = [:]
        var index = 0
        while index < order.count {
            let batch = order[index..<min(index + workers, order.count)]
            let answers = await withTaskGroup(of: RangeAnswer.self, returning: [RangeAnswer].self) { group in
                for prefix in batch {
                    group.addTask {
                        do { return RangeAnswer(prefix: prefix, body: try await fetch(prefix), error: nil) } catch {
                            return RangeAnswer(prefix: prefix, body: nil, error: error)
                        }
                    }
                }
                var collected: [RangeAnswer] = []
                for await answer in group { collected.append(answer) }
                return collected
            }
            for answer in answers {
                if let body = answer.body { bodies[answer.prefix] = body }
                if let error = answer.error { errors[answer.prefix] = error }
            }
            index += workers
        }
        for prefix in order {
            let digestsHere = byPrefix[prefix] ?? []
            if let body = bodies[prefix] {
                for digest in digestsHere {
                    results.counts[digest] = matchRange(body, suffix: String(digest.dropFirst(5)))
                }
            } else {
                results.failed += digestsHere.count
                if results.problem == nil, let error = errors[prefix] { results.problem = error }
            }
        }
        return results
    }
}
