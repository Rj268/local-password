import CryptoKit
import Foundation

/// The request or the stored passkey can't be used; nothing was signed.
public struct PasskeyError: Error, Equatable {
    public let reason: String
    public init(_ reason: String) { self.reason = reason }
}

/// A CBOR value: the few types WebAuthn needs.
public indirect enum CBOR: Equatable {
    case int(Int64)
    case bytes([UInt8])
    case text(String)
    case list([CBOR])
    case map([(CBOR, CBOR)])

    public static func == (left: CBOR, right: CBOR) -> Bool {
        PasskeySigning.cbor(left) == PasskeySigning.cbor(right)
    }
}

/// Passkey signing: create a passkey and sign in with it, the WebAuthn way. The same rules
/// and bytes as passkey_signing.py on the computer and PasskeySigning.kt on Android, checked
/// against the same cases in passkey_signing_vectors.json (see docs/PASSKEYS.md).
///
/// Everything happens on this device: the private key stays in the vault and nothing is sent
/// anywhere. The key is ES256 (P-256 with SHA-256); attestation is "none"; the signature
/// counter is always 0; user present is always set, user verified only when the person
/// unlocked for this request, and backup eligible and backed up are set because the vault is
/// copied between devices. On iPhone, iOS has already checked that the website may use the
/// passkey's rp_id before the AutoFill extension is asked.
public enum PasskeySigning {
    /// Local Password's AAGUID: one fixed random value on every device. It is not secret.
    public static let aaguid: [UInt8] = hex("b2dda68e9b5147769a7431a91301b716")
    public static let flagUserPresent: UInt8 = 0x01
    public static let flagUserVerified: UInt8 = 0x04
    public static let flagBackupEligible: UInt8 = 0x08
    public static let flagBackedUp: UInt8 = 0x10
    public static let flagAttested: UInt8 = 0x40
    public static let credentialIdBytes = 16
    public static let maxUserHandleBytes = 64
    public static let create = "webauthn.create"
    public static let get = "webauthn.get"
    static let maxTextLength = 200

    static func hex(_ text: String) -> [UInt8] {
        var bytes: [UInt8] = []
        var index = text.startIndex
        while index < text.endIndex {
            let next = text.index(index, offsetBy: 2)
            bytes.append(UInt8(text[index..<next], radix: 16)!)
            index = next
        }
        return bytes
    }

    // MARK: base64url

