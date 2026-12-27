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

    /// Saves what the user changed in an edit form that showed `opened`. A sync can change the
    /// login while the form is open, so only the changed fields are written, to the login as it
    /// is now. Fields the form does not show, such as passkeys, stay as they are saved.
    /// A `twoStepKey` replaces the login's two-step setup key ("" removes it); nil keeps it.
    public static func update(_ items: [SavedPassword], opened: SavedPassword, with edited: SavedPassword,
                              twoStepKey: String? = nil, now: String = utcNow()) throws -> [SavedPassword] {
        guard let latest = items.first(where: { $0.name == opened.name }) else {
            throw VaultError.invalid("That login is gone.")
        }
        var changed = latest
        func take(_ field: WritableKeyPath<SavedPassword, String>, _ clean: (String) throws -> String) throws {
            if !Entries.same(edited[keyPath: field], opened[keyPath: field]) {
                changed[keyPath: field] = try clean(edited[keyPath: field])
            }
        }
        try take(\.name) { try Entries.cleanName($0) }
        try take(\.username) { try Entries.cleanUsername($0) }
        try take(\.url) { try Entries.cleanUrl($0) }
        try take(\.notes) { try Entries.cleanNotes($0) }
        try take(\.category) { try Entries.cleanCategory($0) }
        if edited.favorite != opened.favorite { changed.favorite = edited.favorite }
        if edited.archived != opened.archived { changed.archived = edited.archived }
        if let twoStepKey { changed = try Totp.withKey(changed, setupKey: twoStepKey) }
        if changed.created.isEmpty { changed.created = now }
        changed.modified = now
        if !Entries.same(edited.password, opened.password) {
            changed = try withChangedPassword(changed, edited.password, now: now)
        }
        let stamped = try Entries.normalize(changed, anyLength: true)
        let others = items.filter { $0.name != opened.name }
        if others.contains(where: { Entries.nameKey($0.name) == Entries.nameKey(stamped.name) }) {
            throw VaultError.invalid("Another login already uses that name.")
        }
        return [stamped] + others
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
        if Entries.same(secret, item.password) { return item }
        var changed = item
        changed.password = secret
        changed.modified = now
        if !item.password.isEmpty {
            changed.history = try historyAfterChange(item.password, item.history, replacedAt: now)
        }
        return try Entries.normalize(changed, anyLength: true)
    }

    public static func historyAfterChange(_ oldPassword: String, _ history: [PasswordRevision],
                                          replacedAt: String) throws -> [PasswordRevision] {
        let secret = try Entries.passwordLine(oldPassword)
        var revisions = [PasswordRevision(password: secret, replacedAt: replacedAt)]
        for item in history {
            guard let previous = try? Entries.passwordLine(item.password),
                  !revisions.contains(where: { Entries.same($0.password, previous) }) else { continue }
            revisions.append(PasswordRevision(password: previous, replacedAt: item.replacedAt))
            if revisions.count >= Entries.maxPasswordHistory { break }
        }
        return Array(revisions.prefix(Entries.maxPasswordHistory))
    }
}
