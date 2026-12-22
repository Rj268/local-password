import AuthenticationServices

/// Whether iOS fills logins from Local Password, and turning that on.
enum AutoFillSetting {
    static func isOn() async -> Bool {
        await ASCredentialIdentityStore.shared.state().isEnabled
    }

    /// iOS 18 asks the person right here and one tap turns it on. Earlier versions, and a No,
    /// open the page in the Settings app instead. An app cannot turn it on without the person.
    @discardableResult
    static func turnOn() async -> Bool {
        if await isOn() {
            try? await ASSettingsHelper.openCredentialProviderAppSettings()
            return true
        }
        if #available(iOS 18.0, *) {
            if await ASSettingsHelper.requestToTurnOnCredentialProviderExtension() { return true }
            // Asked again within ten seconds, iOS answers No without showing the question.
        }
        try? await ASSettingsHelper.openCredentialProviderAppSettings()
        return await isOn()
    }
}