    public static func b64url(_ data: [UInt8]) -> String {
        Data(data).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// Strict base64url without padding; anything else is a PasskeyError.
    public static func fromB64url(_ text: String) throws -> [UInt8] {
        let allowed = text.unicodeScalars.allSatisfy { scalar in
            switch scalar {
            case "A"..."Z", "a"..."z", "0"..."9", "-", "_": return true
            default: return false
            }
        }
        guard allowed, text.utf8.count % 4 != 1 else { throw PasskeyError("not base64url") }
        var standard = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        standard += String(repeating: "=", count: (4 - standard.utf8.count % 4) % 4)
        guard let data = Data(base64Encoded: standard) else { throw PasskeyError("not base64url") }
        let bytes = Array(data)
        guard b64url(bytes) == text else { throw PasskeyError("not base64url") }
        return bytes
    }

    // MARK: CBOR

    private static func head(_ major: UInt8, _ value: UInt64, _ out: inout [UInt8]) {
        let type = major << 5
        switch value {
        case ..<24:
            out.append(type | UInt8(value))
        case ..<0x100:
            out += [type | 24, UInt8(value)]
        case ..<0x10000:
            out.append(type | 25)
            out += (0..<2).reversed().map { UInt8(truncatingIfNeeded: value >> (8 * UInt64($0))) }
        case ..<0x1_0000_0000:
            out.append(type | 26)
            out += (0..<4).reversed().map { UInt8(truncatingIfNeeded: value >> (8 * UInt64($0))) }
        default:
            out.append(type | 27)
            out += (0..<8).reversed().map { UInt8(truncatingIfNeeded: value >> (8 * UInt64($0))) }
        }
    }

    private static func encodedBefore(_ left: [UInt8], _ right: [UInt8]) -> Bool {
        if left.count != right.count { return left.count < right.count }
        return left.lexicographicallyPrecedes(right)
    }

    /// CTAP2 canonical CBOR: map keys are ordered by their encoded bytes, shorter first.
    public static func cbor(_ value: CBOR) -> [UInt8] {
        var out: [UInt8] = []
        switch value {
        case .int(let number):
            if number >= 0 {
                head(0, UInt64(number), &out)
            } else {
                head(1, UInt64(-1 - number), &out)
            }
        case .bytes(let bytes):
            head(2, UInt64(bytes.count), &out)
            out += bytes
        case .text(let text):
            let bytes = Array(text.utf8)
            head(3, UInt64(bytes.count), &out)
            out += bytes
        case .list(let items):
            head(4, UInt64(items.count), &out)
            for item in items { out += cbor(item) }
        case .map(let pairs):
            let encoded = pairs.map { (cbor($0.0), cbor($0.1)) }.sorted { encodedBefore($0.0, $1.0) }
            head(5, UInt64(encoded.count), &out)
            for (key, item) in encoded {
                out += key
                out += item
            }
        }
        return out
    }

    /// cbor(value), refusing a map with the same key twice.
    public static func checkedCbor(_ value: CBOR) throws -> [UInt8] {
        func check(_ value: CBOR) throws {
            switch value {
            case .list(let items):
                for item in items { try check(item) }
            case .map(let pairs):
                let keys = pairs.map { cbor($0.0) }
                if Set(keys.map { b64url($0) }).count != keys.count { throw PasskeyError("duplicate CBOR map key") }
                for pair in pairs { try check(pair.1) }
            default:
                break
            }
        }
        try check(value)
        return cbor(value)
    }

    // MARK: Keys

    /// The passkey's P-256 key; a PasskeyError for any other kind of key.
    public static func privateKey(of passkey: [String: JSONValue]) throws -> P256.Signing.PrivateKey {
        guard Passkeys.isValid(.object(passkey)), passkey["algorithm"] == .int(Int64(Passkeys.es256)),
              let text = passkey["private_key"]?.stringValue else {
            throw PasskeyError("unsupported passkey")
        }
        let der = try fromB64url(text)
        do {
            return try P256.Signing.PrivateKey(derRepresentation: der)
        } catch {
            throw PasskeyError("unreadable passkey key")
        }
    }

    /// The public key as a COSE EC2 key: kty 2, alg -7, crv 1 (P-256), x, y.
    public static func coseKey(_ publicKey: P256.Signing.PublicKey) -> [UInt8] {
        let point = Array(publicKey.x963Representation)  // 04 || x || y
        return cbor(.map([
            (.int(1), .int(2)),
            (.int(3), .int(Int64(Passkeys.es256))),
            (.int(-1), .int(1)),
            (.int(-2), .bytes(Array(point[1...32]))),
            (.int(-3), .bytes(Array(point[33...64]))),
        ]))
    }

    /// The public key as DER SubjectPublicKeyInfo, as getPublicKey() returns it.
    public static func spki(_ publicKey: P256.Signing.PublicKey) -> [UInt8] {
        Array(publicKey.derRepresentation)
    }

    static func sha256(_ data: [UInt8]) -> [UInt8] {
        Array(SHA256.hash(data: data))
    }

    // MARK: Authenticator data

    /// rpIdHash, flags, a zero counter and, when creating, the new credential.
    public static func authenticatorData(rpId: String, userVerified: Bool, credentialId: [UInt8]? = nil,
                                         publicKey: P256.Signing.PublicKey? = nil) throws -> [UInt8] {
        var flags = flagUserPresent | flagBackupEligible | flagBackedUp
        if userVerified { flags |= flagUserVerified }
        var out = sha256(Array(rpId.utf8))
        guard let credentialId else {
            out.append(flags)
            out += [0, 0, 0, 0]
            return out
        }
        guard let publicKey else { throw PasskeyError("a new credential needs its public key") }
        out.append(flags | flagAttested)
        out += [0, 0, 0, 0]
        out += aaguid
        out += [UInt8(truncatingIfNeeded: credentialId.count >> 8), UInt8(truncatingIfNeeded: credentialId.count)]
        out += credentialId
        out += coseKey(publicKey)
        return out
    }

    /// Attestation format "none": no statement, only the authenticator data.
    public static func attestationObject(_ authData: [UInt8]) -> [UInt8] {
        cbor(.map([(.text("fmt"), .text("none")), (.text("attStmt"), .map([])), (.text("authData"), .bytes(authData))]))
    }

    // MARK: Client data

    /// A JSON string as WebAuthn's CCDToString writes it.
    static func jsonString(_ text: String) -> String {
        var out = "\""
        for scalar in text.unicodeScalars {
            switch scalar {
            case "\"", "\\": out += "\\" + String(scalar)
            case "\u{08}": out += "\\b"
            case "\u{0C}": out += "\\f"
            case "\n": out += "\\n"
            case "\r": out += "\\r"
            case "\t": out += "\\t"
            default:
                if scalar.value < 0x20 {
                    out += String(format: "\\u%04x", scalar.value)
                } else {
                    out.unicodeScalars.append(scalar)
                }
            }
        }
        return out + "\""
    }

    /// The client data a browser would make, in WebAuthn's fixed field order.
    public static func clientDataJson(kind: String, challenge: [UInt8], origin: String) throws -> [UInt8] {
        guard kind == create || kind == get else { throw PasskeyError("unknown request type") }
        guard !challenge.isEmpty else { throw PasskeyError("empty challenge") }
        let text = "{\"type\":" + jsonString(kind) + ",\"challenge\":" + jsonString(b64url(challenge))
            + ",\"origin\":" + jsonString(origin) + ",\"crossOrigin\":false}"
        return Array(text.utf8)
    }

    // MARK: Signatures

    /// ECDSA P-256 SHA-256 over authenticator data and the client data hash, DER encoded.
    public static func sign(_ privateKey: P256.Signing.PrivateKey, authData: [UInt8], clientDataHash: [UInt8]) throws -> [UInt8] {
        Array(try privateKey.signature(for: Data(authData + clientDataHash)).derRepresentation)
    }

    public static func verify(_ publicKey: P256.Signing.PublicKey, authData: [UInt8], clientDataHash: [UInt8],
                              signature: [UInt8]) -> Bool {
        guard let parsed = try? P256.Signing.ECDSASignature(derRepresentation: signature) else { return false }
        return publicKey.isValidSignature(parsed, for: Data(authData + clientDataHash))
    }

    // MARK: Passkeys

    static func oneLine(_ text: String) -> String {
        let line = text.replacingOccurrences(of: "\r", with: " ").replacingOccurrences(of: "\n", with: " ")
        var scalars = Array(line.unicodeScalars)
        while scalars.first == " " { scalars.removeFirst() }
        while scalars.last == " " { scalars.removeLast() }
        var out = String.UnicodeScalarView()
        out.append(contentsOf: scalars.prefix(maxTextLength))
        return String(out)
    }

    static func randomCredentialId() -> [UInt8] {
        var generator = SystemRandomNumberGenerator()
        return (0..<credentialIdBytes).map { _ in UInt8.random(in: 0...255, using: &generator) }
    }

    /// A new passkey to save with a login: a fresh P-256 key and credential ID.
    public static func newPasskey(rpId: String, rpName: String, userHandle: [UInt8], userName: String,
                                  userDisplayName: String, now: String) throws -> [String: JSONValue] {
        guard !userHandle.isEmpty, userHandle.count <= maxUserHandleBytes else {
            throw PasskeyError("the user handle must be 1 to 64 bytes")
        }
        let key = P256.Signing.PrivateKey()
        let passkey: [String: JSONValue] = [
            "credential_id": .string(b64url(randomCredentialId())),
            "rp_id": .string(rpId),
            "rp_name": .string(oneLine(rpName)),
            "user_handle": .string(b64url(userHandle)),
            "user_name": .string(oneLine(userName)),
            "user_display_name": .string(oneLine(userDisplayName)),
            "algorithm": .int(Int64(Passkeys.es256)),
            "private_key": .string(b64url(Array(key.derRepresentation))),
            "created": .string(now),
            "last_used": .string(""),
        ]
        guard Passkeys.isValid(.object(passkey)) else { throw PasskeyError("this website's passkey details can't be saved") }
        return passkey
    }

    /// What answers a create request: the authenticator data with the new credential, and the
    /// attestation object around it.
    public static func registration(_ passkey: [String: JSONValue], userVerified: Bool) throws
        -> (credentialId: [UInt8], authData: [UInt8], attestationObject: [UInt8]) {
        let key = try privateKey(of: passkey)
        let credential = try fromB64url(passkey["credential_id"]?.stringValue ?? "")
        let authData = try authenticatorData(rpId: passkey["rp_id"]?.stringValue ?? "", userVerified: userVerified,
                                             credentialId: credential, publicKey: key.publicKey)
        return (credential, authData, attestationObject(authData))
    }

    /// The PublicKeyCredential (as JSON) that answers a create request.
    public static func registrationResponse(_ passkey: [String: JSONValue], clientData: [UInt8],
                                            userVerified: Bool) throws -> [String: JSONValue] {
        let key = try privateKey(of: passkey)
        let made = try registration(passkey, userVerified: userVerified)
        let credential = JSONValue.string(b64url(made.credentialId))
        return [
            "id": credential,
            "rawId": credential,
            "type": .string("public-key"),
            "authenticatorAttachment": .string("platform"),
            "response": .object([
                "clientDataJSON": .string(b64url(clientData)),
                "attestationObject": .string(b64url(made.attestationObject)),
                "authenticatorData": .string(b64url(made.authData)),
                "publicKey": .string(b64url(spki(key.publicKey))),
                "publicKeyAlgorithm": .int(Int64(Passkeys.es256)),
                "transports": .array([.string("internal")]),
            ]),
            "clientExtensionResults": .object(["credProps": .object(["rk": .bool(true)])]),
        ]
    }

    /// Authenticator data and signature for a sign-in, from the client data hash.
    public static func assertion(_ passkey: [String: JSONValue], clientDataHash: [UInt8],
                                 userVerified: Bool) throws -> (authData: [UInt8], signature: [UInt8]) {
        guard clientDataHash.count == 32 else { throw PasskeyError("the client data hash must be 32 bytes") }
        let key = try privateKey(of: passkey)
        let authData = try authenticatorData(rpId: passkey["rp_id"]?.stringValue ?? "", userVerified: userVerified)
        return (authData, try sign(key, authData: authData, clientDataHash: clientDataHash))
    }

    /// The PublicKeyCredential (as JSON) that answers a sign-in request.
    public static func authenticationResponse(_ passkey: [String: JSONValue], clientData: [UInt8],
                                              userVerified: Bool) throws -> [String: JSONValue] {
        let made = try assertion(passkey, clientDataHash: sha256(clientData), userVerified: userVerified)
        var response: [String: JSONValue] = [
            "clientDataJSON": .string(b64url(clientData)),
            "authenticatorData": .string(b64url(made.authData)),
            "signature": .string(b64url(made.signature)),
        ]
        if let handle = passkey["user_handle"]?.stringValue, !handle.isEmpty {
            response["userHandle"] = .string(handle)
        }
        let credential = passkey["credential_id"] ?? .string("")
        return [
            "id": credential,
            "rawId": credential,
            "type": .string("public-key"),
            "authenticatorAttachment": .string("platform"),
            "response": .object(response),
            "clientExtensionResults": .object([:]),
        ]
    }
}

/// Which saved passkeys answer a request, and where a new one is saved: the same rules as
/// PasskeyRequests.kt on Android.
public enum PasskeyLogins {
    public struct Match: Equatable, Identifiable {
        public let login: String
        public let passkey: [String: JSONValue]
        public var id: String { passkey["credential_id"]?.stringValue ?? login }
    }

