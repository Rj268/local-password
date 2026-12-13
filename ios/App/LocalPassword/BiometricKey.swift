import Foundation
import LocalAuthentication
import Security

/// Face ID unlock keeps the vault's data key in the Keychain, readable only after Face ID
/// (or Touch ID) on this device, and only while the iPhone has a passcode. Enrolling a new
/// face removes it, as the Android app does with a new fingerprint.
enum BiometricKey {
    private static let service = "app.localpassword.vault-key"
    private static let account = "saved.vault"

    enum Failure: Error {
        case notAvailable
        case keychain(OSStatus)
        case missing
    }

    /// "Face ID", "Touch ID" or "Optic ID", or nil when none is set up.
    static var name: String? {
        let context = LAContext()
        guard context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: nil) else { return nil }
        switch context.biometryType {
        case .faceID: return "Face ID"
        case .touchID: return "Touch ID"
        case .opticID: return "Optic ID"
        default: return nil
        }
    }

    static func store(_ key: [UInt8]) throws {
        remove()
        var error: Unmanaged<CFError>?
        guard let access = SecAccessControlCreateWithFlags(
            nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly, .biometryCurrentSet, &error
        ) else { throw Failure.notAvailable }
        let query: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: service,
            kSecAttrAccount: account,
            kSecAttrAccessControl: access,
            kSecValueData: Data(key),
        ]
        let status = SecItemAdd(query as CFDictionary, nil)
        guard status == errSecSuccess else { throw Failure.keychain(status) }
    }

    /// Asks for Face ID, then reads the key with that approval.
    static func read(reason: String) async throws -> [UInt8] {
        let context = LAContext()
        context.localizedFallbackTitle = ""
        _ = try await context.evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, localizedReason: reason)
        let query: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: service,
            kSecAttrAccount: account,
            kSecReturnData: true,
            kSecMatchLimit: kSecMatchLimitOne,
            kSecUseAuthenticationContext: context,
        ]
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { throw Failure.missing }
        guard status == errSecSuccess, let data = result as? Data else { throw Failure.keychain(status) }
        return Array(data)
    }

    /// Checks Face ID works before turning it on, so the system asks for permission now.
    static func confirm(reason: String) async throws {
        _ = try await LAContext().evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, localizedReason: reason)
    }

    static func remove() {
        let query: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: service,
            kSecAttrAccount: account,
        ]
        SecItemDelete(query as CFDictionary)
    }
}
