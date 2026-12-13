import Foundation

/// Vault passphrases protect a file that can be attacked offline, so new ones must clear a
/// pattern-aware estimate rather than length alone. The same rules as
/// random_password_generator.py and PassphrasePolicy.kt, checked against
/// passphrase_policy_vectors.json.
public enum PassphrasePolicy {
    public static let minLength = 8
    public static let minBits = 50
    public static let strongBits = 65
    public static let veryStrongBits = 80
    public static let maxPatternLength = 24
    public static let maxEstimateLength = 256
    public static let keyboardRows = ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm", "!@#$%^&*()"]
    static let punctuation: [UInt32] = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~".unicodeScalars.map(\.value)
    static let separators: [UInt32] = " -_.".unicodeScalars.map(\.value)
    static let separatorCount = 4

    public static let commonPasswords: Set<String> = [
        "000000", "00000000", "1111", "111111", "11111111", "112233", "121212", "123123", "123321", "1234",
        "12345", "123456", "1234567", "12345678", "123456789", "1234567890", "123qwe", "159753", "1q2w3e",
        "1q2w3e4r", "1q2w3e4r5t", "1qaz2wsx", "654321", "666666", "696969", "88888888", "987654321",
        "a123456", "aa123456", "abc123", "abc12345", "abcd1234", "abcdef", "admin", "admin123",
        "administrator", "amanda", "america", "andrew", "angel", "apple", "april", "arsenal", "asd123",
        "asdfgh", "asdfghjkl", "ashley", "august", "autumn", "baby", "babygirl", "barcelona", "baseball",
        "basketball", "batman", "blessed", "buddy", "buster", "changeme", "charlie", "cheese", "chelsea",
        "chocolate", "coffee", "computer", "cookie", "corvette", "cowboy", "daniel", "december", "default",
        "dragon", "facebook", "family", "february", "ferrari", "flower", "football", "forever", "freedom",
        "friday", "friends", "george", "ginger", "google", "guest", "harley", "heaven", "hello",
        "hello123", "hockey", "hunter", "iloveu", "iloveyou", "internet", "january", "jennifer", "jessica",
        "jesus", "jordan", "joshua", "july", "june", "killer", "letmein", "letmein1", "linux", "liverpool",
        "localpassword", "login", "london", "love", "lovely", "loveme", "lover", "madrid", "maggie",
        "march", "master", "matthew", "michael", "microsoft", "monday", "money", "monkey", "mustang",
        "mypassword", "newyork", "nicole", "november", "october", "paris", "pass", "pass123", "passpass",
        "password", "password1", "password123", "pepper", "pokemon", "princess", "qazwsx", "qweasd",
        "qwer1234", "qwerty", "qwerty1", "qwerty123", "qwertyuiop", "ranger", "robert", "root", "samsung",
        "secret", "secret123", "september", "shadow", "soccer", "spiderman", "spring", "starwars",
        "summer", "sunday", "sunshine", "superman", "temp", "temp123", "test", "test123", "testing",
        "thomas", "tigger", "trustno1", "twitter", "vault", "welcome", "welcome1", "whatever", "windows",
        "winter", "zaq12wsx", "zxcvbnm",
    ]

    static let leetTables: [[Character: Character]] = [
        ["0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"],
        ["0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"],
    ]

    /// Why a new vault passphrase is not acceptable, or nil when it is.
    public static func problem(_ passphrase: String, words: Set<String> = Generator.vocabulary) -> String? {
        if passphrase.unicodeScalars.count < minLength {
            return "Use at least \(minLength) characters for the passphrase."
        }
        if commonPasswords.contains(asciiLower(passphrase.trimmingCharacters(in: .whitespacesAndNewlines))) {
            return "That passphrase is on lists of common passwords. Choose something else."
        }
        let bits = estimateBits(passphrase, words: words)
        if bits < Double(minBits) {
            return "That passphrase is too easy to guess (about \(Int(bits.rounded())) bits; \(minBits) needed). "
                + "Try four or more random words."
        }
        return nil
    }

