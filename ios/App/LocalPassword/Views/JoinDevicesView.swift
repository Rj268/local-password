import LocalPasswordKit
import SwiftUI

/// For an iPhone with no vault: pick the sync folder the other devices use and type their
/// passphrase or recovery key. The files in the folder are opened here; nothing is sent anywhere.
struct JoinDevicesView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var folder: URL?
    @State private var choosingFolder = false
    @State private var secret = ""
    @State private var working = false
    @State private var checking = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("Already use Local Password on another device that syncs through a folder in iCloud Drive, Syncthing or a similar app? Get the same vault here, with the same passphrase and recovery key.")
                        .foregroundStyle(.secondary)
                }
                Section {
                    Button {
                        choosingFolder = true
                    } label: {
                        Text(folder == nil ? "Choose sync folder" : "Choose a different folder")
                    }
                    .disabled(checking || working)
                    .accessibilityIdentifier("chooseJoinFolder")
                    if checking {
                        ProgressView()
                    } else if let folder {
                        Text(folder.lastPathComponent).font(.headline)
                    }
                } header: {
                    Text("Sync folder")
                }
                Section {
                    SecureField("Passphrase or recovery key", text: $secret)
                        .textContentType(.password)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .submitLabel(.go)
                        .onSubmit(join)
                } footer: {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Enter the passphrase or recovery key your other devices use. It is checked on this iPhone and not sent anywhere.")
                        MessageText(text: error)
                    }
                }
            }
            .fileImporter(isPresented: $choosingFolder, allowedContentTypes: [.folder]) { result in
                if case .success(let url) = result { check(url) }
            }
            .navigationTitle("Join my other devices")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if working {
                        ProgressView()
                    } else {
                        Button("Join", action: join).disabled(folder == nil || secret.isEmpty)
                    }
                }
            }
            .interactiveDismissDisabled(working)
        }
    }

    /// Looks for another device's file before the passphrase is typed, so an empty or wrong folder
    /// is reported straight away.
    private func check(_ url: URL) {
        folder = nil
        error = nil
        checking = true
        Task {
            let (available, found) = await Task.detached(priority: .userInitiated) {
                let scoped = url.startAccessingSecurityScopedResource()
                defer { if scoped { url.stopAccessingSecurityScopedResource() } }
                let store = CoordinatedSyncStore(folder: url)
                return (store.available, FolderSync.hasDeviceFiles(store: store))
            }.value
            if found {
                folder = url
            } else {
                error = VaultError.invalid(available
                    ? "No other device has synced to this folder yet."
                    : "The sync folder is missing. Check that the sync app is running, or choose the folder again."
                ).displayText
            }
            checking = false
        }
    }

    private func join() {
        guard let folder, !secret.isEmpty, !working else { return }
        working = true
        error = nil
        Task {
            do {
                try await model.joinDevices(folder: folder, secret: secret)
                dismiss()
            } catch {
                self.error = error.displayText
            }
            working = false
        }
    }
}
