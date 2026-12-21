import XCTest

/// Walks through the main screens on a fresh simulator and saves a screenshot of each.
///
/// Run it on a simulator with no vault (CI always starts with a new one). Screenshots are
/// attached to the test result, and also written as PNG files to the folder named by the
/// SCREENSHOT_DIR environment variable (set TEST_RUNNER_SCREENSHOT_DIR for xcodebuild).
final class WalkthroughTests: XCTestCase {
    private var app: XCUIApplication!
    private let wait: TimeInterval = 90

    override func setUpWithError() throws {
        continueAfterFailure = false
        XCUIDevice.shared.appearance = .light
        app = XCUIApplication()
        app.launch()
    }

    func testCreateAddLockAndUnlock() throws {
        let create = app.buttons["createVault"]
        guard create.waitForExistence(timeout: wait) else {
            throw XCTSkip("This test needs a simulator without a vault.")
        }
        shot("01-welcome")
        create.tap()

        // Passphrase: take the suggestion, which also fills the second field.
        tap("suggestPassphrase")
        let passphrase = element("passphrase")
        XCTAssertTrue(passphrase.waitForExistence(timeout: wait))
        let secret = try XCTUnwrap(passphrase.value as? String)
        XCTAssertFalse(secret.isEmpty)
        shot("02-passphrase")
        tap("continue")

        // Recovery key: read the eight words.
        let first = element("recoveryWord-0")
        XCTAssertTrue(first.waitForExistence(timeout: wait))
        var words: [String] = []
        for index in 0..<8 {
            let word = try XCTUnwrap(element("recoveryWord-\(index)").value as? String)
            XCTAssertFalse(word.isEmpty)
            words.append(word)
        }
        shot("03-recovery-key")
        tap("wroteItDown")

        // Check: type back the two words asked for.
        let prompt = element("checkPrompt")
        XCTAssertTrue(prompt.waitForExistence(timeout: wait))
        let positions = try XCTUnwrap(prompt.value as? String)
            .split(separator: " ").compactMap { Int($0) }
        XCTAssertEqual(positions.count, 2)
        for (index, position) in positions.enumerated() {
            let field = element("answer-\(index)")
            field.tap()
            field.typeText(words[position - 1])
        }
        shot("04-recovery-check")
        tap("createVaultButton")

        // The empty vault.
        let add = app.buttons["addLogin"]
        XCTAssertTrue(add.waitForExistence(timeout: wait), "The vault was not created.")
        shot("05-empty-vault")
        add.tap()

        // Add a login with a generated password.
        type("name", "Example")
        type("username", "sam@example.com")
        tap("generatePassword")
        let generated = element("generatedValue")
        XCTAssertTrue(generated.waitForExistence(timeout: wait))
        shot("06-generator")
        tap("usePassword")
        type("website", "https://example.com")
        shot("07-add-login")
        tap("save")

        let login = element("login-Example")
        XCTAssertTrue(login.waitForExistence(timeout: wait), "The login was not saved.")
        shot("08-vault")
        login.tap()
        XCTAssertTrue(element("copyPassword").waitForExistence(timeout: wait))
        shot("09-login-details")
        app.navigationBars.buttons.element(boundBy: 0).tap()

        // Lock, then unlock with the passphrase.
        tap("lock")
        let unlockField = element("unlockSecret")
        XCTAssertTrue(unlockField.waitForExistence(timeout: wait))
        shot("10-locked")
        unlockField.tap()
        unlockField.typeText(secret)
        tap("unlock")
        XCTAssertTrue(element("login-Example").waitForExistence(timeout: wait), "The vault did not unlock.")
        shot("11-unlocked")

        // The Vault and a login again in dark mode.
        XCUIDevice.shared.appearance = .dark
        Thread.sleep(forTimeInterval: 2)
        shot("12-vault-dark")
        tap("login-Example")
        XCTAssertTrue(element("copyPassword").waitForExistence(timeout: wait))
        shot("13-login-details-dark")
        XCUIDevice.shared.appearance = .light
    }

    // MARK: Helpers

    private func element(_ id: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    private func tap(_ id: String, file: StaticString = #filePath, line: UInt = #line) {
        let target = element(id)
        XCTAssertTrue(target.waitForExistence(timeout: wait), "Missing \(id)", file: file, line: line)
        target.tap()
    }

    private func type(_ id: String, _ text: String) {
        let field = element(id)
        XCTAssertTrue(field.waitForExistence(timeout: wait), "Missing \(id)")
        field.tap()
        field.typeText(text)
    }

    private func shot(_ name: String) {
        let screenshot = XCUIScreen.main.screenshot()
        let attachment = XCTAttachment(screenshot: screenshot)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
        if let folder = ProcessInfo.processInfo.environment["SCREENSHOT_DIR"], !folder.isEmpty {
            let url = URL(fileURLWithPath: folder).appendingPathComponent("\(name).png")
            try? FileManager.default.createDirectory(
                at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try? screenshot.pngRepresentation.write(to: url)
        }
    }
}
