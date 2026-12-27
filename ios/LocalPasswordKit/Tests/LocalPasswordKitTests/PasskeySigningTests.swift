import CryptoKit
import LocalPasswordKit
import XCTest

/// Passkey signing against passkey_signing_vectors.json, which passkey_signing.py and
/// PasskeySigningTest.kt also read.
final class PasskeySigningTests: XCTestCase {
    private var vectors: [String: JSONValue] = [:]

    override func setUpWithError() throws {
        vectors = try SharedFixtures.json("passkey_signing_vectors.json")
    }

    private func cases(_ section: String) throws -> [[String: JSONValue]] {
        try XCTUnwrap(vectors[section]?.arrayValue).map { try XCTUnwrap($0.objectValue) }
    }

    private func object(_ section: String) throws -> [String: JSONValue] {
        try XCTUnwrap(vectors[section]?.objectValue)
    }

    private func text(_ object: [String: JSONValue], _ key: String) throws -> String {
        try XCTUnwrap(object[key]?.stringValue, key)
    }

    private func key(_ name: String) throws -> [String: JSONValue] {
        try XCTUnwrap(try cases("keys").first { $0["name"]?.stringValue == name })
    }

    private func passkey(withKey privateKey: String) throws -> [String: JSONValue] {
        var passkey = try object("passkey")
        passkey["private_key"] = .string(privateKey)
        return passkey
    }

    private func publicKeyNamed(_ name: String) throws -> P256.Signing.PublicKey {
        try PasskeySigning.privateKey(of: passkey(withKey: text(key(name), "private_key"))).publicKey
    }

    /// A CBOR value written in the vectors with its type spelled out.
    private func value(_ typed: JSONValue) throws -> CBOR {
        let object = try XCTUnwrap(typed.objectValue)
        if let number = object["int"]?.intValue { return .int(number) }
        if let bytes = object["bytes"]?.stringValue { return .bytes(SharedFixtures.hex(bytes)) }
        if let text = object["text"]?.stringValue { return .text(text) }
        if let list = object["list"]?.arrayValue { return .list(try list.map(value)) }
        let pairs = try XCTUnwrap(object["map"]?.arrayValue).map { pair -> (CBOR, CBOR) in
            let both = try XCTUnwrap(pair.arrayValue)
            return (try value(both[0]), try value(both[1]))
        }
        return .map(pairs)
    }

    func testCborMatchesTheOtherApps() throws {
        let rows = try cases("cbor")
        XCTAssertGreaterThanOrEqual(rows.count, 20)
        for row in rows {
            let note = try text(row, "note")
            let made = PasskeySigning.cbor(try value(try XCTUnwrap(row["value"])))
            XCTAssertEqual(SharedFixtures.hexString(made), try text(row, "hex"), note)
        }
        XCTAssertThrowsError(try PasskeySigning.checkedCbor(.map([(.int(1), .int(1)), (.int(1), .int(2))])))
    }

    func testAaguidIsTheSharedOne() throws {
        XCTAssertEqual(SharedFixtures.hexString(PasskeySigning.aaguid), try text(vectors, "aaguid"))
    }

    func testPublicKeysAndCoseKeys() throws {
        for row in try cases("keys") {
            let name = try text(row, "name")
            let publicKey = try publicKeyNamed(name)
            XCTAssertEqual(SharedFixtures.hexString(PasskeySigning.spki(publicKey)), try text(row, "spki"), name)
            XCTAssertEqual(SharedFixtures.hexString(PasskeySigning.coseKey(publicKey)), try text(row, "cose"), name)
        }
    }

    func testAuthenticatorData() throws {
        for row in try cases("authenticator_data") {
            let rpId = try text(row, "rp_id")
            let credential = try row["credential_id"]?.stringValue.map(PasskeySigning.fromB64url)
            let publicKey = try row["key"]?.stringValue.map { try self.publicKeyNamed($0) }
            let made = try PasskeySigning.authenticatorData(
                rpId: text(row, "rp_id"), userVerified: XCTUnwrap(row["user_verified"]?.boolValue),
                credentialId: credential, publicKey: publicKey)
            XCTAssertEqual(SharedFixtures.hexString(made), try text(row, "hex"), rpId)
        }
        let attestation = try object("attestation_object")
        let authData = SharedFixtures.hex(try text(attestation, "auth_data"))
        XCTAssertEqual(SharedFixtures.hexString(PasskeySigning.attestationObject(authData)), try text(attestation, "hex"))
    }

    func testClientData() throws {
        for row in try cases("client_data") {
            let note = try text(row, "note")
            let made = try PasskeySigning.clientDataJson(
                kind: text(row, "kind"), challenge: PasskeySigning.fromB64url(text(row, "challenge")),
                origin: text(row, "origin"))
            XCTAssertEqual(String(decoding: made, as: UTF8.self), try text(row, "json"), note)
        }
        XCTAssertThrowsError(try PasskeySigning.clientDataJson(kind: "payment.get", challenge: [1], origin: "https://a"))
        XCTAssertThrowsError(try PasskeySigning.clientDataJson(kind: PasskeySigning.get, challenge: [], origin: "https://a"))
    }

