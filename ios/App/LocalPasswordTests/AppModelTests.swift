import CryptoKit
@testable import LocalPassword
import LocalPasswordKit
import XCTest

/// The app's own code, run inside the app in a Simulator: what LocalPasswordKit's tests cannot reach.
@MainActor
final class AppModelTests: VaultTestCase {
    private let changed = "copper meadow drifting anchor"
    private let other = "0123456789abcdef"
    private var models: [AppModel] = []

    override func tearDown() async throws {
        if mayDelete {
            models.forEach { $0.lock() }
            SyncFolder.reset()
        }
        try await super.tearDown()
    }

    // MARK: Helpers

    /// An unlocked model with a new vault that holds these logins.
    private func unlocked(_ names: String...) async throws -> AppModel {
        let model = AppModel()
        models.append(model)
        try await model.create(passphrase: passphrase, recoveryKey: recovery)
        for name in names { try model.add(SavedPassword(name: name, password: "secret of \(name)")) }
        return model
    }

    /// The logins in the vault file, with whichever of the secrets opens it.
    private func inTheFile(_ secrets: String...) throws -> [String] {
        let file = try VaultFile.read()
        let opened = try XCTUnwrap(secrets.lazy.compactMap { try? Vault.open(secret: $0, file: file) }.first)
        return opened.items.map(\.name).sorted()
    }

    private func names(_ model: AppModel) -> [String] { model.items.map(\.name).sorted() }

    private func files(_ folder: URL) -> [String] {
        ((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []).sorted()
    }

    /// Writes the copy of another device whose vault has this key, as a sync folder holds it.
    private func putCopy(of device: String, sealedWith opened: OpenVault, in folder: URL) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        _ = try FolderSync.sync(store: DirectorySyncStore(folder: folder), settings: SyncSettings(device: device),
                                opened: opened, local: [SavedPassword(name: "Theirs", password: "their secret")])
    }

    // MARK: Changing the passphrase

    func testAPassphraseChangeKeepsTheLogins() async throws {
        let model = try await unlocked("Bank", "Mail")
        try await model.changePassphrase(current: passphrase, passphrase: changed, recoveryKey: recovery)
        XCTAssertEqual(names(model), ["Bank", "Mail"])
        XCTAssertEqual(try inTheFile(changed), ["Bank", "Mail"])
        XCTAssertThrowsError(try Vault.open(secret: passphrase, file: try VaultFile.read()))
        // Changes after it are saved with the new key.
        try model.add(SavedPassword(name: "Shop", password: "x"))
        XCTAssertEqual(try inTheFile(changed), ["Bank", "Mail", "Shop"])
    }

    /// With "Lock after leaving the app" set to Immediately, leaving the app locks it at once, also
    /// while the slow key derivation of a passphrase change runs.
    func testLeavingTheAppDuringAPassphraseChangeKeepsTheLogins() async throws {
        let model = try await unlocked("Bank", "Mail")
        try VaultBackups.make(.beforeImport)
        let backups = VaultBackups.list().count
        let change = Task { try await model.changePassphrase(current: passphrase, passphrase: changed, recoveryKey: recovery) }
        await Task.yield() // The change has started and waits for the key derivation.
        model.lock()
        let result = await change.result
        XCTAssertThrowsError(try result.get())
        XCTAssertEqual(try inTheFile(passphrase), ["Bank", "Mail"], "a locked vault keeps its passphrase")
        XCTAssertEqual(VaultBackups.list().count, backups)
        XCTAssertEqual(model.screen, .locked)
        XCTAssertNotNil(model.notice, "the lock screen says that the passphrase did not change")
    }

    func testALoginAutoFillSavesDuringAPassphraseChangeIsKept() async throws {
        let model = try await unlocked("Bank")
        let change = Task { try await model.changePassphrase(current: passphrase, passphrase: changed, recoveryKey: recovery) }
        await Task.yield()
        // The AutoFill extension writes the vault file itself, for example with a new passkey.
        let saved = try Vault.open(secret: passphrase, file: try VaultFile.read())
        try VaultFile.write(try Vault.save(saved, items: saved.items + [SavedPassword(name: "Passkey", password: "y")]))
        try await change.value
        XCTAssertEqual(try inTheFile(changed), ["Bank", "Passkey"])
        XCTAssertEqual(names(model), ["Bank", "Passkey"])
    }

