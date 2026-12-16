/// What the iPhone app lets iOS list so Safari and other apps can offer a login by name
/// (ASCredentialIdentityStore): each login's site and username, and each passkey's site,
/// account name and IDs. Never a password, a two-step key or a passkey's private key.
/// The same rules as system_logins.py in the Mac app.
public enum SystemLogins {
    /// iOS asks for no more; a vault with more lists the first ones in order.
    public static let maxIdentities = 5000

    public struct Password: Hashable, Comparable, Sendable {
        public let host: String
        public let user: String

        public init(host: String, user: String) {
            self.host = host
            self.user = user
        }

        public static func < (lhs: Password, rhs: Password) -> Bool {
            (lhs.host, lhs.user) < (rhs.host, rhs.user)
        }
    }

    public struct Passkey: Hashable, Sendable {
        public let rpId: String
        public let userName: String
        public let credentialId: [UInt8]
        public let userHandle: [UInt8]

        public init(rpId: String, userName: String, credentialId: [UInt8], userHandle: [UInt8]) {
            self.rpId = rpId
            self.userName = userName
            self.credentialId = credentialId
            self.userHandle = userHandle
        }
    }

    public struct List: Equatable, Sendable {
        public let passwords: [Password]
        public let passkeys: [Passkey]
    }

    /// The domain iOS matches a saved login against: example.com for https://www.example.com/x.
    /// Nil for an address iOS would not list: an IP address, one with a port, or not a domain.
    public static func loginHost(_ url: String) -> String? {
        let trimmed = url.trimmingCharacters(in: .whitespacesAndNewlines)
        var rest = Substring(trimmed)
        if let scheme = trimmed.range(of: "://") { rest = trimmed[scheme.upperBound...] }
        var authority = rest.prefix { $0 != "/" && $0 != "?" && $0 != "#" }
        if let at = authority.lastIndex(of: "@") { authority = authority[authority.index(after: at)...] }
        // A port, or an IPv6 address.
        if authority.contains(":") || authority.contains("[") { return nil }
        guard let host = SiteMatch.siteHost(trimmed) else { return nil }
        let labels = host.split(separator: ".", omittingEmptySubsequences: false)
        guard labels.count >= 2, host.count <= 253 else { return nil }
        for label in labels {
            guard !label.isEmpty, label.count <= 63, !label.hasPrefix("-"), !label.hasSuffix("-"),
                  label.unicodeScalars.allSatisfy({ ("a"..."z").contains($0) || ("0"..."9").contains($0) || $0 == "-" })
            else { return nil }
        }
        // An IPv4 address: the last label of a domain is never all digits.
        if let last = labels.last, last.allSatisfy(\.isNumber) { return nil }
        return host
    }

    static func bytes(_ value: JSONValue?) -> [UInt8]? {
        guard let text = value?.stringValue, !text.isEmpty else { return nil }
        return try? PasskeySigning.fromB64url(text)
    }

    /// What iOS may list for the vault's items: no archived logins, no secrets.
    public static func list(_ items: [SavedPassword]) -> List {
        var passwords = Set<Password>()
        var passkeys: [Passkey] = []
        var seen = Set<[UInt8]>()
        for item in items where !item.archived {
            if !item.url.isEmpty, RecoveryWords.holdsPassword(item), let host = loginHost(item.url) {
                passwords.insert(Password(host: host, user: item.username))
            }
            for passkey in Passkeys.passkeys(in: item.extras) {
                guard let rpId = passkey["rp_id"]?.stringValue, let credential = bytes(passkey["credential_id"]),
                      seen.insert(credential).inserted else { continue }
                var name = passkey["user_name"]?.stringValue ?? ""
                if name.isEmpty { name = item.username }
                if name.isEmpty { name = rpId }
                passkeys.append(Passkey(rpId: rpId, userName: name, credentialId: credential,
                                        userHandle: bytes(passkey["user_handle"]) ?? []))
            }
        }
        let sortedKeys = passkeys.sorted { a, b in
            if a.rpId != b.rpId { return a.rpId < b.rpId }
            if a.userName != b.userName { return a.userName < b.userName }
            return a.credentialId.lexicographicallyPrecedes(b.credentialId)
        }
        return List(passwords: Array(passwords.sorted().prefix(maxIdentities)),
                    passkeys: Array(sortedKeys.prefix(maxIdentities)))
    }
}