    /// Saved passkeys for rpId, limited to `allowed` credential IDs when the site lists any.
    public static func matches(_ items: [SavedPassword], rpId: String, allowed: Set<String> = []) -> [Match] {
        items.filter { !$0.archived }.flatMap { item in
            Passkeys.passkeys(in: item.extras)
                .filter { $0["rp_id"]?.stringValue == rpId }
                .filter { allowed.isEmpty || allowed.contains($0["credential_id"]?.stringValue ?? "") }
                .map { Match(login: item.name, passkey: $0) }
        }
    }

    /// True when the vault already has a passkey for this website that the website listed as one it knows.
    public static func alreadySaved(_ items: [SavedPassword], rpId: String, excluded: Set<String>) -> Bool {
        guard !excluded.isEmpty else { return false }
        return items.filter { !$0.archived }.contains { item in
            Passkeys.passkeys(in: item.extras).contains {
                $0["rp_id"]?.stringValue == rpId && excluded.contains($0["credential_id"]?.stringValue ?? "")
            }
        }
    }

    /// A name no login uses yet: base, then "base 2", "base 3" and so on.
    static func freeName(_ items: [SavedPassword], base: String) -> String {
        var scalars = String.UnicodeScalarView()
        scalars.append(contentsOf: base.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.prefix(70))
        let label = String(scalars)
        let taken = Set(items.map { Entries.nameKey($0.name) })
        if label.isEmpty || !taken.contains(Entries.nameKey(label)) { return label }
        for number in 2...999 where !taken.contains(Entries.nameKey("\(label) \(number)")) {
            return "\(label) \(number)"
        }
        return "\(label) \(UUID().uuidString.prefix(8))"
    }

