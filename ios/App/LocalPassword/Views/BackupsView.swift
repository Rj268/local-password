import LocalPasswordKit
import SwiftUI

/// The copies VaultBackups keeps, newest first, with Restore. A copy made with another
/// passphrase asks for that passphrase or its recovery key.
struct BackupsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var backups = VaultBackups.list()
    @State private var chosen: VaultBackups.Backup?
    @State private var secret = ""
    @State private var needsSecret = false
    @State private var working = false
    @State private var error: String?

    var body: some View {
        Form {
            Section {
                if backups.isEmpty {
                    Text("No backups yet. One is made each day before your first change, and before each import or restore.")
                        .foregroundStyle(.secondary)
                }
                ForEach(backups) { backup in
                    Button {
                        chosen = backup
                        secret = ""
                        error = nil
                        needsSecret = !model.backupOpensNow(backup)
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(backup.date.formatted(date: .abbreviated, time: .shortened))
                                .foregroundStyle(.primary)
                            Text(reason(backup.tag)).font(.subheadline).foregroundStyle(.secondary)
                        }
                    }
                }
            } footer: {
                Text("Backups stay encrypted on this iPhone. Ten daily copies and ten others are kept.")
            }
        }
        .navigationTitle("Backups")
        .navigationBarTitleDisplayMode(.inline)
        .coveredSheet(item: $chosen) { backup in
            NavigationStack {
                Form {
                    Section {
                        Text("Restore the backup from \(backup.date.formatted(date: .abbreviated, time: .shortened))? The vault as it is now is backed up first, so you can go back.")
                    }
                    if needsSecret {
                        Section {
                            SecureField("Passphrase or recovery key", text: $secret)
                                .textContentType(.password)
                                .autocorrectionDisabled()
                                .textInputAutocapitalization(.never)
                        } header: {
                            Text("This backup was made with another passphrase")
                        }
                    }
                    Section {
                        MessageText(text: error)
                    }
                }
                .navigationTitle("Restore backup")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Cancel") { chosen = nil }
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        if working {
                            ProgressView()
                        } else {
                            Button("Restore") { restore(backup) }
                                .disabled(needsSecret && secret.isEmpty)
                        }
                    }
                }
                .interactiveDismissDisabled(working)
            }
            .presentationDetents([.medium, .large])
        }
    }

    private func restore(_ backup: VaultBackups.Backup) {
        working = true
        error = nil
        Task {
            do {
                try await model.restoreBackup(backup, secret: needsSecret ? secret : nil)
                model.notice = String(localized: "Backup restored.")
                chosen = nil
                dismiss()
            } catch {
                self.error = error.displayText
            }
            backups = VaultBackups.list()
            working = false
        }
    }

    private func reason(_ tag: String) -> LocalizedStringKey {
        switch tag {
        case VaultBackups.Tag.auto.rawValue: return "Daily copy"
        case VaultBackups.Tag.beforeImport.rawValue: return "Before opening another vault file"
        case VaultBackups.Tag.beforeMerge.rawValue: return "Before adding logins from a vault file"
        case VaultBackups.Tag.beforeCsvImport.rawValue: return "Before a CSV import"
        case VaultBackups.Tag.beforeAppImport.rawValue: return "Before adding logins from another app"
        case VaultBackups.Tag.beforeRestore.rawValue: return "Before restoring a backup"
        default: return "Backup"
        }
    }
}

/// What an import did, in one message: added, combined, renamed and skipped rows.
enum ImportSummary {
    static func text(_ report: MergeReport, skipped: [SkippedRow] = []) -> String {
        var parts = [String(localized: "Added \(report.added). Combined \(report.matched) with logins already here.")]
        if !report.renamed.isEmpty {
            let names = report.renamed.map { "\($0.0) → \($0.1)" }.joined(separator: ", ")
            parts.append(String(localized: "Renamed because the name was taken: \(names)."))
        }
        if !skipped.isEmpty {
            let rows = skipped.map { row -> String in
                switch row.reason {
                case SkippedRow.noPassword: return String(localized: "row \(row.row) (no password)")
                case SkippedRow.multilinePassword: return String(localized: "row \(row.row) (password on more than one line)")
                default: return String(localized: "row \(row.row) (\(KitText.translate(row.detail)))")
                }
            }.joined(separator: ", ")
            parts.append(String(localized: "Skipped: \(rows)."))
        }
        return parts.joined(separator: " ")
    }
}
