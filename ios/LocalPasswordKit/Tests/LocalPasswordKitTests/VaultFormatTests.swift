import Foundation
import LocalPasswordKit
import XCTest

/// format_vectors.json and the vault files the other apps wrote (docs/VAULT_FORMAT.md),
/// the same cases as tests/test_vault_format.py and VaultFormatTest.kt.
final class VaultFormatTests: XCTestCase {
    let passphrase = "vector café passphrase"
    let recovery = "alpha bravo charlie delta echo foxtrot golf hotel"
    var vectors: [String: JSONValue] = [:]
    var vaults: [String: [String: JSONValue]] = [:]

    override func setUpWithError() throws {
        vectors = try SharedFixtures.json("format_vectors.json")
        for vault in (vectors["vaults"]?.arrayValue ?? []).objects {
            vaults[vault["name"]!.stringValue!] = vault
        }
        XCTAssertEqual(Set(vaults.keys), ["lpv2", "lpv1", "lpv2-versioned", "lpv2-next"])
    }

    func file(_ name: String) -> [UInt8] {
        SharedFixtures.hex(vaults[name]!["file"]!.stringValue!)
    }

    func cases(_ key: String) -> [[String: JSONValue]] {
        (vectors[key]?.arrayValue ?? []).objects
    }

    func outcome(_ secret: String, _ file: [UInt8]) -> String {
        do {
            _ = try Vault.open(secret: secret, file: file)
            return "opens"
        } catch VaultError.wrongSecret, VaultError.wrongPassphrase {
            return "wrong_secret"
        } catch VaultError.damaged {
            return "damaged"
        } catch {
            return "unexpected \(error)"
        }
    }

    func entryJSON(_ item: SavedPassword) -> JSONValue {
        .object([
            "name": .string(item.name), "password": .string(item.password), "username": .string(item.username),
            "url": .string(item.url), "notes": .string(item.notes), "category": .string(item.category),
            "favorite": .bool(item.favorite), "archived": .bool(item.archived), "created": .string(item.created),
            "modified": .string(item.modified), "last_used": .string(item.lastUsed),
            "history": .array(item.history.map {
                .object(["password": .string($0.password), "replaced_at": .string($0.replacedAt)])
            }),
            "extras": .object(item.extras),
        ])
    }

    func testReadsTheEntriesAndTheDataKey() throws {
        for (name, vault) in vaults {
            let opened = try Vault.open(secret: passphrase, file: file(name))
            XCTAssertEqual(opened.items.map(entryJSON), vault["entries"]!.arrayValue!, name)
            XCTAssertEqual(SharedFixtures.hexString(opened.dataKey), vault["data_key"]!.stringValue!, name)
            let header = vault["header"]!.objectValue!
            XCTAssertEqual([opened.n, opened.r, opened.p].map { JSONValue.int(Int64($0)) },
                           [header["n"]!, header["r"]!, header["p"]!], name)
        }
    }

    func testUnlockOutcomes() {
        for item in cases("unlock") {
            XCTAssertEqual(outcome(item["secret"]!.stringValue!, file(item["vault"]!.stringValue!)),
                           item["outcome"]!.stringValue!, item["why"]!.stringValue!)
        }
        XCTAssertFalse(cases("unlock").isEmpty)
    }

    func testDamagedFiles() {
        for item in cases("damaged") {
            var blob = file(item["vault"]!.stringValue!)
            if case .int(let index) = item["flip_byte"] { blob[Int(index)] ^= 1 }
            if case .int(let length) = item["truncate"] { blob = Array(blob.prefix(Int(length))) }
            if case .int(let n) = item["set_n"] {
                for index in 0..<4 { blob[4 + index] = UInt8(truncatingIfNeeded: n >> (24 - 8 * index)) }
            }
            XCTAssertEqual(outcome(item["secret"]!.stringValue!, blob), item["outcome"]!.stringValue!,
                           item["why"]!.stringValue!)
        }
        XCTAssertFalse(cases("damaged").isEmpty)
    }

    func testPlaintextLayouts() {
        for item in cases("plaintext") {
            let why = item["why"]!.stringValue!
            let got: String
            do {
                let items = try Entries.parse(item["plaintext"]!.stringValue!)
                XCTAssertEqual(items.map(\.name), item["names"]!.arrayValue!.strings, why)
                got = "opens"
            } catch VaultError.newerVault {
                got = "newer"
            } catch {
                got = "damaged"
            }
            XCTAssertEqual(got, item["outcome"]!.stringValue!, why)
        }
    }

    func testNewKeysUseN217AndSavesWriteTheVersionedWrapper() throws {
        XCTAssertEqual(Vault.scryptN, 1 << 17)
        XCTAssertEqual(Vault.maxReadScryptN, 1 << 18)
        let (blob, opened) = try Vault.create(passphrase: passphrase, recoveryKey: recovery,
                                              items: [SavedPassword(name: "A", password: "b")])
        XCTAssertEqual(Array(blob[4..<8]), [0, 2, 0, 0])
        XCTAssertEqual(opened.n, 1 << 17)
        let (_, plaintext) = try Vault.openRaw(secret: passphrase, file: blob)
        let written = try JSONValue.parse(Data(plaintext)).objectValue!
        XCTAssertEqual(Set(written.keys), ["version", "entries", "meta"])
        XCTAssertEqual(written["version"], .int(2))
        XCTAssertEqual(written["meta"], .object([:]))
        XCTAssertEqual(written["entries"]!.arrayValue!.objects.first?["name"], .string("A"))
        for secret in [passphrase, recovery.uppercased()] {
            XCTAssertEqual(try Vault.open(secret: secret, file: blob).items.map(\.name), ["A"])
        }
    }