    /// Items with `passkey` saved, and the name of the login it went into: the login for the
    /// same site and user name when there is one, otherwise a new login with only the passkey.
    public static func withPasskey(_ items: [SavedPassword], _ passkey: [String: JSONValue],
                                   now: String = Edits.utcNow()) throws -> (items: [SavedPassword], login: String) {
        let rpId = passkey["rp_id"]?.stringValue ?? ""
        let userName = (passkey["user_name"]?.stringValue ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let site = SiteMatch.siteHost(rpId)
        let existing = items.first { item in
            !item.archived && !RecoveryWords.isRecoveryWords(item) && site != nil && SiteMatch.siteHost(item.url) == site
                && item.username.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() == userName.lowercased()
        }
        if let existing {
            let saved = Passkeys.passkeys(in: existing.extras)
            guard saved.count < Passkeys.maxPasskeys else {
                throw VaultError.invalid("This login already has the most passkeys it can keep.")
            }
            var changed = existing
            changed.extras[Passkeys.passkeysKey] = .array((saved + [passkey]).map { .object($0) })
            changed.modified = now
            return (items.map { $0.name == existing.name ? changed : $0 }, existing.name)
        }
        let name = try Entries.cleanName(freeName(items, base: site ?? rpId))
        var entry = SavedPassword(name: name, password: "", username: userName, url: "https://\(rpId)")
        entry.created = now
        entry.modified = now
        entry.extras = [Passkeys.passkeysKey: .array([.object(passkey)])]
        return (try Edits.add(items, entry, now: now), name)
    }
}