    func testSignaturesFromTheOtherAppsVerify() throws {
        let signed = try object("signed")
        let publicKey = try publicKeyNamed(text(signed, "key"))
        let other = try publicKeyNamed(text(signed, "wrong_key"))
        let authData = SharedFixtures.hex(try text(signed, "auth_data"))
        let hash = SharedFixtures.hex(try text(signed, "client_data_hash"))
        var changed = hash
        changed[0] &+= 1
        let signatures = try XCTUnwrap(signed["signatures"]?.arrayValue).map { try XCTUnwrap($0.objectValue) }
        XCTAssertEqual(Set(try signatures.map { try text($0, "made_by") }), ["python", "java"])
        for row in signatures {
            let signature = SharedFixtures.hex(try text(row, "hex"))
            let maker = try text(row, "made_by")
            XCTAssertTrue(PasskeySigning.verify(publicKey, authData: authData, clientDataHash: hash, signature: signature), maker)
            XCTAssertFalse(PasskeySigning.verify(other, authData: authData, clientDataHash: hash, signature: signature), maker)
            XCTAssertFalse(PasskeySigning.verify(publicKey, authData: authData, clientDataHash: changed, signature: signature), maker)
        }
        let privateKey = try PasskeySigning.privateKey(of: passkey(withKey: text(key(text(signed, "key")), "private_key")))
        let mine = try PasskeySigning.sign(privateKey, authData: authData, clientDataHash: hash)
        XCTAssertTrue(PasskeySigning.verify(publicKey, authData: authData, clientDataHash: hash, signature: mine))
    }

    func testRegistrationResponse() throws {
        let row = try object("registration")
        let made = try PasskeySigning.registrationResponse(
            object("passkey"), clientData: Array(text(row, "client_data").utf8),
            userVerified: XCTUnwrap(row["user_verified"]?.boolValue))
        XCTAssertEqual(JSONValue.object(made), row["response"])
    }

    func testAuthenticationResponse() throws {
        let row = try object("authentication")
        let clientData = Array(try text(row, "client_data").utf8)
        let passkey = try object("passkey")
        var made = try PasskeySigning.authenticationResponse(
            passkey, clientData: clientData, userVerified: XCTUnwrap(row["user_verified"]?.boolValue))
        var response = try XCTUnwrap(made["response"]?.objectValue)
        let signature = try PasskeySigning.fromB64url(try XCTUnwrap(response.removeValue(forKey: "signature")?.stringValue))
        made["response"] = .object(response)
        var expected = try XCTUnwrap(row["response"]?.objectValue)
        var expectedResponse = try XCTUnwrap(expected["response"]?.objectValue)
        expectedResponse.removeValue(forKey: "signature")
        expected["response"] = .object(expectedResponse)
        XCTAssertEqual(JSONValue.object(made), JSONValue.object(expected))
        let authData = try PasskeySigning.fromB64url(try XCTUnwrap(response["authenticatorData"]?.stringValue))
        let hash = Array(SHA256.hash(data: clientData))
        let publicKey = try PasskeySigning.privateKey(of: passkey).publicKey
        XCTAssertTrue(PasskeySigning.verify(publicKey, authData: authData, clientDataHash: hash, signature: signature))
    }

    func testPasskeysThatCannotSign() throws {
        let rows = try cases("cannot_sign")
        XCTAssertGreaterThanOrEqual(rows.count, 4)
        for row in rows {
            let passkey = try XCTUnwrap(row["passkey"]?.objectValue)
            let note = try text(row, "note")
            XCTAssertThrowsError(
                try PasskeySigning.assertion(passkey, clientDataHash: [UInt8](repeating: 0, count: 32), userVerified: false),
                note)
        }
        XCTAssertThrowsError(
            try PasskeySigning.assertion(object("passkey"), clientDataHash: [UInt8](repeating: 0, count: 31), userVerified: false))
    }

