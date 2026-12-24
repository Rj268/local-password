import XCTest

/// Walks through the main screens on a fresh simulator and saves a screenshot of each.
///
/// Run it on a simulator with no vault (CI always starts with a new one). Screenshots are
/// attached to the test result, and also written as PNG files to the folder named by the
/// SCREENSHOT_DIR environment variable (set TEST_RUNNER_SCREENSHOT_DIR for xcodebuild).
final class WalkthroughTests: AppTestCase {
    override func setUpWithError() throws {
        launch()
    }

    func testCreateAddLockAndUnlock() throws {
        let secret = try createVault(shot: shot)

        // The empty vault.
        shot("05-empty-vault")
        tap("addLogin")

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
        leaveAndComeBack(shot: "07-app-switcher")
        tap("save")

        let login = element("login-Example")
        XCTAssertTrue(login.waitForExistence(timeout: wait), "The login was not saved.")
        shot("08-vault")
        login.tap()
        XCTAssertTrue(element("copyPassword").waitForExistence(timeout: wait))
        shot("09-login-details")
        let unused = element("notUsedYet")
        XCTAssertTrue(unused.waitForExistence(timeout: wait))
        tap("copyPassword")
        let used = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: unused)
        XCTAssertEqual(XCTWaiter.wait(for: [used], timeout: wait), .completed, "Copying did not mark the login as used.")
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
        element("login-Example").tap()
        XCTAssertTrue(element("copyPassword").waitForExistence(timeout: wait))
        XCTAssertFalse(element("notUsedYet").exists, "The last use was not saved.")
        app.navigationBars.buttons.element(boundBy: 0).tap()

        // Danger zone, at the bottom of Settings: only the typed word deletes the vault.
        app.tabBars.buttons.element(boundBy: 3).tap()
        let appearance = app.segmentedControls["appearance"]
        XCTAssertTrue(appearance.waitForExistence(timeout: wait))
        appearance.buttons.element(boundBy: 1).tap()
        shot("12-dark-settings")
        appearance.buttons.element(boundBy: 2).tap()
        let danger = element("openDeleteVault")
        for _ in 0..<15 where !(danger.exists && danger.isHittable) { app.swipeUp() }
        XCTAssertTrue(danger.isHittable, "Delete vault is not at the bottom of Settings.")
        shot("13-danger-zone")
        danger.tap()
        let word = element("deleteWord")
        XCTAssertTrue(word.waitForExistence(timeout: wait))
        let confirm = element("confirmDeleteVault")
        XCTAssertFalse(confirm.isEnabled, "Delete is offered before the word is typed.")
        word.tap()
        word.typeText(try XCTUnwrap(word.placeholderValue))
        shot("14-delete-vault")
        XCTAssertTrue(confirm.isEnabled)
        confirm.tap()
        XCTAssertTrue(app.buttons["createVault"].waitForExistence(timeout: wait), "The vault was not deleted.")
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["createVault"].waitForExistence(timeout: wait), "The vault came back.")
    }

    /// Opens the app switcher, for a screenshot that must show the cover and not the open sheet,
    /// then leaves the app and comes back. The next tap fails if the cover stays.
    private func leaveAndComeBack(shot name: String) {
        let home = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let bottom = home.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.999))
        let middle = home.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        bottom.press(forDuration: 0.1, thenDragTo: middle, withVelocity: .slow, thenHoldForDuration: 1)
        shot(name)
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: wait))
        XCTAssertTrue(app.images["Local Password"].waitForNonExistence(withTimeout: wait),
                      "The privacy cover stayed after coming back.")
    }
}
