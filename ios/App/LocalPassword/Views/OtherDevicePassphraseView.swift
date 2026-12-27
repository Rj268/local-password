import LocalPasswordKit
import SwiftUI

/// When another device in the sync folder uses a different passphrase: checks that passphrase
/// against that device's file, then, after asking, switches this iPhone's vault to it.
struct OtherDevicePassphraseView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var secret = ""
    @State private var working = false
    @State private var error: String?
    @State private var found: OpenVault?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    SecureField("Passphrase or recovery key", text: $secret)
                        .textContentType(.password)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .submitLabel(.go)
                        .onSubmit(check)
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Enter the passphrase or recovery key that the other device uses. It is checked here and not sent anywhere.")
                        MessageText(text: error)
                    }
                }
            }
            .navigationTitle("Other device's passphrase")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if working {
                        ProgressView()
                    } else {
                        Button("Continue", action: check).disabled(secret.isEmpty)
                    }
                }
            }
            .interactiveDismissDisabled(working)
            .alert("Use the other device's passphrase on this iPhone?", isPresented: Binding(
                get: { found != nil }, set: { if !$0 { found = nil } }
            )) {
                Button("Cancel", role: .cancel) { found = nil }
                Button("Use it") { switchKeys() }
            } message: {
                Text("Your passwords here are kept and merged with that device's. Afterwards this vault opens only with the other device's passphrase or its recovery key, not the current ones. The current vault is copied to Backups first. Backups made until now still open with the current passphrase. Face ID unlock turns off until you turn it on again.")
            }
        }
    }

    private func check() {
        guard !secret.isEmpty, !working else { return }
        working = true
        error = nil
        Task {
            let other = await model.otherDeviceVault(secret: secret)
            working = false
            if let other {
                found = other
            } else {
                error = String(localized: "That passphrase or recovery key did not open any other device's file in the sync folder.")
            }
        }
    }

    private func switchKeys() {
        guard let other = found else { return }
        found = nil
        working = true
        Task {
            do {
                try await model.useOtherDevicePassphrase(other)
                dismiss()
            } catch {
                self.error = error.displayText
            }
            working = false
        }
    }
}
