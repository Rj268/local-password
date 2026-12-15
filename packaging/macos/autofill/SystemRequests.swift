import Foundation

/// The AutoFill extension's messages to the Local Password app and the checks on its replies:
/// the Swift side of browser_bridge.py's version 3 ("system-passkey-get" and
/// "system-passkey-create"). macOS has already checked the website, and made the client data
/// itself: the extension passes on the site (rp_id) and the client data hash, and the app,
/// after the user approves, returns what macOS needs to answer the website.
enum SystemRequests {
    static let passkeyErrors: Set<String> = ["passkey_exists", "no_matching_passkey", "passkey_refused"]
    static let userVerifications: Set<String> = ["required", "preferred", "discouraged"]
    /// browser_bridge.MAX_LISTED_IDS: a longer list is cut, not refused.
    static let maxListed = 100

    static func base64url(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// Unpadded base64url only, as the app sends it.
    static func data(base64url text: String) -> Data? {
        guard !text.isEmpty,
              text.unicodeScalars.allSatisfy({ ($0.isASCII && CharacterSet.alphanumerics.contains($0)) || $0 == "-" || $0 == "_" })
        else { return nil }
        var standard = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        standard += String(repeating: "=", count: (4 - standard.count % 4) % 4)
        return Data(base64Encoded: standard)
    }

    static func verification(_ preference: String) -> String {
        userVerifications.contains(preference) ? preference : "preferred"
    }

    static func signIn(rpId: String, clientDataHash: Data, allowed: [Data], userVerification: String) -> [String: Any] {
        [
            "version": 3, "action": "system-passkey-get", "rp_id": rpId,
            "client_data_hash": base64url(clientDataHash),
            "allow": allowed.prefix(maxListed).filter { !$0.isEmpty }.map(base64url),
            "user_verification": verification(userVerification),
        ]
    }

    static func create(rpId: String, clientDataHash: Data, userName: String, userHandle: Data, excluded: [Data],
                       userVerification: String) -> [String: Any] {
        [
            "version": 3, "action": "system-passkey-create", "rp_id": rpId,
            "client_data_hash": base64url(clientDataHash),
            "exclude": excluded.prefix(maxListed).filter { !$0.isEmpty }.map(base64url),
            "user_verification": verification(userVerification),
            "user_name": userName, "user_handle": base64url(userHandle),
        ]
    }

    /// The same checks as browser_bridge.check_response for a sign-in: the parts for [rpId], or a known error.
    static func checkSignIn(_ reply: Data, rpId: String) -> [String: Any] {
        check(reply, rpId: rpId, fields: ["ok", "rp_id", "credential_id", "user_handle", "authenticator_data", "signature"],
              parts: ["credential_id", "authenticator_data", "signature"], mayBeEmpty: ["user_handle"])
    }

    /// The same checks as browser_bridge.check_response for a create.
    static func checkCreate(_ reply: Data, rpId: String) -> [String: Any] {
        check(reply, rpId: rpId, fields: ["ok", "rp_id", "credential_id", "attestation_object"],
              parts: ["credential_id", "attestation_object"], mayBeEmpty: [])
    }

    private static func check(_ reply: Data, rpId: String, fields: Set<String>, parts: [String],
                              mayBeEmpty: [String]) -> [String: Any] {
        guard let message = try? JSONSerialization.jsonObject(with: reply) as? [String: Any],
              let ok = message["ok"] as? NSNumber, CFGetTypeID(ok) == CFBooleanGetTypeID()
        else { return BridgeClient.failure("request_failed") }
        if ok.boolValue {
            guard Set(message.keys) == fields, message["rp_id"] as? String == rpId,
                  parts.allSatisfy({ (message[$0] as? String).flatMap(data(base64url:)) != nil }),
                  mayBeEmpty.allSatisfy({ guard let text = message[$0] as? String else { return false }
                                          return text.isEmpty || data(base64url: text) != nil })
            else { return BridgeClient.failure("request_failed") }
            return message
        }
        if let error = message["error"] as? String, BridgeClient.errors.contains(error) || passkeyErrors.contains(error) {
            return BridgeClient.failure(error)
        }
        return BridgeClient.failure("request_failed")
    }

    /// The canonical HTTPS origin browser_bridge accepts for a password fill, from what macOS
    /// names: a web address (Safari) or a domain (other apps). Nil for anything else.
    static func origin(forServiceIdentifier identifier: String, isURL: Bool) -> String? {
        let host: String
        var port: Int?
        if isURL {
            guard let url = URL(string: identifier), url.scheme?.lowercased() == "https",
                  let name = url.host, !name.isEmpty
            else { return nil }
            host = name
            port = url.port
        } else {
            host = identifier
        }
        let lower = host.lowercased()
        guard !lower.isEmpty, lower.count <= 253, !lower.hasSuffix("."),
              lower.unicodeScalars.allSatisfy({ ($0.isASCII && CharacterSet.alphanumerics.contains($0)) || $0 == "-" || $0 == "." })
        else { return nil }
        if let port, port != 443 {
            guard (1...65535).contains(port) else { return nil }
            return "https://\(lower):\(port)"
        }
        return "https://\(lower)"
    }
}
