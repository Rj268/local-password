import LocalPasswordKit
import SwiftUI

struct EntryDetailView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var name: String
    @State private var showPassword = false
    @State private var editing = false
    @State private var confirmDelete = false
    @State private var copied: String?
    @State private var error: String?
    @State private var passkeyToDelete: PasskeyChoice?
    @State private var restoreIndex: Int?

    /// A passkey picked for Delete: its credential and how it is shown.
    struct PasskeyChoice: Identifiable {
        let id: String
        let label: String
    }

    init(name: String) {
        _name = State(initialValue: name)
    }

    var body: some View {
        Group {
            if let item = model.item(named: name) {
                details(item)
            } else {
                ContentUnavailableView("Login gone", systemImage: "key.slash")
            }
        }
        .navigationBarTitleDisplayMode(.inline)
        .alert("Not saved", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(error ?? "")
        }
    }

    private func details(_ item: SavedPassword) -> some View {
        Form {
            if RecoveryWords.isRecoveryWords(item) {
                RecoveryWordsSection(item: item, copy: copy)
            }
            if !item.username.isEmpty && !RecoveryWords.isRecoveryWords(item) {
                Section("Username") {
                    copyRow(item.username, label: "Copy username")
                }
            }
            if !RecoveryWords.isRecoveryWords(item) {
            Section("Password") {
                if item.password.isEmpty {
                    Text("No password. This login signs in with a passkey.").foregroundStyle(.secondary)
                } else {
                    HStack {
                        Text(showPassword ? item.password : String(repeating: "•", count: 12))
                            .font(.body.monospaced())
                            .textSelection(.enabled)
                            .lineLimit(showPassword ? nil : 1)
                        Spacer()
                        Button {
                            showPassword.toggle()
                        } label: {
                            Image(systemName: showPassword ? "eye.slash" : "eye")
                        }
                        .buttonStyle(.borderless)
                        .accessibilityLabel(showPassword ? "Hide password" : "Show password")
                    }
                    Button("Copy password") { copy(item.password) }
                        .accessibilityIdentifier("copyPassword")
                    let bits = Generator.passwordStrengthBits(item.password)
                    Text("Password strength: \(Generator.tier(bits).title), about \(Int(bits.rounded())) bits")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            }
            if !Totp.text(item).trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                Section("One-time code") {
                    if let config = Totp.of(item) {
                        TimelineView(.periodic(from: .now, by: 1)) { context in
                            let now = Totp.code(config, at: Int64(context.date.timeIntervalSince1970))
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(Totp.grouped(now.code))
                                        .font(.title2.monospacedDigit().bold())
                                        .accessibilityIdentifier("oneTimeCode")
                                    Text("Changes in \(now.secondsLeft) seconds")
                                        .font(.footnote)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button {
                                    copy(Totp.code(config).code)
                                } label: {
                                    Image(systemName: "doc.on.doc")
                                }
                                .buttonStyle(.borderless)
                                .accessibilityLabel("Copy one-time code")
                            }
                        }
                    } else {
                        Text("The two-factor key could not be read. Use Edit to fix or clear it.")
                            .foregroundStyle(.secondary)
                    }
                }
            }
            if !item.url.isEmpty {
                Section("Website") {
                    copyRow(item.url, label: "Copy website")
                }
            }
            let passkeys = Passkeys.passkeys(in: item.extras)
            if !passkeys.isEmpty {
                Section {
                    ForEach(passkeys.indices, id: \.self) { index in
                        let passkey = passkeys[index]
                        let label = String(localized: "Passkey: \(passkey["user_name"]?.stringValue ?? "") on \(passkey["rp_id"]?.stringValue ?? "")")
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(label)
                                if let created = passkey["created"]?.stringValue, !created.isEmpty {
                                    Text("Created \(String(created.prefix(10)))").font(.footnote).foregroundStyle(.secondary)
                                }
                                if let used = passkey["last_used"]?.stringValue, !used.isEmpty {
                                    Text("Last used \(String(used.prefix(10)))").font(.footnote).foregroundStyle(.secondary)
                                }
                            }
                            Spacer()
                            if !model.isReadOnly, let credential = passkey["credential_id"]?.stringValue {
                                Button(role: .destructive) {
                                    passkeyToDelete = PasskeyChoice(id: credential, label: label)
                                } label: {
                                    Image(systemName: "trash")
                                }
                                .buttonStyle(.borderless)
                                .accessibilityLabel("Delete passkey")
                            }
                        }
                    }
                } header: {
                    Text("Passkeys")
                } footer: {
                    Text("Sign in with a passkey through AutoFill: choose Local Password when Safari or an app asks for a passkey.")
                }
            }
            if !item.notes.isEmpty {
                Section("Notes") {
                    Text(item.notes).textSelection(.enabled)
                }
            }
            if !item.history.isEmpty {
                Section("Previous passwords") {
                    ForEach(item.history.indices, id: \.self) { index in
                        let revision = item.history[index]
                        HStack {
                            Text(String(repeating: "•", count: 8)).font(.body.monospaced())
                            Spacer()
                            Text(String(revision.replacedAt.prefix(10))).font(.footnote).foregroundStyle(.secondary)
                            Button("Copy") { copy(revision.password) }
                                .buttonStyle(.borderless)
                            if !model.isReadOnly {
                                Button("Use again") { restoreIndex = index }
                                    .buttonStyle(.borderless)
                            }
                        }
                    }
                }
            }
            if let copied {
                Section {
                    Text(copied).font(.footnote).foregroundStyle(.secondary)
                }
            }
        }
        .navigationTitle(item.name)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button {
                    do { try model.toggleFavorite(name: item.name) } catch { self.error = error.displayText }
                } label: {
                    Label(item.favorite ? "Remove from favorites" : "Add to favorites",
                          systemImage: item.favorite ? "star.fill" : "star")
                }
                .disabled(model.isReadOnly)
                Menu {
                    Button {
                        editing = true
                    } label: {
                        Label("Edit", systemImage: "pencil")
                    }
                    if !Passkeys.isPasskeyOnly(item) && !RecoveryWords.isRecoveryWords(item) {
                        Button {
                            do { name = try model.duplicate(name: item.name) } catch { self.error = error.displayText }
                        } label: {
                            Label("Duplicate", systemImage: "plus.square.on.square")
                        }
                    }
                    Button(role: .destructive) {
                        confirmDelete = true
                    } label: {
                        Label("Delete", systemImage: "trash")
                    }
                } label: {
                    Label("More", systemImage: "ellipsis.circle")
                }
                .disabled(model.isReadOnly)
            }
        }
        .sheet(isPresented: $editing) {
            if RecoveryWords.isRecoveryWords(item) {
                RecoveryWordsEditView(original: item) { name = $0 }
            } else {
                EntryEditView(original: item) { name = $0 }
            }
        }
        .confirmationDialog("Delete this login?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete \(item.name)", role: .destructive) {
                do {
                    try model.delete(name: item.name)
                    dismiss()
                } catch {
                    self.error = error.displayText
                }
            }
        } message: {
            Text(Passkeys.hasPasskeys(item.extras)
                ? "Its passkey goes too. Remove the passkey in the website's account settings as well."
                : "It is removed from this iPhone's vault. This cannot be undone.")
        }
        .confirmationDialog("Delete this passkey?", isPresented: Binding(
            get: { passkeyToDelete != nil }, set: { if !$0 { passkeyToDelete = nil } }
        ), titleVisibility: .visible, presenting: passkeyToDelete) { choice in
            Button("Delete passkey", role: .destructive) {
                let removesLogin = item.password.isEmpty && Passkeys.passkeys(in: item.extras).count == 1
                do {
                    try model.deletePasskey(loginName: item.name, credentialId: choice.id)
                    if removesLogin { dismiss() }
                } catch {
                    self.error = error.displayText
                }
            }
        } message: { choice in
            Text(item.password.isEmpty && Passkeys.passkeys(in: item.extras).count == 1
                ? "\(choice.label). This login has no password, so the whole login is deleted. Remove the passkey in the website's account settings as well."
                : "\(choice.label). It is deleted on your other devices too when they sync. Remove the passkey in the website's account settings as well.")
        }
        .confirmationDialog("Use this previous password again?", isPresented: Binding(
            get: { restoreIndex != nil }, set: { if !$0 { restoreIndex = nil } }
        ), titleVisibility: .visible, presenting: restoreIndex) { index in
            Button("Use again") {
                do { try model.restorePassword(name: item.name, index: index) } catch { self.error = error.displayText }
            }
        } message: { _ in
            Text("The current password moves to Previous passwords. Change it on the website too.")
        }
    }

    private func copyRow(_ value: String, label: LocalizedStringKey) -> some View {
        HStack {
            Text(value).textSelection(.enabled)
            Spacer()
            Button {
                copy(value)
            } label: {
                Image(systemName: "doc.on.doc")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel(label)
        }
    }

    private func copy(_ value: String) {
        model.copy(value)
        let seconds = model.clipboardSeconds
        copied = seconds > 0
            ? String(localized: "Copied. It is cleared from the clipboard after \(seconds) seconds.")
            : String(localized: "Copied.")
    }
}
