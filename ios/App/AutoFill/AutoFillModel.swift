import Foundation
import LocalPasswordKit
import Observation

/// What the AutoFill extension shows: the unlock step, then the logins (or passkeys) to choose
/// from, or the step that saves a new passkey.
@MainActor
@Observable
final class AutoFillModel {
    enum Wants { case password, oneTimeCode, passkey, newPasskey }

    /// A website asks to sign in with a passkey. iOS has already checked the site may use rpId.
    struct SignIn {
        let rpId: String
        let clientDataHash: [UInt8]
        let allowed: Set<String>
    }

    /// A website asks to save a new passkey.
    struct Create {
        let rpId: String
        let userName: String
        let userHandle: [UInt8]
        let clientDataHash: [UInt8]
        let excluded: Set<String>
    }

    /// What a passkey sign-in hands back to iOS.
    struct Assertion {
        let rpId: String
        let userHandle: [UInt8]
        let credentialId: [UInt8]
        let authData: [UInt8]
        let signature: [UInt8]
        let clientDataHash: [UInt8]
    }

    /// What a new passkey hands back to iOS.
    struct Registration {
        let rpId: String
        let credentialId: [UInt8]
        let attestationObject: [UInt8]
        let clientDataHash: [UInt8]
    }

    private(set) var sites: [String] = []
    private(set) var wants = Wants.password
    private(set) var items: [SavedPassword]?
    private(set) var signIn: SignIn?
    private(set) var create: Create?
    private var opened: OpenVault?
    /// The person picked this login or passkey from iOS's list, so it is filled right after unlocking.
    private var picked = false
    private var pickedUser = ""
    var search = ""

    var fillPassword: (SavedPassword) -> Void = { _ in }
    var fillCode: (String) -> Void = { _ in }
    var fillPasskey: (Assertion) -> Void = { _ in }
    var finishRegistration: (Registration) -> Void = { _ in }
    /// The website already has a passkey from this vault.
    var alreadyRegistered: () -> Void = {}
    var cancel: () -> Void = {}

    var isUnlocked: Bool { items != nil }
    var hasVault: Bool { VaultFile.exists }
    var canUseBiometrics: Bool { BiometricKey.name != nil && BiometricKey.isStored }

    /// The hosts to show under the title, such as "example.com".
    var siteNames: [String] {
        if let rpId = signIn?.rpId ?? create?.rpId { return [rpId] }
        var seen = Set<String>()
        return sites.compactMap(SiteMatch.siteHost).filter { seen.insert($0).inserted }
    }

    func start(sites: [String], wants: Wants, pickedUser: String? = nil) {
        self.sites = sites
        self.wants = wants
        self.picked = pickedUser != nil
        self.pickedUser = pickedUser ?? ""
    }

    func startSignIn(sites: [String], request: SignIn, picked: Bool = false) {
        self.sites = sites
        self.picked = picked
        self.signIn = request
        self.wants = .passkey
    }

    func startCreate(_ request: Create) {
        self.sites = [request.rpId]
        self.create = request
        self.wants = .newPasskey
    }

    func unlock(secret: String) async throws {
        let file = try VaultFile.read()
        let vault = try await Task.detached(priority: .userInitiated) {
            try Vault.open(secret: secret, file: file)
        }.value
        show(vault)
    }

    func unlockWithBiometrics() async throws {
        let key = try await BiometricKey.read(reason: String(localized: "Unlock your vault"))
        show(try Vault.open(dataKey: key, file: try VaultFile.read()))
    }

    private func show(_ vault: OpenVault) {
        if let create, PasskeyLogins.alreadySaved(vault.items, rpId: create.rpId, excluded: create.excluded) {
            alreadyRegistered()
            return
        }
        opened = vault
        items = vault.items
        if picked { fillPicked() }
    }

    /// Fills the login or passkey picked from iOS's list, when exactly one in the vault matches.
    /// Otherwise the list stays on screen to choose from.
    private func fillPicked() {
        switch wants {
        case .passkey:
            if passkeys.count == 1, let only = passkeys.first { try? choose(only) }
        case .password:
            let found = forThisSite.filter { $0.username == pickedUser }
            if found.count == 1 { choose(found[0]) }
        case .oneTimeCode, .newPasskey:
            return
        }
    }

    /// Logins that can fill this request: not archived, not recovery words, and with a password or a readable
    /// two-step key, depending on what was asked for.
    private var candidates: [SavedPassword] {
        (items ?? []).filter { item in
            // Recovery words are never offered for filling.
            guard !item.archived, !RecoveryWords.isRecoveryWords(item) else { return false }
            switch wants {
            case .password, .passkey: return !item.password.isEmpty
            case .oneTimeCode: return Totp.of(item) != nil
            case .newPasskey: return false
            }
        }
    }

    private func matchesSite(_ item: SavedPassword) -> Bool {
        sites.contains { SiteMatch.sameSite(item.url, $0) }
    }

