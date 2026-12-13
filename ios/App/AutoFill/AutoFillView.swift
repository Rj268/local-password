import LocalPasswordKit
import SwiftUI

struct AutoFillView: View {
    @Environment(AutoFillModel.self) private var model

    var body: some View {
        NavigationStack {
            Group {
                if model.isUnlocked {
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
                Text("Unlock to choose a login. Nothing is saved or changed.")
                    .foregroundStyle(.secondary)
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

    var body: some View {
        @Bindable var model = model
        List {
            let matching = model.forThisSite
            let others = model.others
            if !matching.isEmpty {
                Section("Logins for this site") {
                    ForEach(matching, id: \.name) { row($0) }
                }
            }
            if !others.isEmpty {
                Section(matching.isEmpty ? "Your logins" : "Other logins") {
                    ForEach(others, id: \.name) { row($0) }
                }
            }
            if matching.isEmpty && others.isEmpty {
                Text(model.wants == .oneTimeCode
                    ? "No login has a two-factor key that matches."
                    : "No saved login matches.")
                    .foregroundStyle(.secondary)
            }
        }
        .searchable(text: $model.search, prompt: "Search logins")
        .navigationTitle(model.wants == .oneTimeCode ? "Choose a one-time code" : "Choose a login")
        .navigationBarTitleDisplayMode(.inline)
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
            }
        }
    }
}
