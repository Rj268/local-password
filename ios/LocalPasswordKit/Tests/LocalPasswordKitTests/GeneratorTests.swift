import Foundation
import LocalPasswordKit
import XCTest

/// The generator, the vault passphrase rule and the recovery-key check, against the
/// vectors the desktop and Android tests use.
final class GeneratorTests: XCTestCase {
    func testWordListIsTheUnchangedEffList() {
        XCTAssertEqual(Generator.wordlist.count, 7776)
        XCTAssertEqual(Generator.vocabulary.count, 7776)
        XCTAssertEqual(Generator.wordlist.first, "abacus")
        XCTAssertEqual(Generator.wordlist.last, "zoom")
    }

    func testPassphraseLimitsAndCommonListMatchTheDesktop() throws {
        let vectors = try SharedFixtures.json("passphrase_policy_vectors.json")
        XCTAssertEqual(vectors["min_length"]?.intValue, Int64(PassphrasePolicy.minLength))
        XCTAssertEqual(vectors["min_bits"]?.intValue, Int64(PassphrasePolicy.minBits))
        XCTAssertEqual(vectors["max_pattern_length"]?.intValue, Int64(PassphrasePolicy.maxPatternLength))
        XCTAssertEqual(vectors["max_estimate_length"]?.intValue, Int64(PassphrasePolicy.maxEstimateLength))
        XCTAssertEqual(vectors["max_word_length"]?.intValue, Int64(PassphrasePolicy.maxWordLength))
        XCTAssertEqual(vectors["accented_letters"]?.stringValue, PassphrasePolicy.accentedLetters)
        XCTAssertEqual(vectors["plain_letters"]?.stringValue, PassphrasePolicy.plainLetters)
        XCTAssertEqual(vectors["common_words"]?.intValue, Int64(PassphrasePolicy.commonWordLines.count))
        XCTAssertEqual(vectors["keyboard_rows"]?.arrayValue?.strings, PassphrasePolicy.keyboardRows)
        XCTAssertEqual(Set(vectors["common_passwords"]?.arrayValue?.strings ?? []), PassphrasePolicy.commonPasswords)
    }

    func testPassphraseEstimatesAndDecisionsMatchTheDesktop() throws {
        let cases = try SharedFixtures.json("passphrase_policy_vectors.json")["cases"]?.arrayValue?.objects ?? []
        XCTAssertGreaterThan(cases.count, 40)
        for item in cases {
            let passphrase = item["passphrase"]?.stringValue ?? ""
            let label = String(passphrase.prefix(40))
            XCTAssertEqual(PassphrasePolicy.estimateBits(passphrase), item["bits"]?.doubleValue ?? -1,
                           accuracy: 1e-9, label)
            XCTAssertEqual(PassphrasePolicy.problem(passphrase) == nil, item["accepted"]?.boolValue, label)
        }
    }

    func testNamesAndPlacesAreEasyToGuess() {
        for weak in ["Christopher1985", "California2023", "Jonathan&Rebecca", "Manchester2024!", "Contraseña2024"] {
            XCTAssertNotNil(PassphrasePolicy.problem(weak), weak)
            XCTAssertEqual(PassphrasePolicy.rating(weak)?.rating, .tooWeak, weak)
        }
    }

    func testPassphraseGuidanceSaysWhatToDo() {
        XCTAssertTrue(PassphrasePolicy.problem("short")!.contains("at least 8"))
        XCTAssertTrue(PassphrasePolicy.problem("password")!.contains("common passwords"))
        let message = PassphrasePolicy.problem("correct-battery-staple")!
        XCTAssertTrue(message.contains("50 needed"))
        XCTAssertTrue(message.contains("random words"))
        XCTAssertNil(PassphrasePolicy.rating(""))
        XCTAssertEqual(PassphrasePolicy.rating("password")?.rating, .tooWeak)
    }

    func testGeneratedPassphrasesAreAcceptedAsVaultPassphrases() throws {
        for _ in 0..<200 {
            let passphrase = try Generator.passphrase(wordCount: 4)
            XCTAssertEqual(Set(passphrase.split(separator: " ")).count, 4, passphrase)
            XCTAssertNil(PassphrasePolicy.problem(passphrase), passphrase)
        }
        // The list has four words with a hyphen of their own, such as "yo-yo".
        let plain = Generator.wordlist.filter { !$0.contains("-") }
        let joined = try Generator.passphrase(wordCount: 5, separator: "-", capitalize: true, words: plain)
        let parts = joined.split(separator: "-")
        XCTAssertEqual(parts.count, 5)
        XCTAssertTrue(parts.allSatisfy { $0.first!.isUppercase })
        XCTAssertThrowsError(try Generator.passphrase(wordCount: 0))
        XCTAssertThrowsError(try Generator.passphrase(wordCount: 21))
        XCTAssertThrowsError(try Generator.passphrase(wordCount: 4, separator: "+"))
    }