    func testANewPasskeySignsAndIsSaved() throws {
        let passkey = try PasskeySigning.newPasskey(
            rpId: "forum.example", rpName: "Forum\nline two", userHandle: Array("user-1".utf8),
            userName: String(repeating: "x", count: 300), userDisplayName: "Me", now: "2026-12-11T10:00:00Z")
        XCTAssertTrue(Passkeys.isValid(.object(passkey)))
        XCTAssertEqual(try PasskeySigning.fromB64url(try text(passkey, "credential_id")).count, 16)
        XCTAssertEqual(passkey["rp_name"], .string("Forum line two"))
        XCTAssertEqual(try text(passkey, "user_name").count, 200)
        let hash = (0..<32).map { UInt8($0) }
        let made = try PasskeySigning.assertion(passkey, clientDataHash: hash, userVerified: true)
        XCTAssertEqual(made.authData[32], 0x1d)
        let publicKey = try PasskeySigning.privateKey(of: passkey).publicKey
        XCTAssertTrue(PasskeySigning.verify(publicKey, authData: made.authData, clientDataHash: hash, signature: made.signature))
        let registered = try PasskeySigning.registration(passkey, userVerified: true)
        XCTAssertEqual(registered.authData[32], 0x5d)
        XCTAssertEqual(registered.credentialId, try PasskeySigning.fromB64url(try text(passkey, "credential_id")))
        let another = try PasskeySigning.newPasskey(
            rpId: "forum.example", rpName: "Forum", userHandle: [1], userName: "", userDisplayName: "",
            now: "2026-12-11T10:00:00Z")
        XCTAssertNotEqual(passkey["credential_id"], another["credential_id"])
        XCTAssertThrowsError(try PasskeySigning.newPasskey(
            rpId: "forum.example", rpName: "", userHandle: [], userName: "", userDisplayName: "", now: ""))
        XCTAssertThrowsError(try PasskeySigning.newPasskey(
            rpId: "forum.example", rpName: "", userHandle: [UInt8](repeating: 1, count: 65), userName: "",
            userDisplayName: "", now: ""))
        XCTAssertThrowsError(try PasskeySigning.newPasskey(
            rpId: "Forum.Example", rpName: "", userHandle: [1], userName: "", userDisplayName: "", now: ""))
    }

    func testStrictBase64Url() throws {
        XCTAssertEqual(try PasskeySigning.fromB64url("-_8"), [0xfb, 0xff])
        for bad in ["a", "ab=", "a+b", "a/b", "ab c", "-_9"] {
            XCTAssertThrowsError(try PasskeySigning.fromB64url(bad), bad)
        }
    }

    // MARK: Where passkeys are saved and found

    func testANewPasskeyJoinsTheLoginForTheSameSiteAndUser() throws {
        let passkey = try object("passkey")
        let forum = SavedPassword(name: "Forum", password: "secret", username: "ME@example.com ",
                                  url: "https://www.forum.example/login")
        let other = SavedPassword(name: "Other", password: "secret", username: "me@example.com", url: "https://other.example")
        let saved = try PasskeyLogins.withPasskey([other, forum], passkey, now: "2026-12-13T10:00:00Z")
        XCTAssertEqual(saved.login, "Forum")
        let changed = try XCTUnwrap(saved.items.first { $0.name == "Forum" })
        XCTAssertEqual(Passkeys.passkeys(in: changed.extras), [passkey])
        XCTAssertEqual(changed.modified, "2026-12-13T10:00:00Z")
        XCTAssertEqual(changed.password, "secret")
        XCTAssertEqual(PasskeyLogins.matches(saved.items, rpId: "forum.example").map(\.login), ["Forum"])
        XCTAssertEqual(PasskeyLogins.matches(saved.items, rpId: "forum.example", allowed: ["other"]).count, 0)
        let id = try text(passkey, "credential_id")
        XCTAssertTrue(PasskeyLogins.alreadySaved(saved.items, rpId: "forum.example", excluded: [id]))
        XCTAssertFalse(PasskeyLogins.alreadySaved(saved.items, rpId: "forum.example", excluded: []))
        // Another website that lists the same passkey learns nothing.
        XCTAssertFalse(PasskeyLogins.alreadySaved(saved.items, rpId: "other.example", excluded: [id]))
    }

    func testANewPasskeyWithNoMatchingLoginMakesAPasskeyOnlyLogin() throws {
        let passkey = try object("passkey")
        let taken = SavedPassword(name: "forum.example", password: "secret", username: "someone else",
                                  url: "https://forum.example")
        let saved = try PasskeyLogins.withPasskey([taken], passkey, now: "2026-12-13T10:00:00Z")
        XCTAssertEqual(saved.login, "forum.example 2")
        let made = try XCTUnwrap(saved.items.first { $0.name == "forum.example 2" })
        XCTAssertTrue(Passkeys.isPasskeyOnly(made))
        XCTAssertEqual(made.username, "me@example.com")
        XCTAssertEqual(made.url, "https://forum.example")
        let encoded = try Entries.encode(saved.items)
        let parsed = try Entries.parse(encoded)
        XCTAssertEqual(parsed.map(\.name), saved.items.map(\.name))
        XCTAssertTrue(Passkeys.isPasskeyOnly(try XCTUnwrap(parsed.first { $0.name == "forum.example 2" })))
    }

    func testArchivedLoginsDoNotAnswer() throws {
        let passkey = try object("passkey")
        var login = SavedPassword(name: "Forum", password: "secret", username: "me@example.com", url: "https://forum.example")
        login.extras[Passkeys.passkeysKey] = .array([.object(passkey)])
        login.archived = true
        XCTAssertTrue(PasskeyLogins.matches([login], rpId: "forum.example").isEmpty)
        XCTAssertFalse(PasskeyLogins.alreadySaved([login], rpId: "forum.example", excluded: [try text(passkey, "credential_id")]))
    }
}
