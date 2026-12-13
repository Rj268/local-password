import Foundation
import LocalPasswordKit
import Observation

/// What the AutoFill extension shows: the unlock step, then the logins to choose from.
@MainActor
@Observable
final class AutoFillModel {
    enum Wants { case password, oneTimeCode }

    private(set) var sites: [String] = []
    private(set) var wants = Wants.password
    private(set) var items: [SavedPassword]?
    var search = ""

    var fillPassword: (SavedPassword) -> Void = { _ in }
    var fillCode: (String) -> Void = { _ in }
    var cancel: () -> Void = {}

    var isUnlocked: Bool { items != nil }
    var hasVault: Bool { VaultFile.exists }
    var canUseBiometrics: Bool { BiometricKey.name != nil && BiometricKey.isStored }

    /// The hosts to show under the title, such as "example.com".
    var siteNames: [String] {
        var seen = Set<String>()
        return sites.compactMap(SiteMatch.siteHost).filter { seen.insert($0).inserted }
    }

    func start(sites: [String], wants: Wants) {
        self.sites = sites
        self.wants = wants
    }

    func unlock(secret: String) async throws {
        let file = try VaultFile.read()
        let opened = try await Task.detached(priority: .userInitiated) {
            try Vault.open(secret: secret, file: file)
        }.value
        items = opened.items
    }

    func unlockWithBiometrics() async throws {
        let key = try await BiometricKey.read(reason: String(localized: "Unlock your vault"))
        items = try Vault.open(dataKey: key, file: try VaultFile.read()).items
    }

    /// Logins that can fill this request: not archived, and with a password or a readable
    /// two-step key, depending on what was asked for.
    private var candidates: [SavedPassword] {
        (items ?? []).filter { item in
            guard !item.archived else { return false }
            switch wants {
            case .password: return !item.password.isEmpty
            case .oneTimeCode: return Totp.of(item) != nil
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

    func choose(_ item: SavedPassword) {
        switch wants {
        case .password:
            fillPassword(item)
        case .oneTimeCode:
            if let config = Totp.of(item) { fillCode(Totp.code(config).code) }
        }
        items = nil
    }
}