    func testAPassphraseChangeLeavesNoCopyThatTheOldOneOpens() async throws {
        let model = try await unlocked("Bank", "Mail")
        let old = try Vault.open(secret: passphrase, file: try VaultFile.read())
        try putCopy(of: other, sealedWith: old, in: SyncFolder.wifiFolder)
        model.setWifiSync(true)
        await until("the other device's login arrived") { names(model) == ["Bank", "Mail", "Theirs"] }
        await until("this iPhone's copy is there") { files(SyncFolder.wifiFolder).count == 2 }
        try model.delete(name: "Mail")

        try await model.changePassphrase(current: passphrase, passphrase: changed, recoveryKey: recovery)
        let own = FolderSync.fileName(SyncFolder.settings.device)
        XCTAssertEqual(files(SyncFolder.wifiFolder), [own])
        let blob = Array(try Data(contentsOf: SyncFolder.wifiFolder.appendingPathComponent(own)))
        XCTAssertNoThrow(try Vault.openSealed(secret: changed, blob: blob))
        XCTAssertThrowsError(try Vault.openSealed(secret: passphrase, blob: blob))
        XCTAssertEqual(SyncFolder.settings.written, SHA256.hash(data: blob).map { String(format: "%02x", $0) }.joined(),
                       "the next sync still knows what this iPhone published")
        XCTAssertTrue(VaultBackups.list().isEmpty)
        XCTAssertFalse(FileManager.default.fileExists(atPath: VaultFile.previousURL.path))
        XCTAssertEqual(names(model), ["Bank", "Theirs"])
    }

    func testCopiesAnEarlierVersionLeftBehindGoAtTheNextUnlock() async throws {
        let model = try await unlocked("Bank")
        let old = try Vault.create(passphrase: "an older passphrase", recoveryKey: recovery, items: [], n: 1 << 14).vault
        let now = try Vault.open(secret: passphrase, file: try VaultFile.read())
        try putCopy(of: other, sealedWith: old, in: SyncFolder.wifiFolder)
        try putCopy(of: "fedcba9876543210", sealedWith: now, in: SyncFolder.wifiFolder)
        model.lock()
        try await model.unlock(secret: passphrase)
        await until("only this vault's copy is left") {
            files(SyncFolder.wifiFolder) == [FolderSync.fileName("fedcba9876543210")]
        }
    }

    // MARK: Backups

    func testNothingIsImportedWithoutABackup() async throws {
        let model = try await unlocked("Bank")
        let csv = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).csv")
        try Data("name,password\nMail,two\n".utf8).write(to: csv)
        defer { try? FileManager.default.removeItem(at: csv) }
        // A file where the folder belongs, so that no copy can be made.
        try FileManager.default.removeItem(at: VaultBackups.folder)
        try Data().write(to: VaultBackups.folder)
        XCTAssertThrowsError(try model.importCsv(from: csv))
        XCTAssertEqual(names(model), ["Bank"])
        XCTAssertEqual(try inTheFile(passphrase), ["Bank"])
        try model.add(SavedPassword(name: "Shop", password: "x"))
        XCTAssertEqual(try inTheFile(passphrase), ["Bank", "Shop"], "a login is saved also without the daily copy")

        try FileManager.default.removeItem(at: VaultBackups.folder)
        _ = try model.importCsv(from: csv)
        XCTAssertEqual(names(model), ["Bank", "Mail", "Shop"])
        XCTAssertTrue(VaultBackups.list().contains { $0.tag == "before-csv-import" })
    }

    // MARK: Following a passphrase changed on another device

    func testUsingTheOtherDevicesPassphraseKeepsTheLoginsAndMakesABackup() async throws {
        let model = try await unlocked("Bank")
        let theirs = try Vault.create(passphrase: changed, recoveryKey: recovery, items: [], n: 1 << 14).vault
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        try putCopy(of: other, sealedWith: theirs, in: folder)
        model.chooseSyncFolder(folder)
        await until("the other device's file is listed") { model.syncLocked == [other] }
        XCTAssertTrue(model.syncOtherPassphrase)

        let backups = VaultBackups.list().count
        let found = await model.otherDeviceVault(secret: changed)
        try await model.useOtherDevicePassphrase(try XCTUnwrap(found))
        XCTAssertGreaterThan(VaultBackups.list().count, backups)
        await until("both devices' logins are here") { names(model) == ["Bank", "Theirs"] }
        XCTAssertEqual(try inTheFile(changed), ["Bank", "Theirs"])
        XCTAssertEqual(model.syncLocked, [])
        XCTAssertFalse(model.syncOtherPassphrase)
    }

    func testTheFileOfADeviceWithAnotherPassphraseCanBeRemoved() async throws {
        let model = try await unlocked("Bank")
        let old = try Vault.create(passphrase: "an older passphrase", recoveryKey: recovery, items: [], n: 1 << 14).vault
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        try putCopy(of: other, sealedWith: old, in: folder)
        model.chooseSyncFolder(folder)
        await until("the other device's file is listed") { model.syncLocked == [other] }
        let note = await model.removeLockedDevice(other)
        XCTAssertFalse(note.isEmpty)
        XCTAssertEqual(model.syncLocked, [])
        XCTAssertEqual(files(folder), [FolderSync.fileName(SyncFolder.settings.device)])
    }
}