    func testAnExistingVaultKeepsItsKeysAndNWhenSaved() throws {
        let opened = try Vault.open(secret: passphrase, file: file("lpv2"))
        let saved = try Vault.save(opened, items: opened.items + [SavedPassword(name: "New", password: "pw")])
        XCTAssertEqual(Array(saved.prefix(168)), Array(file("lpv2").prefix(168)))
        let reopened = try Vault.open(secret: recovery, file: saved)
        XCTAssertEqual(reopened.n, 1 << 14)
        XCTAssertEqual(reopened.items.map(\.name), opened.items.map(\.name) + ["New"])
    }

    func testLpv1OpensReadOnly() throws {
        let opened = try Vault.open(secret: passphrase, file: file("lpv1"))
        XCTAssertTrue(opened.isReadOnly)
        XCTAssertThrowsError(try Vault.save(opened, items: opened.items)) { error in
            XCTAssertEqual(error as? VaultError, .readOnly)
        }
    }

    func testAPasskeyOnlyLoginIsWrittenAsVersion3() throws {
        let passkey: JSONValue = .object([
            "credential_id": .string("Y3JlZC0x"), "rp_id": .string("forum.example"),
            "algorithm": .int(-7), "private_key": .string("c3ludGhldGljLWtleQ"),
        ])
        let items = [SavedPassword(name: "Forum", password: "", extras: ["passkeys": .array([passkey])])]
        let written = try JSONValue.parse(Entries.encode(items)).objectValue!
        XCTAssertEqual(written["version"], .int(3))
        XCTAssertEqual(try Entries.parse(Entries.encode(items)), items)
        let withPassword = [SavedPassword(name: "Forum", password: "pw", extras: ["passkeys": .array([passkey])])]
        XCTAssertEqual(try JSONValue.parse(Entries.encode(withPassword)).objectValue!["version"], .int(2))
    }

    // MARK: Files the other apps wrote

    func testOpensAVaultWrittenByTheComputerApp() throws {
        let blob = try SharedFixtures.bytes("computer.vault")
        let opened = try Vault.open(secret: "correct horse", file: blob)
        XCTAssertEqual(opened.items[0].name, "Email")
        XCTAssertEqual(opened.items[0].password, "a\"b\\c")
        XCTAssertEqual(opened.items[1].name, "Router")
        let byRecovery = try Vault.open(secret: "ONE   two three four five six seven EIGHT", file: blob)
        XCTAssertEqual(byRecovery.items, opened.items)
    }

    func testOpensAVaultWrittenByTheAndroidApp() throws {
        let blob = try SharedFixtures.bytes("android.vault")
        let byPassphrase = try Vault.open(secret: passphrase, file: blob)
        XCTAssertFalse(byPassphrase.items.isEmpty)
        XCTAssertEqual(try Vault.open(secret: recovery, file: blob).items, byPassphrase.items)
    }

    func testOpensAVaultSealedFromADecomposedPassphrase() throws {
        let blob = try SharedFixtures.bytes("decomposed-passphrase.vault")
        let composed = "contraseña-café".precomposedStringWithCanonicalMapping
        for typed in [composed, composed.decomposedStringWithCanonicalMapping] {
            XCTAssertEqual(try Vault.open(secret: typed, file: blob).items.map(\.name), ["Café"])
        }
    }

    func testComposedAndDecomposedPassphrasesOpenTheSameVault() throws {
        let composed = "contraseña-café".precomposedStringWithCanonicalMapping
        let decomposed = composed.decomposedStringWithCanonicalMapping
        XCTAssertFalse(composed.unicodeScalars.elementsEqual(decomposed.unicodeScalars))
        for typedAtCreation in [composed, decomposed] {
            let (blob, _) = try Vault.create(passphrase: typedAtCreation, recoveryKey: recovery,
                                             items: [SavedPassword(name: "Bank", password: "secret")], n: 1 << 14)
            for typedAtUnlock in [composed, decomposed] {
                XCTAssertEqual(try Vault.open(secret: typedAtUnlock, file: blob).items.map(\.name), ["Bank"])
            }
        }
    }

    func testRejectsShortPassphrasesAndIncompleteRecoveryKeys() {
        XCTAssertThrowsError(try Vault.create(passphrase: "short", recoveryKey: recovery, items: [])) {
            XCTAssertEqual($0 as? VaultError, .passphraseTooShort)
        }
        XCTAssertThrowsError(try Vault.create(passphrase: passphrase, recoveryKey: "alpha bravo", items: [])) {
            XCTAssertEqual($0 as? VaultError, .recoveryKeyIncomplete)
        }
    }
}
