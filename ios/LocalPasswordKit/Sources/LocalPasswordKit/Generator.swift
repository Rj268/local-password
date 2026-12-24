import Foundation

/// Random passwords, word passphrases and recovery keys, with the same rules as
/// random_password_generator.py and Generator.kt. Randomness comes from
/// SystemRandomNumberGenerator, which is the system's secure random source on Apple platforms.
public enum Generator {
    public static let strongBits = 75.0
    public static let veryWeakBits = 28.0
    public static let weakBits = 50.0
    public static let veryStrongBits = 100.0
    public static let meterCapBits = 256.0
    public static let minLength = 1
    public static let maxLength = 1024
    public static let minWords = 1
    public static let maxWords = 20
    public static let defaultWords = 6
    public static let separators = [" ", "-", "_", "."]
    static let passphraseDrawAttempts = 100
    static let passphraseCheckBelowBits = 80.0

    static let digits = "0123456789"
    static let lower = "abcdefghijklmnopqrstuvwxyz"
    static let upper = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    static let punctuation = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
    static let ambiguous = "0Oo1lI|"

    /// The EFF large word list (7,776 words), shipped unchanged with its licence.
    public static let wordlist: [String] = {
        guard let url = Bundle.module.url(forResource: "eff_large_wordlist", withExtension: "txt"),
              let text = try? String(contentsOf: url, encoding: .utf8) else { return [] }
        return text.split(whereSeparator: \.isNewline).compactMap { line in
            line.split(whereSeparator: \.isWhitespace).last.map(String.init)
        }
    }()

    /// The word list's licence and source, to show in the app.
    public static let wordlistNotice: String = {
        guard let url = Bundle.module.url(forResource: "eff_large_wordlist.LICENSE", withExtension: "txt"),
              let text = try? String(contentsOf: url, encoding: .utf8) else { return "" }
        return text
    }()

    public static let vocabulary: Set<String> = Set(wordlist)

    /// The characters to draw from. Letters can be limited to one case, and ambiguous or
    /// listed characters left out.
    public static func characterPool(uppercase: Bool = true, lowercase: Bool = true, digits useDigits: Bool = true,
                                     symbols: Bool = true, excludeAmbiguous: Bool = false,
                                     excluded: String = "") throws -> String {
        if !useDigits && !uppercase && !lowercase && !symbols {
            throw VaultError.invalid("Choose at least one character type.")
        }
        var base = ""
        if useDigits { base += digits }
        if lowercase { base += lower }
        if uppercase { base += upper }
        if symbols { base += punctuation }
        let omitted = Set(excluded).union(excludeAmbiguous ? Set(ambiguous) : [])
        let pool = String(base.filter { !omitted.contains($0) })
        if pool.isEmpty {
            throw VaultError.invalid(
                "These exclusions leave no characters. Enable a character type or remove an exclusion.")
        }
        return pool
    }

    /// A password of `length` characters with at least one from each kind in the pool
    /// when it is long enough, as the other apps do.
    public static func password(length: Int, pool: String) throws -> String {
        guard (minLength...maxLength).contains(length) else {
            throw VaultError.invalid("Password length must be between \(minLength) and \(maxLength).")
        }
        let unique = uniqueCharacters(pool)
        guard !unique.isEmpty else { throw VaultError.invalid("Choose at least one character type.") }
        var rng = SystemRandomNumberGenerator()
        let kinds = groups(unique)
        var characters: [Character] = []
        if length >= kinds.count {
            for kind in kinds { characters.append(kind.randomElement(using: &rng)!) }
        }
        while characters.count < length { characters.append(unique.randomElement(using: &rng)!) }
        characters.shuffle(using: &rng)
        return String(characters)
    }

    /// `wordCount` different words. From four to six words, a draw the vault passphrase
    /// rule would reject is drawn again, so a suggestion is always accepted as a vault
    /// passphrase. Seven or more words skip that slower check.
    public static func passphrase(wordCount: Int, separator: String = " ", capitalize: Bool = false,
                                  words: [String] = Generator.wordlist) throws -> String {
        try checkWords(wordCount, words)
        guard separators.contains(separator) else {
            throw VaultError.invalid("Choose a word separator: space, hyphen, underscore, or period.")
        }
        var rng = SystemRandomNumberGenerator()
        let distinct = Set(words).count
        let bits = entropy(wordCount, words.count)
        let check = bits >= Double(PassphrasePolicy.minBits) && bits < passphraseCheckBelowBits
        let known = words == wordlist ? vocabulary : Set(words)
        var result = ""
        for _ in 0..<passphraseDrawAttempts {
            var chosen: [String] = []
            while chosen.count < wordCount {
                let word = words.randomElement(using: &rng)!
                if !chosen.contains(word) || distinct < wordCount { chosen.append(word) }
            }
            if capitalize { chosen = chosen.map { $0.prefix(1).uppercased() + $0.dropFirst() } }
            result = chosen.joined(separator: separator)
            if !check || PassphrasePolicy.problem(chosen.joined(separator: " "), words: known) == nil { return result }
        }
        return result
    }

