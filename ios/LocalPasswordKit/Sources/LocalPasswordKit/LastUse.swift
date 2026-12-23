/// When a login or passkey was last used, as Vault.touchLastUsed and PasskeyRequests.withLastUsed on
/// Android and touch_last_used on the computer. Only the last-used time changes, never the
/// modified time, and a later time already saved is kept.
public enum LastUse {
    /// `items` with each login in `stamps` (name to time) marked as used then.
    public static func ofLogins(_ items: [SavedPassword], _ stamps: [String: String]) -> [SavedPassword] {
        guard !stamps.isEmpty else { return items }
        return items.map { item in
            guard let stamp = stamps[item.name], Ordering.less(item.lastUsed, stamp) else { return item }
            var used = item
            used.lastUsed = stamp
            return used
        }
    }

    /// `items` with the passkey `credentialId`, and its login, marked as used at `stamp`.
    public static func ofPasskey(_ items: [SavedPassword], credentialId: String, at stamp: String) -> [SavedPassword] {
        items.map { item in
            guard let list = item.extras[Passkeys.passkeysKey]?.arrayValue else { return item }
            var changed = false
            // Records this version cannot read stay as they are.
            let updated = list.map { value -> JSONValue in
                guard Passkeys.isValid(value), var passkey = value.objectValue,
                      passkey["credential_id"]?.stringValue == credentialId,
                      Ordering.less(passkey["last_used"]?.stringValue ?? "", stamp) else { return value }
                passkey["last_used"] = .string(stamp)
                changed = true
                return .object(passkey)
            }
            guard changed else { return item }
            var used = item
            used.extras[Passkeys.passkeysKey] = .array(updated)
            used.lastUsed = Ordering.later(item.lastUsed, stamp)
            return used
        }
    }
}
