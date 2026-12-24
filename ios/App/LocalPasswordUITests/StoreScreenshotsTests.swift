import XCTest

/// The App Store screenshots, taken by .github/workflows/ios-store-screenshots.yml on a
/// 6.3-inch iPhone Pro Simulator. Skipped unless that workflow names a language in STORE_LANGUAGE
/// (TEST_RUNNER_STORE_LANGUAGE for xcodebuild), so the Tests workflow does not run it.
///
/// It uses the app only as a person would, with a new vault and the same made-up logins as
/// the Google Play screenshots.
final class StoreScreenshotsTests: AppTestCase {
    private struct Login {
        let name: String
        let username: String
        let website: String
        /// Shown only on the opened login, so the others leave it out.
        var category = ""
        var favorite = false
    }

    private let samples = [
        "en": [
            Login(name: "Example Bank", username: "alex.rivera", website: "https://bank.example.com", favorite: true),
            Login(name: "Example Mail", username: "alex@example.com", website: "https://mail.example.com",
                  category: "Personal", favorite: true),
            Login(name: "Home Wi-Fi", username: "", website: ""),
            Login(name: "Team Chat", username: "alex.rivera", website: "https://chat.example.com"),
            Login(name: "Cloud Storage", username: "alex@example.com", website: "https://files.example.com"),
            Login(name: "Streaming", username: "alex@example.com", website: "https://watch.example.com"),
        ],
        "es": [
            Login(name: "Banco de ejemplo", username: "alex.rivera", website: "https://banco.example.com", favorite: true),
            Login(name: "Correo de ejemplo", username: "alex@example.com", website: "https://correo.example.com",
                  category: "Personal", favorite: true),
            Login(name: "Wi-Fi de casa", username: "", website: ""),
            Login(name: "Chat del equipo", username: "alex.rivera", website: "https://chat.example.com"),
            Login(name: "Almacenamiento en la nube", username: "alex@example.com", website: "https://archivos.example.com"),
            Login(name: "Streaming", username: "alex@example.com", website: "https://ver.example.com"),
        ],
    ]

    private var language = ""

    override func setUpWithError() throws {
        language = ProcessInfo.processInfo.environment["STORE_LANGUAGE"] ?? ""
        try XCTSkipIf(language.isEmpty, "Run by ios-store-screenshots.yml only.")
        launch()
    }

    func testTakeTheStoreScreenshots() throws {
        let logins = try XCTUnwrap(samples[language], "No made-up logins for \(language).")
        let opened = try XCTUnwrap(logins.first { !$0.category.isEmpty })
        _ = try createVault()
        for login in logins { add(login) }

        // 1. The list of logins, as it is after unlocking.
        settledShot("1")

        // 2. One login opened.
        tap("login-\(opened.name)")
        XCTAssertTrue(element("copyPassword").waitForExistence(timeout: wait))
        settledShot("2")
        app.navigationBars.buttons.element(boundBy: 0).tap()

        // 3 to 5. Create, Checkup and Settings, in the order of the tabs.
        for tab in 1...3 {
            app.tabBars.buttons.element(boundBy: tab).tap()
            settledShot("\(tab + 2)")
        }

        // 6. The locked vault.
        app.tabBars.buttons.element(boundBy: 0).tap()
        tap("lock")
        XCTAssertTrue(element("unlockSecret").waitForExistence(timeout: wait))
        settledShot("6")
    }

    private func add(_ login: Login) {
        tap("addLogin")
        type("name", login.name)
        if !login.username.isEmpty { type("username", login.username) }
        tap("generatePassword")
        tap("usePassword")
        if login.favorite {
            // Before the website, while no keyboard covers it. The switch is at the end of its
            // row; a tap in the middle of the row does nothing.
            let favorite = element("favorite")
            XCTAssertTrue(favorite.waitForExistence(timeout: wait))
            if !favorite.isHittable { app.swipeUp() }
            favorite.coordinate(withNormalizedOffset: CGVector(dx: 0.93, dy: 0.5)).tap()
            let on = XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == '1'"), object: favorite)
            XCTAssertEqual(XCTWaiter.wait(for: [on], timeout: 10), .completed, "\(login.name) is not a favorite.")
            showBelowTheHeader("website")
        }
        if !login.website.isEmpty { type("website", login.website) }
        if !login.category.isEmpty { type("category", login.category) }
        tap("save")
        XCTAssertTrue(element("login-\(login.name)").waitForExistence(timeout: wait), "\(login.name) was not saved.")
    }

    /// Scrolling to the favorite switch can leave a field under the form's title bar, where a tap
    /// does not reach it. Drags the form down, a little at a time, until the field is clear of it.
    private func showBelowTheHeader(_ id: String) {
        let field = element(id)
        let header = element("save").frame.maxY + 12
        for _ in 0..<4 where !field.exists || field.frame.minY < header {
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.3))
            start.press(forDuration: 0.1, thenDragTo: start.withOffset(CGVector(dx: 0, dy: 100)))
        }
    }

    /// Waits for animations to end first.
    private func settledShot(_ name: String) {
        Thread.sleep(forTimeInterval: 2)
        shot(name)
    }
}
