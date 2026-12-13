import AuthenticationServices
import LocalPasswordKit
import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var exporting = false
    @State private var document: VaultDocument?
    @State private var importing = false
    @State private var fileToOpen: PickedFile?
    @State private var message: String?
    @State private var choosingFolder = false
    @State private var askingOtherPassphrase = false
    @State private var sending = false
    @State private var receiving = false

    var body: some View {
        @Bindable var model = model
        NavigationStack {
            Form {
                Section {
                    if let name = BiometricKey.name {
                        Toggle("Unlock with \(name)", isOn: Binding(
                            get: { model.biometricsEnabled },
                            set: { on in Task { await model.setBiometrics(on) } }
                        ))
                        .disabled(model.isReadOnly)
                    }
                    Picker("Lock after leaving the app", selection: $model.autoLockSeconds) {
                        ForEach(AppModel.autoLockChoices, id: \.self) { seconds in
                            Text(lockLabel(seconds)).tag(seconds)
                        }
                    }
                } header: {
                    Text("Unlock and lock")
                } footer: {
                    MessageText(text: model.notice, isError: false)
                }
                Section {
                    Picker("Clear copied text after", selection: $model.clipboardSeconds) {
                        ForEach(Clipboard.choices, id: \.self) { seconds in
                            Text(clipboardLabel(seconds)).tag(seconds)
                        }
                    }
                } header: {
                    Text("Clipboard")
                } footer: {
                    Text("Copied passwords stay on this iPhone and are not shared with your other devices.")
                }
                Section {
                    if model.syncOn {
                        LabeledContent("Folder", value: model.syncFolderName)
                        Button("Sync now") { model.syncNow() }
                            .accessibilityIdentifier("syncNow")
                        if model.syncOtherPassphrase {
                            Button("Use the other device's passphrase") { askingOtherPassphrase = true }
                        }
                    }
                    Button(chooseFolderLabel) { choosingFolder = true }
                        .disabled(model.isReadOnly)
                        .fileImporter(isPresented: $choosingFolder, allowedContentTypes: [.folder]) { result in
                            if case .success(let url) = result { model.chooseSyncFolder(url) }
                        }
                    if model.syncOn {
                        Button("Turn off sync", role: .destructive) { model.turnOffSync() }
                    }
                } header: {
                    Text("Sync folder")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Keeps your devices in step through a folder in Files that iCloud Drive, Syncthing or a similar app shares. Each device writes its own encrypted file there. The passphrase never leaves this iPhone.")
                        MessageText(text: model.syncStatus, isError: false)
                    }
                }
                Section {
                    Button("Export the vault file") {
                        do {
                            document = try model.exportDocument()
                            exporting = true
                        } catch {
                            message = error.displayText
                        }
                    }
                    Button("Open a different vault file") { importing = true }
                } header: {
                    Text("Vault file")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("The exported file stays encrypted. Keep a copy somewhere safe: this app leaves the vault out of iCloud and computer backups.")
                        MessageText(text: message, isError: false)
                    }
                }
                Section {
                    Button("Open AutoFill settings") {
                        Task { try? await ASSettingsHelper.openCredentialProviderAppSettings() }
                    }
                } header: {
                    Text("AutoFill")
                } footer: {
                    Text("Turn on Local Password in the iPhone's AutoFill settings to fill passwords and two-step codes in Safari and other apps. Then tap the key above the keyboard and choose Local Password.")
                }
                Section {
                    Button("Send vault") { sending = true }
                    Button("Receive vault") { receiving = true }
                } header: {
                    Text("Wi-Fi transfer")
                } footer: {
                    Text("Copies the encrypted vault to or from another device on the same Wi-Fi, using a 6-digit pairing code. The passphrase is never sent.")
                }
                Section("About") {
                    LabeledContent("Version", value: appVersion)
                    Text("Local Password has no account and no server. It does not send your logins anywhere.")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                    Link("Source code and help", destination: URL(string: "https://localpassword.org/")!)
                }
                Section {
                    Button("Lock now") {
                        dismiss()
                        model.lock()
                    }
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
            .fileExporter(isPresented: $exporting, document: document, contentType: .localPasswordVault,
                          defaultFilename: "Local Password.vault") { result in
                if case .success = result { message = String(localized: "Exported the vault file.") }
            }
            .fileImporter(isPresented: $importing, allowedContentTypes: [.localPasswordVault, .data]) { result in
                if case .success(let url) = result { fileToOpen = PickedFile(url: url) }
            }
            .sheet(item: $fileToOpen) { picked in
                OpenVaultFileView(url: picked.url, replacing: true)
            }
            .sheet(isPresented: $askingOtherPassphrase) {
                OtherDevicePassphraseView()
            }
            .sheet(isPresented: $sending) {
                SendVaultView()
            }
            .sheet(isPresented: $receiving) {
                ReceiveVaultView(replacing: true)
            }
        }
    }

    private func clipboardLabel(_ seconds: Int) -> LocalizedStringKey {
        seconds == 0 ? "Never" : "\(seconds) seconds"
    }

    private var chooseFolderLabel: LocalizedStringKey {
        model.syncOn ? "Choose a different folder" : "Choose sync folder"
    }

    private var appVersion: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
    }

    private func lockLabel(_ seconds: Int) -> LocalizedStringKey {
        switch seconds {
        case 0: return "Immediately"
        case 60: return "After 1 minute"
        default: return "After \(seconds / 60) minutes"
        }
    }
}