    /// Eight random words. The key is shown once and never stored.
    public static func recoveryKey(words: [String] = Generator.wordlist) throws -> String {
        try checkWords(Vault.recoveryWordCount, words)
        var rng = SystemRandomNumberGenerator()
        return (0..<Vault.recoveryWordCount).map { _ in words.randomElement(using: &rng)! }.joined(separator: " ")
    }

    static func checkWords(_ count: Int, _ words: [String]) throws {
        guard (minWords...maxWords).contains(count) else {
            throw VaultError.invalid("Word count must be between \(minWords) and \(maxWords).")
        }
        guard !words.isEmpty else { throw VaultError.invalid("The passphrase word list is empty.") }
    }

    // MARK: Strength

    public static func entropy(_ length: Int, _ poolSize: Int) -> Double {
        guard length > 0, poolSize > 1 else { return 0 }
        return Double(length) * log2(Double(poolSize))
    }

    public static func characterBits(length: Int, pool: String) -> Double {
        entropy(length, uniqueCharacters(pool).count)
    }

    public static func passphraseBits(wordCount: Int, wordlistSize: Int = Generator.wordlist.count) -> Double {
        entropy(wordCount, wordlistSize)
    }

    /// Bits from the kinds of character a saved password uses, as the other apps estimate it.
    public static func passwordStrengthBits(_ password: String) -> Double {
        let characters = Array(password.utf16)
        func has(_ set: String) -> Bool { characters.contains { set.utf16.contains($0) } }
        var size = 0
        if has(lower) { size += lower.count }
        if has(upper) { size += upper.count }
        if has(digits) { size += digits.count }
        if has(punctuation) { size += punctuation.count }
        let known = Set((lower + upper + digits + punctuation).utf16)
        size += Set(characters.filter { !known.contains($0) }).count
        return entropy(characters.count, size)
    }

    public enum Tier: String {
        case veryWeak = "Very weak", weak = "Weak", fair = "Fair", strong = "Strong", veryStrong = "Very strong"
    }

    public static func tier(_ bits: Double) -> Tier {
        if bits < veryWeakBits { return .veryWeak }
        if bits < weakBits { return .weak }
        if bits < strongBits { return .fair }
        if bits < veryStrongBits { return .strong }
        return .veryStrong
    }

    public static func meterFraction(_ bits: Double) -> Double { min(bits / meterCapBits, 1) }

    static func uniqueCharacters(_ text: String) -> [Character] {
        var seen = Set<Character>()
        return text.filter { seen.insert($0).inserted }.map { $0 }
    }

    static func groups(_ pool: [Character]) -> [[Character]] {
        let present = Set(pool)
        var kinds = [digits, lower, upper, punctuation].map { set in set.filter { present.contains($0) }.map { $0 } }
        let known = Set(digits + lower + upper + punctuation)
        kinds.append(pool.filter { !known.contains($0) })
        return kinds.filter { !$0.isEmpty }
    }
}

/// Asks two words of a new recovery key back, so a key that was never written down is caught.
public enum RecoveryCheck {
    public static let words = 2

    /// 0-based positions of the words to ask for, in order.
    public static func positions() -> [Int] {
        var rng = SystemRandomNumberGenerator()
        return Array(Array(0..<Vault.recoveryWordCount).shuffled(using: &rng).prefix(RecoveryCheck.words)).sorted()
    }

    public static func matches(recoveryKey: String, positions: [Int], answers: [String]) -> Bool {
        let keyWords = Vault.normalizeRecoveryKey(recoveryKey).split(separator: " ").map(String.init)
        guard answers.count == positions.count else { return false }
        return zip(positions, answers).allSatisfy { position, answer in
            keyWords.indices.contains(position) && Vault.normalizeRecoveryKey(answer) == keyWords[position]
        }
    }
}
