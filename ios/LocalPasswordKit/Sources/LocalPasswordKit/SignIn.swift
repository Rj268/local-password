/// Which logins may be saved without a password, and what that does to the file versions.
/// Matches sign_in.py on the computer; code_vectors.json pins the cases.
public enum SignIn {
    public static let ordinary = 0
    public static let passkeyOnly = 1
    public static let codeOnly = 2

    /// A code is saved, even one this version cannot read: it must never make a vault look damaged.
    public static func hasCode(_ extras: [String: JSONValue]) -> Bool {
        !(extras[Totp.key]?.stringValue ?? "").isBlank
    }

    public static func needsNoPassword(_ extras: [String: JSONValue]) -> Bool {
        Passkeys.hasPasskeys(extras) || hasCode(extras)
    }

    /// A login with no password and no passkey, only a website code.
    public static func isCodeOnly(_ item: SavedPassword) -> Bool {
        item.password.isEmpty && hasCode(item.extras) && !Passkeys.hasPasskeys(item.extras)
    }

    /// The newest kind of login among entries as stored.
    public static func fileLevel(_ entries: [[String: JSONValue]]) -> Int {
        entries.map { entry in
            if entry["password"] != .string("") { return ordinary }
            return Passkeys.hasPasskeys(entry) ? passkeyOnly : codeOnly
        }.max() ?? ordinary
    }

    /// Two logins with no password and different codes are different logins, so neither code is lost.
    static func codesClash(_ local: SavedPassword, _ incoming: SavedPassword) -> Bool {
        local.password.isEmpty && hasCode(local.extras) && hasCode(incoming.extras)
            && Entries.trim(Totp.text(local)) != Entries.trim(Totp.text(incoming))
    }
}