    public enum Rating: String {
        case tooWeak = "Too weak", acceptable = "Acceptable", strong = "Strong", veryStrong = "Very strong"
    }

    /// Live feedback for a passphrase being chosen, or nil while the field is empty.
    public static func rating(_ passphrase: String, words: Set<String> = Generator.vocabulary) -> (rating: Rating, bits: Double)? {
        if passphrase.isEmpty { return nil }
        let bits = estimateBits(passphrase, words: words)
        let short = passphrase.unicodeScalars.count < minLength
        if short || bits < Double(minBits) { return (.tooWeak, bits) }
        if bits < Double(strongBits) { return (.acceptable, bits) }
        if bits < Double(veryStrongBits) { return (.strong, bits) }
        return (.veryStrong, bits)
    }

    /// Pattern-aware strength estimate in bits for a human-chosen secret: the cheapest way
    /// to build the text from common passwords, list words (with capitals and l33t
    /// substitutions), keyboard runs, sequences, years and repeats, charging every other
    /// character as a random pick from the alphabet in use. An estimate, not a guarantee.
    public static func estimateBits(_ password: String, words: Set<String> = Generator.vocabulary) -> Double {
        let text: [UInt32] = password.unicodeScalars.prefix(maxEstimateLength).map(\.value)
        if text.isEmpty { return 0 }
        let pool = poolSize(text)
        let charBits = pool > 1 ? log2(Double(pool)) : 0
        let separatorBits = min(charBits, log2(Double(separatorCount)))
        var best = [Double](repeating: .infinity, count: text.count + 1)
        best[0] = 0
        // runs[unit]: how many characters in a row, ending here, equal the one `unit` before.
        var runs = [Int](repeating: 0, count: text.count / 2 + 1)
        for end in 1...text.count {
            let last = text[end - 1]
            let step = separators.contains(last) ? separatorBits : charBits
            best[end] = best[end - 1] + step
            var start = max(0, end - maxPatternLength)
            while start < end - 2 {
                if let cost = patternCost(text, start, end, words, charBits), best[start] + cost < best[end] {
                    best[end] = best[start] + cost
                }
                start += 1
            }
            // Back-to-back copies of a unit cost the first copy plus log2(copies), at any length.
            let units = min(end - 1, runs.count - 1)
            if units >= 1 {
                for unit in 1...units {
                    runs[unit] = text[end - 1] == text[end - 1 - unit] ? runs[unit] + 1 : 0
                    let copies = (runs[unit] + unit) / unit
                    if copies >= 2 {
                        let cost = best[end - (copies - 1) * unit] + log2(Double(copies))
                        if cost < best[end] { best[end] = cost }
                    }
                }
            }
        }
        return best[text.count]
    }

    static func inRange(_ value: UInt32, _ low: Unicode.Scalar, _ high: Unicode.Scalar) -> Bool {
        value >= low.value && value <= high.value
    }

    static func isLower(_ value: UInt32) -> Bool { inRange(value, "a", "z") }
    static func isUpper(_ value: UInt32) -> Bool { inRange(value, "A", "Z") }
    static func isDigit(_ value: UInt32) -> Bool { inRange(value, "0", "9") }
    static func isPunctuation(_ value: UInt32) -> Bool { punctuation.contains(value) }

    static func poolSize(_ text: [UInt32]) -> Int {
        var size = 0
        if text.contains(where: isLower) { size += 26 }
        if text.contains(where: isUpper) { size += 26 }
        if text.contains(where: isDigit) { size += 10 }
        if text.contains(where: isPunctuation) { size += punctuation.count }
        let extras = Set(text.filter { !isLower($0) && !isUpper($0) && !isDigit($0) && !isPunctuation($0) })
        return size + extras.count
    }

    static func patternCost(_ text: [UInt32], _ start: Int, _ end: Int, _ words: Set<String>,
                            _ charBits: Double) -> Double? {
        let token = Array(text[start..<end])
        let costs = [dictionaryCost(token, words), sequenceCost(token), keyboardCost(token), yearCost(token),
                     repeatCost(token, text, start, charBits)]
        return costs.compactMap { $0 }.min()
    }

