@testable import LocalPassword
import LocalPasswordKit
import XCTest

/// The app's own code, run inside the app in a Simulator: what LocalPasswordKit's tests cannot reach.
@MainActor
final class AppModelTests: XCTestCase {
    private let passphrase = "quiet harbor lantern velvet"
    private let changed = "copper meadow drifting anchor"
    private let recovery = "one two three four five six seven eight"

    override func setUp() async throws {
        try await super.setUp()
        try XCTSkipIf(VaultFile.exists, "This test needs a simulator without a vault.")
    }

    override func tearDown() async throws {
        try? VaultFile.deleteAll()
        SyncFolder.reset()
        try await super.tearDown()
    }

    /// An unlocked model with a new vault that holds these logins.
    private func unlocked(_ names: String...) async throws -> AppModel {
        let model = AppModel()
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

    func testAPassphraseChangeKeepsTheLogins() async throws {
        let model = try await unlocked("Bank", "Mail")
        try await model.changePassphrase(current: passphrase, passphrase: changed, recoveryKey: recovery)
        XCTAssertEqual(model.items.map(\.name).sorted(), ["Bank", "Mail"])
        XCTAssertEqual(try inTheFile(changed), ["Bank", "Mail"])
        XCTAssertThrowsError(try Vault.open(secret: passphrase, file: try VaultFile.read()))
    }

    /// With "Lock after leaving the app" set to Immediately, leaving the app locks it at once, also
    /// while the slow key derivation of a passphrase change runs.
    func testLeavingTheAppDuringAPassphraseChangeKeepsTheLogins() async throws {
        let model = try await unlocked("Bank", "Mail")
        let change = Task { try await model.changePassphrase(current: passphrase, passphrase: changed, recoveryKey: recovery) }
        await Task.yield() // The change has started and waits for the key derivation.
        model.lock()
        _ = await change.result
        XCTAssertEqual(try inTheFile(passphrase, changed), ["Bank", "Mail"])
    }
}
