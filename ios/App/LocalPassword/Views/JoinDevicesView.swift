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
                    .accessibilityIdentifier("chooseJoinFolder")
                    if let folder {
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
                if case .success(let url) = result {
                    folder = url
                    error = nil
                }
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