    static func isAscii(_ token: [UInt32]) -> Bool { token.allSatisfy { $0 < 128 } }

    static func asString(_ token: [UInt32]) -> String {
        var view = String.UnicodeScalarView()
        for value in token { if let scalar = Unicode.Scalar(value) { view.append(scalar) } }
        return String(view)
    }

    static func asciiLower(_ text: String) -> String {
        var view = String.UnicodeScalarView()
        for scalar in text.unicodeScalars {
            view.append(isUpper(scalar.value) ? Unicode.Scalar(scalar.value + 32)! : scalar)
        }
        return String(view)
    }

    static func caseBits(_ token: [UInt32]) -> Double {
        let upper = token.filter(isUpper).count
        let lower = token.filter(isLower).count
        if upper == 0 { return 0 }
        if lower == 0 || (upper == 1 && isUpper(token[0])) { return 1 }
        return Double(min(upper, lower)) + 1
    }

    /// Only ASCII tokens get here, so working on Characters matches the other apps.
    static func dictionaryCost(_ token: [UInt32], _ words: Set<String>) -> Double? {
        if token.count < 3 || !isAscii(token) { return nil }
        let lowered = Array(asciiLower(asString(token)))
        var vocabularies: [(Set<String>, Double)] = [(commonPasswords, log2(Double(commonPasswords.count)))]
        if words.count > 1 { vocabularies.append((words, log2(Double(words.count)))) }
        var best: Double?
        let tables: [[Character: Character]?] = [nil] + leetTables.map { Optional($0) }
        for table in tables {
            let candidate: [Character] = table.map { map in lowered.map { map[$0] ?? $0 } } ?? lowered
            let substitutions = zip(lowered, candidate).filter { $0 != $1 }.count
            if table != nil && substitutions == 0 { continue }
            let word = String(candidate)
            for (vocabulary, base) in vocabularies where vocabulary.contains(word) {
                let cost = base + caseBits(token) + Double(substitutions)
                if best == nil || cost < best! { best = cost }
            }
        }
        return best
    }

    static func sequenceCost(_ token: [UInt32]) -> Double? {
        if token.count < 3 { return nil }
        let ranges: [(Unicode.Scalar, Unicode.Scalar)] = [("a", "z"), ("A", "Z"), ("0", "9")]
        for (low, high) in ranges where token.allSatisfy({ inRange($0, low, high) }) {
            let step = Int(token[1]) - Int(token[0])
            if step != 1 && step != -1 { return nil }
            for k in 0..<(token.count - 1) where Int(token[k + 1]) - Int(token[k]) != step { return nil }
            let descending = step == -1 ? 1.0 : 0.0
            let size = Int(high.value - low.value) + 1
            return log2(Double(size)) + log2(Double(token.count)) + descending
        }
        return nil
    }

    static func keyboardCost(_ token: [UInt32]) -> Double? {
        if token.count < 4 { return nil }
        let lowered = asciiLower(asString(token))
        for row in keyboardRows where row.contains(lowered) || String(row.reversed()).contains(lowered) {
            return log2(Double(keyboardRows.count * 2 * 10)) + log2(Double(token.count)) + caseBits(token)
        }
        return nil
    }

    static func yearCost(_ token: [UInt32]) -> Double? {
        if token.count != 4 || !token.allSatisfy(isDigit) { return nil }
        guard let year = Int(asString(token)), (1900...2099).contains(year) else { return nil }
        return log2(200)
    }

    static func repeatCost(_ token: [UInt32], _ text: [UInt32], _ start: Int, _ charBits: Double) -> Double? {
        if token.count < 3 { return nil }
        if token.allSatisfy({ $0 == token[0] }) { return charBits + log2(Double(token.count)) }
        if start > 0 && occursBefore(token, text, start) {
            return log2(Double(start)) + log2(Double(token.count))
        }
        return nil
    }

    static func occursBefore(_ token: [UInt32], _ text: [UInt32], _ limit: Int) -> Bool {
        var from = 0
        while from + token.count <= limit {
            if text[from..<(from + token.count)].elementsEqual(token) { return true }
            from += 1
        }
        return false
    }
}
