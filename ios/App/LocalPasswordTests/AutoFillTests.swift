import CryptoKit
import LocalPasswordKit
import SwiftUI
import XCTest

/// The AutoFill extension's steps and screens. Only a person can start the extension itself, from the
/// keyboard in another app, so its model and views are built into these tests and run inside the app.
@MainActor
final class AutoFillTests: VaultTestCase {
    private let bank = SavedPassword(name: "Bank", password: "bank secret", username: "ada", url: "https://www.bank.example/login",
                                     notes: "a note", modified: "2026-01-01T00:00:00Z")
    private let shop = SavedPassword(name: "Shop", password: "shop secret", username: "ada", url: "https://shop.example")
    private let router = SavedPassword(name: "Router", password: "router secret")
    private let clientDataHash = Array(SHA256.hash(data: Data("client data".utf8)))

    // MARK: Helpers

    /// The vault file, as the app leaves it for the extension.
    private func makeVault(_ items: SavedPassword...) throws {
        try VaultFile.write(try Vault.create(passphrase: passphrase, recoveryKey: recovery, items: items, n: 1 << 14).file)
    }

    private func inTheFile() throws -> [SavedPassword] {
        try Vault.open(secret: passphrase, file: try VaultFile.read()).items
    }

    /// A model asked to fill on this site, before the vault is unlocked.
    private func asked(for wants: AutoFillModel.Wants = .password, on site: String = "bank.example") -> AutoFillModel {
        let model = AutoFillModel()
        model.start(sites: [site], wants: wants)
        return model
    }

    private func creating(for rpId: String, excluded: Set<String> = []) -> AutoFillModel {
        let model = AutoFillModel()
        model.startCreate(.init(rpId: rpId, userName: "ada", userHandle: [1, 2, 3], clientDataHash: clientDataHash,
                                excluded: excluded))
        return model
    }

    /// Shows the screen in a window of the app and keeps a picture of it.
    private func picture(_ name: String, of model: AutoFillModel) async throws {
        var scene: UIWindowScene? { UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first }
        await until("the app has started") { scene != nil }
        let window = UIWindow(windowScene: try XCTUnwrap(scene))
        window.rootViewController = UIHostingController(rootView: AutoFillView().environment(model))
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        try await Task.sleep(nanoseconds: 1_500_000_000)
        let png = UIGraphicsImageRenderer(bounds: window.bounds).pngData { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        let attachment = XCTAttachment(data: png, uniformTypeIdentifier: "public.png")
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
        guard let folder = ProcessInfo.processInfo.environment["SCREENSHOT_DIR"] else { return }
        let url = URL(fileURLWithPath: folder, isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        try png.write(to: url.appendingPathComponent("\(name).png"))
    }

    // MARK: Passwords

    func testLoginsOfOtherSitesComeLastWithTheirWebsite() async throws {
        try makeVault(shop, router, bank)
        let model = asked()
        try await picture("locked", of: model)
        try await model.unlock(secret: passphrase)
        XCTAssertEqual(model.forThisSite.map(\.name), ["Bank"])
        XCTAssertEqual(model.others.map(\.name), ["Shop", "Router"])
        XCTAssertEqual([bank, shop, router].map { model.website(of: $0) }, ["bank.example", "shop.example", nil])
        try await picture("choose", of: model)

        let lookalike = asked(on: "bank.example.evil.example")
        try await lookalike.unlock(secret: passphrase)
        XCTAssertEqual(lookalike.forThisSite, [])
        try await picture("no-match", of: lookalike)
    }

    func testFillingALoginSavesOnlyWhenItWasUsed() async throws {
        try makeVault(bank, shop)
        let model = asked()
        var filled: [SavedPassword] = []
        model.fillPassword = { filled.append($0) }
        try await model.unlock(secret: passphrase)
        model.choose(try XCTUnwrap(model.forThisSite.first))
        XCTAssertEqual(filled.map(\.password), ["bank secret"])
        XCTAssertFalse(model.isUnlocked, "nothing stays unlocked once it has answered")
        var saved = try inTheFile()
        XCTAssertFalse(saved[0].lastUsed.isEmpty)
        saved[0].lastUsed = ""
        XCTAssertEqual(saved, [bank, shop])
    }

    func testAWrongPassphraseOpensNothing() async throws {
        try makeVault(bank)
        let model = asked()
        do {
            try await model.unlock(secret: "not the passphrase")
            XCTFail("a wrong passphrase must not open the vault")
        } catch {}
        XCTAssertFalse(model.isUnlocked)
        XCTAssertEqual(model.forThisSite + model.others, [])
    }

    // MARK: Passkeys

    func testAPasskeyIsSavedInTheLoginOfItsSiteAndSignsIn() async throws {
        try makeVault(bank, shop)
        let create = creating(for: "bank.example")
        var registered: AutoFillModel.Registration?
        let answered = expectation(description: "the website got its passkey")
        create.finishRegistration = { registered = $0; answered.fulfill() }
        try await create.unlock(secret: passphrase)
        XCTAssertEqual(create.newPasskeyLogin, "Bank")
        try await picture("save-passkey", of: create)
        try create.saveNewPasskey()
        await fulfillment(of: [answered], timeout: 10)
        let made = try XCTUnwrap(registered)
        XCTAssertEqual(try inTheFile().map(\.name), ["Bank", "Shop"], "no new login for a site that has one")

        let model = AutoFillModel()
        model.startSignIn(sites: ["bank.example"],
                          request: .init(rpId: "bank.example", clientDataHash: clientDataHash, allowed: []))
        var signed: AutoFillModel.Assertion?
        model.fillPasskey = { signed = $0 }
        try await model.unlock(secret: passphrase)
        try await picture("passkey", of: model)
        let match = try XCTUnwrap(model.passkeys.first)
        let key = try PasskeySigning.privateKey(of: match.passkey).publicKey
        try model.choose(match)
        let answer = try XCTUnwrap(signed)
        XCTAssertEqual(answer.credentialId, made.credentialId)
        XCTAssertEqual(answer.userHandle, [1, 2, 3])
        let signature = try P256.Signing.ECDSASignature(derRepresentation: answer.signature)
        XCTAssertTrue(key.isValidSignature(signature, for: Data(answer.authData + clientDataHash)))
    }

    /// A website may ask only about its own passkeys.
    func testAWebsiteCannotLearnOfAnotherSitesPasskey() async throws {
        let passkey = try PasskeySigning.newPasskey(rpId: "bank.example", rpName: "Bank", userHandle: [1], userName: "ada",
                                                    userDisplayName: "ada", now: "2026-01-01T00:00:00Z")
        let saved = try PasskeyLogins.withPasskey([bank], passkey).items
        try makeVault(saved[0])
        let id = try XCTUnwrap(passkey["credential_id"]?.stringValue)
        for (site, tells) in [("bank.example", true), ("shop.example", false)] {
            let model = creating(for: site, excluded: [id])
            var told = false
            model.alreadyRegistered = { told = true }
            try await model.unlock(secret: passphrase)
            XCTAssertEqual(told, tells, site)
            XCTAssertEqual(model.isUnlocked, !tells, site)
        }
    }
}
