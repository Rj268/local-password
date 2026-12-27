import XCTest

/// For tests that make a vault in the app's own folder and delete it afterwards. They run only in a
/// Simulator without a vault, so they can never touch a real one.
@MainActor
class VaultTestCase: XCTestCase {
    let passphrase = "quiet harbor lantern velvet"
    let recovery = "one two three four five six seven eight"
    /// Set once it is certain that there is no vault but the one a test makes.
    private(set) var mayDelete = false

    override func setUp() async throws {
        try await super.setUp()
        #if targetEnvironment(simulator)
        XCTAssertFalse(VaultFile.exists, "These tests need a simulator without a vault.")
        try XCTSkipIf(VaultFile.exists)
        mayDelete = true
        #else
        throw XCTSkip("These tests delete the vault they make, so they only run in a Simulator.")
        #endif
    }

    override func tearDown() async throws {
        if mayDelete { try VaultFile.deleteAll() }
        try await super.tearDown()
    }

    // XCTest offers a test class's methods to Objective-C, where an async one would have to keep [done].
    @nonobjc func until(_ what: String, _ done: () -> Bool) async {
        let deadline = Date().addingTimeInterval(30)
        while !done(), Date() < deadline { try? await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertTrue(done(), what)
    }
}
