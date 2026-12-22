import LocalPasswordKit
import SwiftUI

/// Settings, Danger zone: says what is erased, offers an export, and deletes the vault only
/// after the word is typed.
struct DeleteVaultView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var typed = ""
    @State private var working = false
    @State private var exportNote: String?
    @State private var exporting = false
    @State private var document: VaultDocument?

    private var word: String { String(localized: "DELETE") }

    private var confirmed: Bool {
        typed.trimmingCharacters(in: .whitespaces).compare(word, options: .caseInsensitive) == .orderedSame
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("Every login, passkey, note and recovery word in it is erased from this iPhone, with all its automatic backups. Nobody can bring them back, including us.")
                        .foregroundStyle(.red)
                } header: {
                    Text("Delete this vault for good?")
                }
                Section {
                    Text("You have exported a copy of the vault, if you may want these logins again.")
                    Text("You can reach the passphrase or the written recovery key for that copy. Without one of them it cannot be opened.")
                    Button("Export a copy first") {
                        do {
                            document = try model.exportDocument()
                            exporting = true
                        } catch {
                            exportNote = error.displayText
                        }
                    }
                } header: {
                    Text("Before you go on, check that")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        MessageText(text: exportNote, isError: false)
                        Text("Files you exported, copies in a sync folder and your other devices are not touched.")
                    }
                }
                Section {
                    TextField(text: $typed, prompt: Text(verbatim: word)) {
                        Text("Type \(word) to confirm")
                    }
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.characters)
                    .accessibilityIdentifier("deleteWord")
                    Button("Delete vault", role: .destructive, action: delete)
                        .disabled(!confirmed || working)
                        .accessibilityIdentifier("confirmDeleteVault")
                } header: {
                    Text("Type \(word) to confirm")
                }
            }
            .navigationTitle("Delete vault")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
            }
            .interactiveDismissDisabled(working)
            .fileExporter(isPresented: $exporting, document: document, contentType: .localPasswordVault,
                          defaultFilename: "Local Password.vault") { result in
                if case .success = result {
                    model.recordCopy()
                    exportNote = String(localized: "Exported the vault file.")
                }
            }
        }
    }

    private func delete() {
        guard confirmed, !working else { return }
        working = true
        Task {
            // Shows the welcome screen, or the locked one with a message when a file stayed.
            await model.deleteVault()
            dismiss()
        }
    }
}