    func testPasswordsUseThePoolAndEveryKindOfCharacter() throws {
        let pool = try Generator.characterPool()
        XCTAssertEqual(pool.count, 10 + 26 + 26 + 32)
        for length in [4, 5, 20, 64] {
            for _ in 0..<50 {
                let password = try Generator.password(length: length, pool: pool)
                XCTAssertEqual(password.count, length)
                XCTAssertTrue(password.allSatisfy { pool.contains($0) })
                XCTAssertTrue(password.contains { $0.isNumber })
                XCTAssertTrue(password.contains { $0.isLowercase })
                XCTAssertTrue(password.contains { $0.isUppercase })
                XCTAssertTrue(password.contains { !$0.isLetter && !$0.isNumber })
            }
        }
        XCTAssertThrowsError(try Generator.password(length: 0, pool: pool))
        XCTAssertThrowsError(try Generator.password(length: 1025, pool: pool))
        XCTAssertThrowsError(try Generator.characterPool(uppercase: false, lowercase: false, digits: false, symbols: false))
        XCTAssertThrowsError(try Generator.characterPool(uppercase: false, lowercase: false, symbols: false,
                                                         excluded: "0123456789"))
    }

    func testCharacterOptionsLeaveOutWhatWasAsked() throws {
        let pool = try Generator.characterPool(uppercase: false, symbols: false, excludeAmbiguous: true, excluded: "xyz")
        for character in "0Oo1lI|xyzABC!" { XCTAssertFalse(pool.contains(character), String(character)) }
        XCTAssertTrue(pool.contains("a"))
        XCTAssertTrue(pool.contains("9"))
    }

    func testStrengthMatchesTheOtherApps() {
        XCTAssertEqual(Generator.passwordStrengthBits("abc"), 3 * log2(26), accuracy: 1e-9)
        XCTAssertEqual(Generator.passwordStrengthBits("aB3!"), 4 * log2(94), accuracy: 1e-9)
        XCTAssertEqual(Generator.tier(20), .veryWeak)
        XCTAssertEqual(Generator.tier(40), .weak)
        XCTAssertEqual(Generator.tier(60), .fair)
        XCTAssertEqual(Generator.tier(80), .strong)
        XCTAssertEqual(Generator.tier(120), .veryStrong)
        XCTAssertEqual(Generator.passphraseBits(wordCount: 6), 6 * log2(7776), accuracy: 1e-9)
    }

    func testRecoveryKeysAreEightListWordsAndTheCheckAsksTwo() throws {
        let key = try Generator.recoveryKey()
        let words = key.split(separator: " ").map(String.init)
        XCTAssertEqual(words.count, Vault.recoveryWordCount)
        XCTAssertTrue(words.allSatisfy { Generator.vocabulary.contains($0) })
        for _ in 0..<50 {
            let positions = RecoveryCheck.positions()
            XCTAssertEqual(positions.count, 2)
            XCTAssertEqual(positions, positions.sorted())
            XCTAssertEqual(Set(positions).count, 2)
            XCTAssertTrue(positions.allSatisfy { (0..<8).contains($0) })
        }
        let sample = "one two three four five six seven eight"
        XCTAssertTrue(RecoveryCheck.matches(recoveryKey: sample, positions: [1, 6], answers: [" TWO", "seven "]))
        XCTAssertFalse(RecoveryCheck.matches(recoveryKey: sample, positions: [1, 6], answers: ["two", "six"]))
        XCTAssertFalse(RecoveryCheck.matches(recoveryKey: sample, positions: [1, 6], answers: ["two"]))
    }

    func testFaceIdUnlockOpensTheVaultWithItsDataKey() throws {
        let blob = try SharedFixtures.bytes("computer.vault")
        let opened = try Vault.open(secret: "correct horse", file: blob)
        let again = try Vault.open(dataKey: opened.dataKey, file: blob)
        XCTAssertEqual(again.items, opened.items)
        XCTAssertEqual(try Vault.save(again, items: again.items).prefix(168), blob.prefix(168))
        var wrong = opened.dataKey
        wrong[0] ^= 1
        XCTAssertThrowsError(try Vault.open(dataKey: wrong, file: blob)) { XCTAssertEqual($0 as? VaultError, .wrongSecret) }
    }
}
