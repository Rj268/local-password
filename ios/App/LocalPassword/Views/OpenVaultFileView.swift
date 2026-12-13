import SwiftUI

/// Asks for the passphrase or recovery key of a vault file, then makes it this iPhone's vault.
struct OpenVaultFileView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let url: URL
    var replacing = false
    @State private var secret = ""
    @State private var working = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(url.lastPathComponent).font(.headline)
                    if replacing {
                        Text("This replaces the vault on this iPhone. Export it first if you want to keep a copy.")
                            .foregroundStyle(.secondary)
                    }
                }
                Section {
                    SecureField("Passphrase or recovery key", text: $secret)
                        .textContentType(.password)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .submitLabel(.go)
                        .onSubmit(open)
                } footer: {
                    MessageText(text: error)
                }
            }
            .navigationTitle("Open vault file")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if working {
                        ProgressView()
                    } else {
                        Button("Open", action: open).disabled(secret.isEmpty)
                    }
                }
            }
            .interactiveDismissDisabled(working)
        }
        .onDisappear(perform: removeInboxCopy)
    }

    /// iOS copies a file sent to the app into Documents/Inbox. That copy is not needed once
    /// the vault is opened, or the sheet is closed.
    private func removeInboxCopy() {
        guard url.isFileURL, url.deletingLastPathComponent().lastPathComponent == "Inbox",
              url.path.hasPrefix(URL.documentsDirectory.path) else { return }
        try? FileManager.default.removeItem(at: url)
    }

    private func open() {
        guard !secret.isEmpty, !working else { return }
        working = true
        error = nil
        Task {
            do {
                try await model.importVault(from: url, secret: secret)
                dismiss()
            } catch {
                self.error = error.displayText
            }
            working = false
        }
    }
}
