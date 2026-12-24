import AuthenticationServices
import LocalPasswordKit
import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    /// In the tab bar there is nothing to close, so no Done button.
    var inTab = false
    @State private var exporting = false
    @State private var document: VaultDocument?
    @State private var importing = false
    @State private var fileToOpen: PickedFile?
    @State private var message: String?
    @State private var choosingFolder = false
    @State private var askingOtherPassphrase = false
    @State private var sending = false
    @State private var addingDevice = false
    @State private var receiving = false
    @State private var changingPassphrase = false
    @State private var choosingMergeFile = false
    @State private var fileToMerge: PickedFile?
    @State private var choosingCsv = false
    @State private var confirmCsvExport = false
    @State private var csvDocument: CsvDocument?
    @State private var exportingCsv = false
    @State private var importMessage: String?
    @State private var confirmAppExport = false
    @State private var sendingToApp = false
    @State private var turnOffSecret = ""
    @State private var deleting = false
    @State private var supportCopied = false
    @State private var diagnosticsFile: DiagnosticsDocument?
    @State private var exportingDiagnostics = false
    @State private var diagnosticsMessage: String?
    @AppStorage(Appearance.key) private var appearance = Appearance.system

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
                Section("Appearance") {
                    Picker("Appearance", selection: $appearance) {
                        Text("Light").tag(Appearance.light)
                        Text("Dark").tag(Appearance.dark)
                        Text("System").tag(Appearance.system)
                    }
                    .pickerStyle(.segmented)
                    .accessibilityIdentifier("appearance")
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
                    Toggle("Sync over Wi-Fi", isOn: Binding(
                        get: { model.wifiSyncOn },
                        set: { on in model.setWifiSync(on) }
                    ))
                    .disabled(model.isReadOnly)
                    .accessibilityIdentifier("wifiSync")
                    Button("Add a device") { addingDevice = true }
                        .accessibilityIdentifier("addDevice")
                } header: {
                    Text("Sync over Wi-Fi")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        LearnMore(summary: Text("Keeps your devices in step on the same Wi-Fi. Nothing goes through the internet."),
                                  details: Text("Keeps this vault in step with your other devices on the same Wi-Fi while Local Password is open and unlocked. Only devices with this vault can connect. Nothing goes through the internet. Turn it on on each device."))
                        MessageText(text: model.wifiStatus, isError: false)
                    }
                }
                Section {
                    if model.wifiSyncOn {
                        Text("Sync over Wi-Fi is on. Choosing a sync folder turns it off: use one or the other.")
                            .font(.footnote)
                    }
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
                    NavigationLink("Manage devices") { DevicesView() }
                        .accessibilityIdentifier("openManageDevices")
                    if model.syncOn {
                        Button("Turn off sync", role: .destructive) { model.turnOffSync() }
                    }
                } header: {
                    Text("Sync folder")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        LearnMore(summary: Text("Keeps your devices in step through a folder another app shares. Each file is encrypted."),
                                  details: Text("Keeps your devices in step through a folder in Files that iCloud Drive, Syncthing or a similar app shares. Each device writes its own encrypted file there. The passphrase never leaves this iPhone."))
                        MessageText(text: model.syncStatus, isError: false)
                    }
                }
                Section {
                    Button("Change passphrase") { changingPassphrase = true }
                        .disabled(model.isReadOnly)
                    NavigationLink("Backups") { BackupsView() }
                } header: {
                    Text("Passphrase and backups")
                } footer: {
                    Text("Changing the passphrase also gives you a new recovery key.")
                }
                Section {
                    Button("Add logins from a vault file") { choosingMergeFile = true }
                        .disabled(model.isReadOnly)
                        .fileImporter(isPresented: $choosingMergeFile, allowedContentTypes: [.localPasswordVault, .data]) { result in
                            if case .success(let url) = result { fileToMerge = PickedFile(url: url) }
                        }
                    Button("Import a CSV file") { choosingCsv = true }
                        .disabled(model.isReadOnly)
                        .fileImporter(isPresented: $choosingCsv, allowedContentTypes: [.commaSeparatedText, .plainText]) { result in
                            guard case .success(let url) = result else { return }
                            do {
                                let (report, skipped) = try model.importCsv(from: url)
                                importMessage = ImportSummary.text(report, skipped: skipped)
                                    + " " + String(localized: "Delete the CSV file now: it is not encrypted.")
                            } catch {
                                importMessage = error.displayText
                            }
                        }
                    NavigationLink("How to export from another password manager") { ImportHelpView() }
                    Button("Export as CSV") { confirmCsvExport = true }
                        .disabled(model.items.isEmpty)
                        .fileExporter(isPresented: $exportingCsv, document: csvDocument, contentType: .commaSeparatedText,
                                      defaultFilename: "Local Password.csv") { result in
                            if case .success = result {
                                importMessage = String(localized: "Exported as CSV. Delete the file when you no longer need it.")
                            }
                            csvDocument = nil
                        }
                    if AppModel.canExchangeCredentials {
                        Button("Send to another app") { confirmAppExport = true }
                            .disabled(model.items.isEmpty || sendingToApp)
                    }
                } header: {
                    Text("Import and export")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        LearnMore(summary: Text("Bring logins in from another app, or move them out.")) {
                            Text("A CSV file from another password manager or browser adds its logins here. A CSV export is not encrypted: anyone with the file can read every password.")
                            if AppModel.canExchangeCredentials {
                                Text("Send to another app moves your logins and passkeys straight to another password manager on this iPhone. To bring logins here, choose Local Password when the other app exports them.")
                            }
                        }
                        MessageText(text: importMessage, isError: false)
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
                    Toggle("List my logins in Safari and other apps", isOn: $model.listInSystem)
                    Button("Open AutoFill settings") {
                        Task { if await AutoFillSetting.turnOn() { model.resendSystemList() } }
                    }
                } header: {
                    Text("AutoFill")
                } footer: {
                    LearnMore(summary: Text("Fills passwords, two-step codes and passkeys in Safari and other apps."),
                              details: Text("Turn on Local Password in the iPhone's AutoFill settings to fill passwords, two-step codes and passkeys in Safari and other apps. With the list on, iOS keeps each login's site and username, and each passkey's account name, so Safari can offer them by name. Passwords and passkey keys stay in your vault."))
                }
                Section {
                    Button("Send vault") { sending = true }
                    Button("Receive vault") { receiving = true }
                } header: {
                    Text("Wi-Fi transfer")
                } footer: {
                    Text("Copies the encrypted vault to or from another device on the same Wi-Fi, using a 6-digit pairing code. The passphrase is never sent.")
                }
                diagnosticsSection
                Section {
                    LabeledContent("Version", value: appVersion)
                    Button(supportCopied ? "Copied" : "Copy support info") {
                        model.copy(supportInfo)
                        supportCopied = true
                    }
                    Text("Local Password has no account and no server. It does not send your logins anywhere.")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                    Link("User guide", destination: URL(string: "https://github.com/Rj268/local-password/blob/main/USER_GUIDE.md")!)
                    Link("Source code and help", destination: URL(string: "https://localpassword.org/")!)
                    Link("Report a problem", destination: URL(string: "https://github.com/Rj268/local-password/issues/new/choose")!)
                    ShareLink(item: websiteAddress) {
                        Label("Tell a friend", systemImage: "square.and.arrow.up")
                    }
                    NavigationLink("Third-party licenses") { LicensesView() }
                } header: {
                    Text("About")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Links open in your browser. Tell a friend shares the website address only. The app sends nothing.")
                        Text("Passphrases use the EFF large wordlist (CC BY 3.0 US). The EFF does not endorse this project.")
                    }
                }
                Section {
                    Button("Lock now") {
                        dismiss()
                        model.lock()
                    }
                }
                Section {
                    Button("Delete vault", role: .destructive) { deleting = true }
                        .accessibilityIdentifier("openDeleteVault")
                } header: {
                    Text("Danger zone")
                } footer: {
                    Text("Delete the vault and its backups from this iPhone, and start again. This cannot be undone.")
                }
            }
            .navigationTitle("Settings")
            .alert("Turn off Face ID unlock", isPresented: $model.askPassphraseToTurnOffBiometrics) {
                SecureField("Passphrase or recovery key", text: $turnOffSecret)
                Button("Turn off", role: .destructive) {
                    let secret = turnOffSecret
                    turnOffSecret = ""
                    Task { await model.turnOffBiometrics(secret: secret) }
                }
                Button("Cancel", role: .cancel) {
                    turnOffSecret = ""
                    model.keepBiometrics()
                }
            } message: {
                Text("Enter your passphrase or recovery key to turn off Face ID unlock.")
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if !inTab {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done") { dismiss() }
                    }
                }
            }
            .fileExporter(isPresented: $exporting, document: document, contentType: .localPasswordVault,
                          defaultFilename: "Local Password.vault") { result in
                if case .success = result {
                    model.recordCopy()
                    message = String(localized: "Exported the vault file.")
                }
            }
            .fileImporter(isPresented: $importing, allowedContentTypes: [.localPasswordVault, .data]) { result in
                if case .success(let url) = result { fileToOpen = PickedFile(url: url) }
            }
            .coveredSheet(item: $fileToOpen) { picked in
                OpenVaultFileView(url: picked.url, replacing: true)
            }
            .coveredSheet(isPresented: $askingOtherPassphrase) {
                OtherDevicePassphraseView()
            }
            .coveredSheet(isPresented: $deleting) {
                DeleteVaultView()
            }
            .coveredSheet(isPresented: $sending) {
                SendVaultView()
            }
            .coveredSheet(isPresented: $addingDevice) {
                AddDeviceView()
            }
            .coveredSheet(isPresented: $receiving) {
                ReceiveVaultView(replacing: true)
            }
            .coveredSheet(isPresented: $changingPassphrase) {
                NavigationStack { CreateVaultView(changing: true) }
            }
            .coveredSheet(item: $fileToMerge) { picked in
                OpenVaultFileView(url: picked.url, onMerged: { report in
                    importMessage = ImportSummary.text(report)
                })
            }
            .confirmationDialog("Send every login and passkey to another app?", isPresented: $confirmAppExport,
                                titleVisibility: .visible) {
                Button("Choose the app") { sendToApp() }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("The app you choose gets every password, two-step code key and passkey in this vault. It goes straight to that app on this iPhone. Only send them to an app you trust.")
            }
            .confirmationDialog("Export every password unencrypted?", isPresented: $confirmCsvExport,
                                titleVisibility: .visible) {
                Button("Export CSV") { exportCsv(safe: false) }
                Button("Export CSV for a spreadsheet") { exportCsv(safe: true) }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("The CSV file is plain text. Anyone who opens it can read every password. The spreadsheet version stops formulas from running, but other password managers may keep the extra apostrophes.")
            }
        }
    }

    private var diagnosticsSection: some View {
        let diagnostics = Diagnostics.shared
        return Section {
            Toggle("Record crash diagnostics", isOn: Binding(
                get: { diagnostics.recordsCrashes }, set: { diagnostics.setRecordsCrashes($0) }
            ))
            if diagnostics.recordsCrashes {
                Text("Crashes recorded: \(diagnostics.crashCount)").foregroundStyle(.secondary)
            }
            Toggle("Keep an activity log", isOn: Binding(
                get: { diagnostics.logsActivity }, set: { diagnostics.setLogsActivity($0) }
            ))
            if diagnostics.logsActivity {
                Text("Events recorded: \(diagnostics.eventCount)").foregroundStyle(.secondary)
            }
            if diagnostics.recordsCrashes || diagnostics.logsActivity {
                Button("Export diagnostics") {
                    diagnosticsFile = DiagnosticsDocument(text: diagnostics.exportText())
                    exportingDiagnostics = true
                }
                .fileExporter(isPresented: $exportingDiagnostics, document: diagnosticsFile, contentType: .json,
                              defaultFilename: "Local Password diagnostics.json") { result in
                    diagnosticsMessage = switch result {
                    case .success: String(localized: "Diagnostics exported. Read the file before you share it.")
                    case .failure: String(localized: "Could not write the diagnostics file.")
                    }
                    diagnosticsFile = nil
                }
            }
        } header: {
            Text("Diagnostics")
        } footer: {
            VStack(alignment: .leading, spacing: 4) {
                LearnMore(summary: Text("Both are off unless you turn them on. Nothing is sent, and no vault contents are recorded.")) {
                    Text("Crash diagnostics record only where a crash happened in the app's code: the kind of crash, the app and iOS versions, and the positions in the code. Never the error text or passwords. iOS describes a crash the next time the app opens.")
                    Text("The activity log notes when each sync, import and vault transfer happened and how many logins it added, changed, removed, renamed or skipped. Never names, usernames, addresses or passwords.")
                    Text("Export them yourself to attach them to a bug report. Turning a switch off deletes what it recorded.")
                }
                MessageText(text: diagnosticsMessage, isError: false)
            }
        }
    }

    /// One line for a bug report: the app and iOS versions, nothing about this iPhone's owner.
    private var supportInfo: String {
        "Local Password \(appVersion) (\(UIDevice.current.systemName) \(UIDevice.current.systemVersion))"
    }

    private func sendToApp() {
        sendingToApp = true
        Task {
            defer { sendingToApp = false }
            guard await AppModel.confirmOwner(reason: String(localized: "Send your logins to another app")) else { return }
            do {
                let count = try await model.exportToApp()
                if count > 0 { importMessage = String(localized: "Sent \(count) logins to the other app.") }
            } catch let error as NSError where error.domain == ASAuthorizationErrorDomain
                && error.code == ASAuthorizationError.canceled.rawValue {
                // Closed Apple's sheet: nothing was sent.
            } catch is CancellationError {
            } catch {
                importMessage = String(localized: "The logins could not be sent. Try again.")
            }
        }
    }

    private func exportCsv(safe: Bool) {
        do {
            csvDocument = try model.exportCsv(spreadsheetSafe: safe)
            exportingCsv = true
        } catch {
            importMessage = error.displayText
        }
    }

    private func clipboardLabel(_ seconds: Int) -> LocalizedStringKey {
        seconds == 0 ? "Never" : "\(seconds) seconds"
    }

    private var chooseFolderLabel: LocalizedStringKey {
        model.syncOn ? "Choose a different folder" : "Choose sync folder"
    }

    /// The website address in the app's language. No tracking parameters.
    private var websiteAddress: URL {
        let spanish = Locale.current.language.languageCode?.identifier == "es"
        return URL(string: spanish ? "https://localpassword.org/es/" : "https://localpassword.org/")!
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

/// One short line, with the full explanation folded under Learn more, as on the computer and Android.
struct LearnMore<Details: View>: View {
    let summary: Text
    let details: () -> Details
    @State private var open = false

    init(summary: Text, @ViewBuilder details: @escaping () -> Details) {
        self.summary = summary
        self.details = details
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            summary
            if open { details() }
            Button {
                withAnimation { open.toggle() }
            } label: {
                if open { Text("Show less") } else { Text("Learn more") }
            }
            .font(.footnote)
        }
    }
}

extension LearnMore where Details == Text {
    init(summary: Text, details: Text) {
        self.init(summary: summary) { details }
    }
}