    private func matchesSearch(_ item: SavedPassword) -> Bool {
        let query = search.trimmingCharacters(in: .whitespaces)
        if query.isEmpty { return true }
        return [item.name, item.username, item.url].contains { $0.localizedCaseInsensitiveContains(query) }
    }

    var forThisSite: [SavedPassword] { candidates.filter { matchesSite($0) && matchesSearch($0) } }
    var others: [SavedPassword] { candidates.filter { !matchesSite($0) && matchesSearch($0) } }

    /// The website a login is saved for, such as "example.com"; nil without one.
    func website(of item: SavedPassword) -> String? {
        SiteMatch.siteHost(item.url) ?? (item.url.isEmpty ? nil : item.url)
    }

    /// The saved passkeys that can answer the sign-in request.
    var passkeys: [PasskeyLogins.Match] {
        guard let signIn, let items else { return [] }
        return PasskeyLogins.matches(items, rpId: signIn.rpId, allowed: signIn.allowed)
    }

    func choose(_ item: SavedPassword) {
        switch wants {
        case .password, .passkey:
            saveUse { LastUse.ofLogins($0, [item.name: Edits.utcNow()]) }
            fillPassword(item)
        case .oneTimeCode:
            if let config = Totp.of(item) {
                saveUse { LastUse.ofLogins($0, [item.name: Edits.utcNow()]) }
                fillCode(Totp.code(config).code)
            }
        case .newPasskey:
            return
        }
        forget()
    }

    /// Signs the website's request with the chosen passkey. The person unlocked for this
    /// request, so the answer says they were verified.
    func choose(_ match: PasskeyLogins.Match) throws {
        guard let signIn else { throw PasskeyError("no sign-in request") }
        let made = try PasskeySigning.assertion(match.passkey, clientDataHash: signIn.clientDataHash, userVerified: true)
        let credential = try PasskeySigning.fromB64url(match.passkey["credential_id"]?.stringValue ?? "")
        let handle = (try? PasskeySigning.fromB64url(match.passkey["user_handle"]?.stringValue ?? "")) ?? []
        saveUse { LastUse.ofPasskey($0, credentialId: match.id, at: Edits.utcNow()) }
        forget()
        fillPasskey(Assertion(rpId: signIn.rpId, userHandle: handle, credentialId: credential, authData: made.authData,
                              signature: made.signature, clientDataHash: signIn.clientDataHash))
    }

    /// Where the new passkey goes: the login for the same site and user name, or a new login.
    var newPasskeyLogin: String? {
        guard let create, let items else { return nil }
        let site = SiteMatch.siteHost(create.rpId)
        let user = create.userName.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return items.first { item in
            !item.archived && !RecoveryWords.isRecoveryWords(item) && site != nil && SiteMatch.siteHost(item.url) == site
                && item.username.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() == user
        }?.name
    }

    /// Makes the passkey, saves it in the vault and answers the website. The vault file is read
    /// again just before saving, so nothing the app saved meanwhile is lost.
    func saveNewPasskey() throws {
        guard let create, let opened else { throw PasskeyError("no create request") }
        if opened.isReadOnly {
            throw VaultError.invalid(String(localized: "This vault was made by an older version and opens read only. Open it once in the computer app to add a recovery key, then copy it here again."))
        }
        let passkey = try PasskeySigning.newPasskey(
            rpId: create.rpId, rpName: create.rpId, userHandle: create.userHandle, userName: create.userName,
            userDisplayName: create.userName, now: Edits.utcNow())
        let current = try Vault.open(dataKey: opened.dataKey, file: try VaultFile.read())
        if PasskeyLogins.alreadySaved(current.items, rpId: create.rpId, excluded: create.excluded) {
            forget()
            alreadyRegistered()
            return
        }
        let saved = try PasskeyLogins.withPasskey(current.items, passkey)
        try VaultFile.write(try Vault.save(current, items: saved.items))
        let made = try PasskeySigning.registration(passkey, userVerified: true)
        let list = SystemLoginStore.isOn ? SystemLogins.list(saved.items) : nil
        forget()
        let answer = Registration(rpId: create.rpId, credentialId: made.credentialId,
                                  attestationObject: made.attestationObject, clientDataHash: create.clientDataHash)
        Task {
            // The new passkey joins iOS's list before the extension closes.
            if let list { await SystemLoginStore.replace(list) }
            finishRegistration(answer)
        }
    }

    /// Saves when a login or passkey was used, before iOS closes the extension. The vault file is read
    /// again first, so nothing the app saved meanwhile is lost. A failure never stops the filling: only
    /// the last-used date is not kept.
    private func saveUse(_ change: ([SavedPassword]) -> [SavedPassword]) {
        guard let opened, !opened.isReadOnly, let file = try? VaultFile.read(),
              let current = try? Vault.open(dataKey: opened.dataKey, file: file),
              let saved = try? Vault.save(current, items: change(current.items)) else { return }
        try? VaultFile.write(saved)
    }

    /// Nothing stays unlocked once the extension has answered.
    private func forget() {
        items = nil
        opened = nil
    }
}
