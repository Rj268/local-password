import AuthenticationServices
import Foundation
import LocalPasswordKit

/// iOS's list of Local Password's logins (ASCredentialIdentityStore), so Safari and other apps
/// can offer them by name above the keyboard and in the passkey sheet. It holds only what
/// SystemLogins gives it: sites, usernames and passkey IDs, never a password or a key.
/// Picking one still opens the AutoFill extension, which unlocks the vault first.
enum SystemLoginStore {
    private static let key = "listInSystem"

    /// Shared with the AutoFill extension through the App Group, when there is one.
    private static var defaults: UserDefaults {
        UserDefaults(suiteName: AppGroup.identifier) ?? .standard
    }

    /// On unless the person turned it off in Settings.
    static var isOn: Bool {
        get { defaults.object(forKey: key) as? Bool ?? true }
        set { defaults.set(newValue, forKey: key) }
    }

    /// Makes iOS's list exactly [list]. Does nothing while Local Password is off in the
    /// iPhone's AutoFill settings: iOS keeps no list for a provider that is not turned on.
    static func replace(_ list: SystemLogins.List) async {
        let store = ASCredentialIdentityStore.shared
        guard await store.state().isEnabled else { return }
        var identities: [any ASCredentialIdentity] = list.passwords.map { login in
            ASPasswordCredentialIdentity(
                serviceIdentifier: ASCredentialServiceIdentifier(identifier: login.host, type: .domain),
                user: login.user, recordIdentifier: nil)
        }
        identities += list.passkeys.map { passkey in
            ASPasskeyCredentialIdentity(
                relyingPartyIdentifier: passkey.rpId, userName: passkey.userName,
                credentialID: Data(passkey.credentialId), userHandle: Data(passkey.userHandle),
                recordIdentifier: nil)
        }
        _ = try? await store.replaceCredentialIdentities(identities)
    }

    static func clear() async {
        _ = try? await ASCredentialIdentityStore.shared.removeAllCredentialIdentities()
    }
}
