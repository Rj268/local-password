import LocalPasswordKit
import SwiftUI

struct AutoFillView: View {
    @Environment(AutoFillModel.self) private var model

    var body: some View {
        NavigationStack {
            Group {
                if model.isUnlocked && model.wants == .newPasskey {
                    SavePasskeyView()
                } else if model.isUnlocked {
                    ChooseLoginView()
                } else {
                    AutoFillUnlockView()
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { model.cancel() }
                }
            }
        }
    }
}

private struct AutoFillUnlockView: View {
    @Environment(AutoFillModel.self) private var model
    @State private var secret = ""
    @State private var working = false
    @State private var error: String?
    @State private var triedBiometrics = false

    var body: some View {
        Form {
            Section {
                if !model.siteNames.isEmpty {
                    Text(model.siteNames.joined(separator: ", ")).font(.headline)
                }
                Text(unlockHint).foregroundStyle(.secondary)
            }
            if model.hasVault {
                Section {
                    SecureField("Passphrase or recovery key", text: $secret)
                        .textContentType(.password)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .submitLabel(.go)
                        .onSubmit(unlock)
                } footer: {
                    MessageText(text: error)
                }
                Section {
                    if working {
                        ProgressView()
                    } else {
                        Button("Unlock", action: unlock).disabled(secret.isEmpty)
                        if model.canUseBiometrics, let name = BiometricKey.name {
                            Button("Unlock with \(name)", action: unlockWithBiometrics)
                        }
                    }
                }
            } else {
                Section {
                    Text("There is no vault on this iPhone yet. Open Local Password to create one or bring one over.")
                }
            }
        }
        .navigationTitle("Local Password")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            guard !triedBiometrics, model.hasVault, model.canUseBiometrics else { return }
            triedBiometrics = true
            unlockWithBiometrics()
        }
    }

    private var unlockHint: LocalizedStringKey {
        switch model.wants {
        case .newPasskey: "Unlock to save a passkey for this website in your vault."
        case .passkey: "Unlock to sign in with a passkey or choose a login. Local Password only notes when you last used it."
        default: "Unlock to choose a login. Local Password only notes when you last used it."
        }
    }

    private func unlock() {
        guard !secret.isEmpty, !working else { return }
        working = true
        error = nil
        Task {
            do {
                try await model.unlock(secret: secret)
                secret = ""
            } catch {
                self.error = error.displayText
            }
            working = false
        }
    }

    private func unlockWithBiometrics() {
        Task {
            do {
                try await model.unlockWithBiometrics()
            } catch BiometricKey.Failure.missing {
                error = String(localized: "Face ID unlock was turned off because the faces or fingers on this iPhone changed. Unlock with your passphrase, then turn it on again in Settings.")
            } catch {
                // Face ID was cancelled or failed: the passphrase field stays.
            }
        }
    }
}

private struct ChooseLoginView: View {
    @Environment(AutoFillModel.self) private var model
    @State private var error: String?

    var body: some View {
        @Bindable var model = model
        List {
            let passkeys = model.passkeys
            let matching = model.forThisSite
            let others = model.others
            if !passkeys.isEmpty {
                Section {
                    ForEach(passkeys) { match in
                        Button {
                            sign(match)
                        } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(match.login).foregroundStyle(.primary)
                                let user = match.passkey["user_name"]?.stringValue ?? ""
                                if !user.isEmpty {
                                    Text(user).font(.footnote).foregroundStyle(.secondary)
                                }
                            }
                        }
                        .accessibilityIdentifier("passkey")
                    }
                } header: {
                    Text("Passkeys for this site")
                } footer: {
                    MessageText(text: error)
                }
            } else if model.wants == .passkey {
                Section {
                    Text("No passkey for this site is saved in Local Password.").foregroundStyle(.secondary)
                }
            }
            if !matching.isEmpty {
                Section("Logins for this site") {
                    ForEach(matching, id: \.name) { row($0) }
                }
            }
            if !others.isEmpty {
                Section(matching.isEmpty ? "Your logins" : "Other logins") {
                    MessageText(text: String(localized: "These logins do not match this site. Check the saved website before filling."))
                    ForEach(others, id: \.name) { row($0) }
                }
            }
            if matching.isEmpty && others.isEmpty && model.wants != .passkey {
                Text(model.wants == .oneTimeCode
                    ? "No login has a two-factor key that matches."
                    : "No saved login matches.")
                    .foregroundStyle(.secondary)
            }
        }
        .searchable(text: $model.search, prompt: "Search logins")
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
    }

    private var title: LocalizedStringKey {
        switch model.wants {
        case .oneTimeCode: "Choose a one-time code"
        case .passkey: "Sign in"
        default: "Choose a login"
        }
    }

    private func sign(_ match: PasskeyLogins.Match) {
        do {
            try model.choose(match)
        } catch {
            self.error = String(localized: "This passkey can't be used. Nothing was sent to the website.")
        }
    }

    private func row(_ item: SavedPassword) -> some View {
        Button {
            model.choose(item)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(item.name).foregroundStyle(.primary)
                if !item.username.isEmpty {
                    Text(item.username).font(.footnote).foregroundStyle(.secondary)
                }
                // A login for another site can be chosen too, so every row says where it belongs.
                Text(model.website(of: item) ?? String(localized: "No website saved"))
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
    }
}

/// Saves a new passkey for the website, in the login for the same site and user name, or in a
/// new login that has only the passkey.
private struct SavePasskeyView: View {
    @Environment(AutoFillModel.self) private var model
    @State private var working = false
    @State private var error: String?

    var body: some View {
        Form {
            if let create = model.create {
                Section {
                    LabeledContent("Website", value: create.rpId)
                    if !create.userName.isEmpty {
                        LabeledContent("Account", value: create.userName)
                    }
                } footer: {
                    if let login = model.newPasskeyLogin {
                        Text("The passkey is saved with your login \(login).")
                    } else {
                        Text("The passkey is saved in a new login for this website.")
                    }
                }
                Section {
                    if working {
                        ProgressView()
                    } else {
                        Button("Save passkey", action: save).accessibilityIdentifier("savePasskey")
                    }
                } footer: {
                    MessageText(text: error)
                }
            }
        }
        .navigationTitle("Save a passkey")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func save() {
        working = true
        error = nil
        do {
            try model.saveNewPasskey()
        } catch let failure as LocalPasswordKit.VaultError {
            error = failure.displayText
        } catch {
            self.error = String(localized: "Local Password could not save this passkey. Nothing was changed.")
        }
        working = false
    }
}
