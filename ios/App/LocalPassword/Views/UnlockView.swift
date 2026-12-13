import LocalPasswordKit
import SwiftUI

struct UnlockView: View {
    @Environment(AppModel.self) private var model
    @State private var secret = ""
    @State private var working = false
    @State private var error: String?
    @State private var triedBiometrics = false
    @FocusState private var focused: Bool

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    VStack(spacing: 12) {
                        Image(systemName: "lock.fill")
                            .font(.system(size: 44))
                            .foregroundStyle(.tint)
                            .accessibilityHidden(true)
                        Text("Vault locked").font(.title2.bold())
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 8)
                }
                Section {
                    SecureField("Passphrase or recovery key", text: $secret)
                        .textContentType(.password)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .focused($focused)
                        .accessibilityIdentifier("unlockSecret")
                        .submitLabel(.go)
                        .onSubmit(unlock)
                        .disabled(working)
                } footer: {
                    VStack(alignment: .leading, spacing: 6) {
                        MessageText(text: error)
                        MessageText(text: model.notice, isError: false)
                    }
                }
                Section {
                    if working {
                        HStack {
                            ProgressView()
                            Text("Unlocking…").padding(.leading, 8)
                        }
                    } else {
                        Button("Unlock", action: unlock)
                            .disabled(secret.isEmpty)
                            .accessibilityIdentifier("unlock")
                        if model.biometricsEnabled, let name = BiometricKey.name {
                            Button("Unlock with \(name)") {
                                Task { await model.unlockWithBiometrics() }
                            }
                        }
                    }
                }
            }
            .navigationTitle("Local Password")
            .navigationBarTitleDisplayMode(.inline)
            .task {
                guard !triedBiometrics else { return }
                triedBiometrics = true
                if model.biometricsEnabled {
                    await model.unlockWithBiometrics()
                } else {
                    focused = true
                }
            }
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
                focused = true
            }
            working = false
        }
    }
}
