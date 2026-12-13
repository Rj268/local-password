import Foundation

/// Adding, changing and removing logins, with the same rules as Vault.kt: names stay
/// unique ignoring case, and a changed password moves the old one into the history.
public enum Edits {
    /// The time now as the other apps write it, such as 2026-12-13T09:30:00Z.
    public static func utcNow(_ date: Date = Date()) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.string(from: date)
    }

    public static func add(_ items: [SavedPassword], _ item: SavedPassword, now: String = utcNow()) throws -> [SavedPassword] {
        var fresh = item
        if fresh.created.isEmpty { fresh.created = now }
        if fresh.modified.isEmpty { fresh.modified = now }
        fresh = try Entries.normalize(fresh)
        if items.contains(where: { Entries.nameKey($0.name) == Entries.nameKey(fresh.name) }) {
            throw VaultError.invalid(
                "A login already uses that name. Choose a different name, or use Edit in Vault to update it. "
                    + "Nothing was replaced.")
        }
        return [fresh] + items
    }

    /// Saves an edit of the login called `previousName`. Fields the editor does not show,
    /// such as two-step keys and passkeys, are kept from the saved login.
    /// A `twoStepKey` replaces the login's two-step setup key ("" removes it); nil keeps it.
    public static func update(_ items: [SavedPassword], previousName: String, with updated: SavedPassword,
                              twoStepKey: String? = nil, now: String = utcNow()) throws -> [SavedPassword] {
        guard let latest = items.first(where: { $0.name == previousName }) else {
            throw VaultError.invalid("That login is gone.")
        }
        var base = latest
        base.name = updated.name
        base.username = updated.username
        base.url = updated.url
        base.notes = updated.notes
        base.category = updated.category
        base.favorite = updated.favorite
        base.archived = updated.archived
        if let twoStepKey { base = try Totp.withKey(base, setupKey: twoStepKey) }
        if base.created.isEmpty { base.created = now }
        let stamped: SavedPassword
        if updated.password != latest.password {
            stamped = try withChangedPassword(base, updated.password, now: now)
        } else {
            base.modified = now
            stamped = try Entries.normalize(base)
        }
        if stamped.name != previousName && items.contains(where: {
            $0.name != previousName && Entries.nameKey($0.name) == Entries.nameKey(stamped.name)
        }) {
            throw VaultError.invalid("Another login already uses that name.")
        }
        return [stamped] + items.filter { $0.name != previousName }
    }

    public static func remove(_ items: [SavedPassword], name: String) -> [SavedPassword] {
        items.filter { $0.name != name }
    }

    /// Swaps the password and keeps the old one in history. The new password may be empty
    /// only when the login has a passkey; an empty old password is not added to history.
    public static func withChangedPassword(_ item: SavedPassword, _ newPassword: String,
                                           now: String = utcNow()) throws -> SavedPassword {
        var candidate = item
        candidate.password = newPassword
        let secret = try Entries.storedPassword(candidate)
        if secret == item.password { return item }
        var changed = item
        changed.password = secret
        changed.modified = now
        if !item.password.isEmpty {
            changed.history = try historyAfterChange(item.password, item.history, replacedAt: now)
        }
        return try Entries.normalize(changed)
    }

    public static func historyAfterChange(_ oldPassword: String, _ history: [PasswordRevision],
                                          replacedAt: String) throws -> [PasswordRevision] {
        let secret = try Entries.passwordLine(oldPassword)
        var revisions = [PasswordRevision(password: secret, replacedAt: replacedAt)]
        for item in history {
            guard let previous = try? Entries.passwordLine(item.password), previous != secret,
                  !revisions.contains(where: { $0.password == previous }) else { continue }
            revisions.append(PasswordRevision(password: previous, replacedAt: item.replacedAt))
            if revisions.count >= Entries.maxPasswordHistory { break }
        }
        return Array(revisions.prefix(Entries.maxPasswordHistory))
    }
}
