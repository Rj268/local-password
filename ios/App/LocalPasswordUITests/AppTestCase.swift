import XCTest

/// What the UI tests share: starting the app, creating a vault, and finding, typing and
/// taking screenshots.
class AppTestCase: XCTestCase {
    private(set) var app: XCUIApplication!
    let wait: TimeInterval = 90

    func launch() {
        continueAfterFailure = false
        app = XCUIApplication()
        app.launch()
    }

    /// Creates a vault with the suggested passphrase and returns that passphrase. Skips the
    /// test on a simulator that already has a vault. `shot` is called on each screen.
    func createVault(shot: (String) -> Void = { _ in }) throws -> String {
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
        XCTAssertTrue(element("addLogin").waitForExistence(timeout: wait), "The vault was not created.")
        return secret
    }

    // MARK: Helpers

    func element(_ id: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    func tap(_ id: String, file: StaticString = #filePath, line: UInt = #line) {
        let target = element(id)
        XCTAssertTrue(target.waitForExistence(timeout: wait), "Missing \(id)", file: file, line: line)
        target.tap()
    }

    func type(_ id: String, _ text: String) {
        let field = element(id)
        XCTAssertTrue(field.waitForExistence(timeout: wait), "Missing \(id)")
        field.tap()
        field.typeText(text)
    }

    func shot(_ name: String) {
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
