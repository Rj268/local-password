import AuthenticationServices
import LocalPasswordKit
import SwiftUI

/// Get set up and Security checkup, as on the computer and Android: what to do next, and the
/// password health counts, worked out on this iPhone. Only the breach check goes online, and
/// only after the person confirms.
struct CheckupView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    /// In the tab bar there is nothing to close, so no Done button.
    var inTab = false
    @State private var autoFillOn = false
    @State private var confirmBreachCheck = false
    @State private var exporting = false
    @State private var document: VaultDocument?

    static let copyReminderDays = 30

    var body: some View {
        let summary = model.health.summary
        Form {
            Section {
                step(done: !model.isReadOnly, title: "Keep your recovery key safe",
                     detail: Text("The eight words you wrote down open the vault if you forget the passphrase. Keep them away from this iPhone."))
                let age = model.copyAgeDays
                step(done: model.syncOn || (age.map { $0 <= Self.copyReminderDays } ?? false),
                     title: "Keep a copy off this iPhone",
                     detail: Text(verbatim: copyDetail(age)))
                if !model.syncOn {
                    Button("Export the vault file") {
                        if let made = try? model.exportDocument() {
                            document = made
                            exporting = true
                        }
                    }
                }
                step(done: autoFillOn, title: "Turn on AutoFill",
                     detail: Text("Fill passwords, two-step codes and passkeys in Safari and other apps."))
                if !autoFillOn {
                    Button("Turn on AutoFill") {
                        Task {
                            autoFillOn = await AutoFillSetting.turnOn()
                            if autoFillOn { model.resendSystemList() }
                        }
                    }
                }
            } header: {
                Text("Get set up")
            }
            Section {
                review(.all, "Need a look", summary.attention)
                review(.weak, "Weak", summary.weak)
                review(.reused, "Reused", summary.reused)
                review(.older, "Not changed in 6 months", summary.older)
                if !model.breachCounts.isEmpty {
                    review(.breached, "Found in breaches", summary.breached)
                }
            } header: {
                Text("Password health")
            } footer: {
                Text("Worked out on this iPhone. Archived logins and recovery words are left out. Weak means easy to guess; it does not mean the password has leaked.")
            }
            Section {
                let counts = passkeyCounts
                LabeledContent("Saved passkeys") {
                    Text(verbatim: "\(counts.passkeys)").monospacedDigit()
                }
                LabeledContent("Logins with a passkey") {
                    Text(verbatim: "\(counts.logins)").monospacedDigit()
                }
            } header: {
                Text("Passkeys")
            }
            Section {
                if model.breachRunning {
                    HStack {
                        ProgressView()
                        Text("Checking…").padding(.leading, 8)
                    }
                } else {
                    Button("Check breaches") { confirmBreachCheck = true }
                        .disabled(model.items.isEmpty)
                }
            } header: {
                Text("Breach check")
            } footer: {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Optional. Asks Have I Been Pwned whether your passwords appear in known leaks.")
                    MessageText(text: model.breachMessage, isError: false)
                }
            }
        }
        .navigationTitle("Security checkup")
        .navigationBarTitleDisplayMode(.inline)
        .navigationDestination(for: HealthReview.self) { kind in
            HealthListView(review: kind)
        }
        .toolbar {
            if !inTab {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        .task {
            autoFillOn = await AutoFillSetting.isOn()
        }
        .onChange(of: scenePhase) { _, phase in
            // Back from the Settings app, where it may have been turned on.
            if phase == .active { Task { autoFillOn = await AutoFillSetting.isOn() } }
        }
        .confirmationDialog("Check your passwords against known breaches?", isPresented: $confirmBreachCheck,
                            titleVisibility: .visible) {
            Button("Check breaches") { Task { await model.checkBreaches() } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This asks Have I Been Pwned whether a password appears in known leaks. Only the first five characters of a SHA-1 hash leave this iPhone, never the password, the full hash, or your vault. Results stay until you lock or check again.")
        }
        .fileExporter(isPresented: $exporting, document: document, contentType: .localPasswordVault,
                      defaultFilename: "Local Password.vault") { result in
            if case .success = result { model.recordCopy() }
        }
    }

    private func copyDetail(_ age: Int?) -> String {
        if model.syncOn { return String(localized: "The sync folder keeps a copy on your other devices.") }
        guard let age else {
            return String(localized: "This iPhone leaves the vault out of iCloud backups. Export it, or choose a sync folder.")
        }
        if age > Self.copyReminderDays {
            return String(localized: "Your last copy is \(age) days old. Export the vault again so it has your recent changes.")
        }
        return String(localized: "Last copy: \(model.lastCopy).")
    }

    private func step(done: Bool, title: LocalizedStringKey, detail: Text) -> some View {
        Label {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                detail.font(.footnote).foregroundStyle(.secondary)
            }
        } icon: {
            Image(systemName: done ? "checkmark.circle.fill" : "circle")
                .foregroundStyle(done ? Color.accentColor : .secondary)
        }
        .accessibilityElement(children: .combine)
        .accessibilityValue(done ? Text("Done") : Text("To do"))
    }

    /// Passkeys and the logins holding them, leaving archived logins out.
    private var passkeyCounts: (passkeys: Int, logins: Int) {
        let found = model.items.filter { !$0.archived }.map { Passkeys.passkeys(in: $0.extras).count }.filter { $0 > 0 }
        return (found.reduce(0, +), found.count)
    }

    private func review(_ kind: HealthReview, _ title: LocalizedStringKey, _ count: Int) -> some View {
        NavigationLink(value: kind) {
            LabeledContent {
                Text(verbatim: "\(count)").monospacedDigit()
            } label: {
                Text(title)
            }
        }
        .disabled(count == 0)
    }
}

/// The logins one health review matches, with why each is listed.
struct HealthListView: View {
    @Environment(AppModel.self) private var model
    let review: HealthReview

    var body: some View {
        let health = model.health
        let matching = model.items.filter { !$0.archived && health.matches($0, review) }
        List(matching, id: \.name) { item in
            NavigationLink(value: item.name) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.name)
                    Text(reasons(item, health)).font(.footnote).foregroundStyle(.secondary)
                }
            }
        }
        .overlay {
            if matching.isEmpty { ContentUnavailableView("Nothing to review", systemImage: "checkmark.shield") }
        }
        .navigationDestination(for: String.self) { name in EntryDetailView(name: name) }
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
    }

    private var title: LocalizedStringKey {
        switch review {
        case .all: return "Need a look"
        case .weak: return "Weak"
        case .reused: return "Reused"
        case .older: return "Not changed in 6 months"
        case .breached: return "Found in breaches"
        }
    }

    private func reasons(_ item: SavedPassword, _ health: Health) -> String {
        var parts: [String] = []
        if health.isWeak(item) { parts.append(String(localized: "Weak password.")) }
        let others = health.reusedWith(item)
        if !others.isEmpty {
            parts.append(String(localized: "Same password as \(others.joined(separator: ", ")).", comment: "A list of login names"))
        }
        if health.isOlder(item) {
            parts.append(String(localized: "Not changed since \(String((item.modified.isEmpty ? item.created : item.modified).prefix(10))).",
                                comment: "A date"))
        }
        if health.isBreached(item) { parts.append(String(localized: "Found in a known breach.")) }
        return parts.joined(separator: " ")
    }
}
