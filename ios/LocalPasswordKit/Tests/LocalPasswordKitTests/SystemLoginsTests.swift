import LocalPasswordKit
import XCTest

/// The same cases as tests/test_system_logins.py for the Mac app.
final class SystemLoginsTests: XCTestCase {
    private func passkey(_ rpId: String = "example.com", credential: [UInt8] = [1, 2, 3],
                         handle: [UInt8] = Array("user-1".utf8), userName: String = "ana") -> JSONValue {
        .object([
            "credential_id": .string(PasskeySigning.b64url(credential)),
            "private_key": .string(PasskeySigning.b64url(Array("secret key bytes".utf8))),
            "rp_id": .string(rpId),
            "algorithm": .int(-7),
            "user_handle": .string(PasskeySigning.b64url(handle)),
            "user_name": .string(userName),
        ])
    }

    func testLoginsAndPasskeysBecomeSitesNamesAndIdsOnly() {
        let items = [
            SavedPassword(name: "Example", password: "pw-1", username: "ana", url: "https://www.example.com/login"),
            SavedPassword(name: "Shop", password: "pw-2", username: "bo", url: "shop.example.org",
                          extras: ["passkeys": .array([passkey("shop.example.org", credential: [9], handle: [104],
                                                              userName: "bo@shop")])]),
        ]
        let found = SystemLogins.list(items)
        XCTAssertEqual(found.passwords, [
            SystemLogins.Password(host: "example.com", user: "ana"),
            SystemLogins.Password(host: "shop.example.org", user: "bo"),
        ])
        XCTAssertEqual(found.passkeys, [
            SystemLogins.Passkey(rpId: "shop.example.org", userName: "bo@shop", credentialId: [9], userHandle: [104]),
        ])
        let listed = String(describing: found)
        XCTAssertFalse(listed.contains("pw-1"))
        XCTAssertFalse(listed.contains("secret"))
    }

    func testArchivedAndUnlistedSitesAreLeftOut() {
        let items = [
            SavedPassword(name: "Old", password: "pw", username: "a", url: "https://old.example.com", archived: true,
                          extras: ["passkeys": .array([passkey("old.example.com")])]),
            SavedPassword(name: "No site", password: "pw", username: "a"),
            SavedPassword(name: "Router", password: "pw", username: "admin", url: "http://192.168.1.1"),
            SavedPassword(name: "Port", password: "pw", username: "a", url: "https://example.com:8443"),
            SavedPassword(name: "IPv6", password: "pw", username: "a", url: "https://[::1]/"),
            SavedPassword(name: "Local", password: "pw", username: "a", url: "http://localhost"),
        ]
        let found = SystemLogins.list(items)
        XCTAssertEqual(found.passwords, [])
        XCTAssertEqual(found.passkeys, [])
    }

    func testAPasskeyOnlyLoginListsItsPasskeyButNoPassword() {
        let item = SavedPassword(name: "Passkey only", password: "", url: "https://example.com",
                                 extras: ["passkeys": .array([passkey(userName: "")])])
        let found = SystemLogins.list([item])
        XCTAssertEqual(found.passwords, [])
        // No account name in the passkey or the login: the site stands in, as iOS needs a name.
        XCTAssertEqual(found.passkeys.first?.userName, "example.com")
    }

    func testANewPasswordChangesNothingListed() {
        let one = SystemLogins.list([SavedPassword(name: "A", password: "pw", username: "a", url: "a.example.com")])
        let same = SystemLogins.list([SavedPassword(name: "A", password: "new", username: "a", url: "a.example.com")])
        let other = SystemLogins.list([SavedPassword(name: "A", password: "pw", username: "b", url: "a.example.com")])
        XCTAssertEqual(one, same)
        XCTAssertNotEqual(one, other)
    }
}
