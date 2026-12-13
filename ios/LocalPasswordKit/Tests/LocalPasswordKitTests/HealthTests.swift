import LocalPasswordKit
import XCTest

/// Recovery words, password strength and the breach check, against recovery_words_vectors.json,
/// strength_corpus.json and breach_vectors.json, shared with the computer and Android.
final class HealthTests: XCTestCase {
    func testRecoveryWords() throws {
        let vectors = try SharedFixtures.json("recovery_words_vectors.json")
        XCTAssertEqual(Int64(RecoveryWords.maxWords), vectors["max_words"]?.intValue)
        XCTAssertEqual(Int64(RecoveryWords.maxLength), vectors["max_length"]?.intValue)
        for row in vectors["clean"]?.arrayValue?.objects ?? [] {
            XCTAssertEqual(try RecoveryWords.clean(row["input"]!.stringValue!), row["stored"]?.stringValue,
                           row["name"]?.stringValue ?? "")
        }
        for row in vectors["rejected"]?.arrayValue?.objects ?? [] {
            XCTAssertThrowsError(try RecoveryWords.clean(row["input"]!.stringValue!), row["name"]?.stringValue ?? "")
        }
        let words = SavedPassword(name: "Wallet", password: "abandon ability",
                                  extras: RecoveryWords.marked([:]))
        XCTAssertTrue(RecoveryWords.isRecoveryWords(words))
        XCTAssertFalse(RecoveryWords.holdsPassword(words))
        XCTAssertEqual(RecoveryWords.words(words.password), ["abandon", "ability"])
    }

    private func cases(_ corpus: [String: JSONValue], _ name: String) -> [(String, Double)] {
        (corpus[name]?.arrayValue?.objects ?? []).map { ($0["password"]!.stringValue!, $0["bits"]!.doubleValue!) }
    }

    func testStrengthCorpus() throws {
        let corpus = try SharedFixtures.json("strength_corpus.json")
        XCTAssertEqual(Strength.patternWeakBits, corpus["pattern_weak_bits"]?.doubleValue)
        XCTAssertEqual(Generator.strongBits, corpus["strong_bits"]?.doubleValue)
        for (password, bits) in cases(corpus, "weak") {
            XCTAssertEqual(Strength.bits(password), bits, accuracy: 1e-9, password)
            XCTAssertTrue(Strength.isWeak(SavedPassword(name: "Entry", password: password)), password)
        }
        for (password, bits) in cases(corpus, "strong") + cases(corpus, "known_misses") {
            XCTAssertEqual(Strength.bits(password), bits, accuracy: 1e-9, password)
            XCTAssertFalse(Strength.isWeak(SavedPassword(name: "Entry", password: password)), password)
        }
    }

    func testHealthCounts() {
        let today = ISO8601DateFormatter().date(from: "2026-12-13T12:00:00Z")!
        let items = [
            SavedPassword(name: "Weak", password: "password1", modified: "2026-12-01T00:00:00Z"),
            SavedPassword(name: "A", password: "kV7#pQ2!xR9m", modified: "2026-12-01T00:00:00Z"),
            SavedPassword(name: "B", password: "kV7#pQ2!xR9m", modified: "2026-12-01T00:00:00Z"),
            SavedPassword(name: "Old", password: "u&8Lq!Z2v#Rk9P", modified: "2026-01-01T00:00:00Z"),
            SavedPassword(name: "Fine", password: "Gm4tR8wq2LzN7", modified: "2026-12-01T00:00:00Z"),
            SavedPassword(name: "Words", password: "a b", modified: "2020-01-01T00:00:00Z",
                          extras: RecoveryWords.marked([:])),
            SavedPassword(name: "Archived", password: "123", archived: true),
        ]
        let health = Health(items: items, today: today, breached: [BreachCheck.sha1Hex("Gm4tR8wq2LzN7")])
        XCTAssertEqual(health.summary, PasswordHealth(weak: 1, reused: 1, older: 1, attention: 5, breached: 1))
        XCTAssertEqual(health.reusedWith(items[1]), ["B"])
        XCTAssertFalse(health.needsAttention(items[5]))
        XCTAssertTrue(health.matches(items[3], .older))
        XCTAssertEqual(VaultActions.sorted(items, by: .attention, needsAttention: health.needsAttention).first?.name, "A")
    }

    func testBreachVectors() async throws {
        let vectors = try SharedFixtures.json("breach_vectors.json")
        for pair in vectors["sha1"]?.arrayValue ?? [] {
            let row = pair.arrayValue!.strings
            XCTAssertEqual(BreachCheck.sha1Hex(row[0]), row[1])
        }
        let range = vectors["range"]!.objectValue!
        for pair in range["matches"]?.arrayValue ?? [] {
            let row = pair.arrayValue!
            XCTAssertEqual(Int64(BreachCheck.matchRange(range["body"]!.stringValue!, suffix: row[0].stringValue!)),
                           row[1].intValue)
        }
        let bad = vectors["bad_count"]!.objectValue!
        XCTAssertEqual(Int64(BreachCheck.matchRange(bad["body"]!.stringValue!, suffix: bad["suffix"]!.stringValue!)),
                       bad["count"]?.intValue)
        let prefixes = vectors["prefixes"]!.objectValue!
        for prefix in prefixes["valid"]?.arrayValue?.strings ?? [] { XCTAssertTrue(BreachCheck.validPrefix(prefix), prefix) }
        for prefix in prefixes["invalid"]?.arrayValue?.strings ?? [] { XCTAssertFalse(BreachCheck.validPrefix(prefix), prefix) }
    }

    func testBreachCheckSendsOnlyPrefixes() async {
        let asked = Asked()
        let results = await BreachCheck.check(["password", "password", "correct horse battery staple"]) { prefix in
            await asked.add(prefix)
            if prefix == "ABF7A" { throw URLError(.notConnectedToInternet) }
            return "1E4C9B93F3F0682250B6CF8331B7EE68FD8:9545824\n"
        }
        let prefixes = await asked.prefixes
        let seen = "counts \(results.counts), failed \(results.failed), problem \(String(describing: results.problem))"
        XCTAssertEqual(prefixes.sorted(), ["5BAA6", "ABF7A"])
        XCTAssertEqual(results.counts, ["5BAA61E4C9B93F3F0682250B6CF8331B7EE68FD8": 9_545_824], seen)
        XCTAssertEqual(results.failed, 1, seen)
        XCTAssertNotNil(results.problem, seen)
    }

    func testBreachCheckOneRangeThatAnswers() async {
        let results = await BreachCheck.check(["password"]) { _ in "1E4C9B93F3F0682250B6CF8331B7EE68FD8:3\n" }
        let seen = "counts \(results.counts), failed \(results.failed), problem \(String(describing: results.problem))"
        XCTAssertEqual(results.counts, ["5BAA61E4C9B93F3F0682250B6CF8331B7EE68FD8": 3], seen)
        XCTAssertEqual(results.failed, 0, seen)
    }
}

private actor Asked {
    var prefixes: [String] = []
    func add(_ prefix: String) { prefixes.append(prefix) }
}
