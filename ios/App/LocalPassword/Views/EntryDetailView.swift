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
            if !RecoveryWords.isRecoveryWords(item) {
                // One group: username, password, website, category and dates, like the computer app.
                Section {
                    if !item.username.isEmpty {
                        field("Username") {
                            Text(item.username).textSelection(.enabled)
                        } trailing: {
                            copyButton(item.username, label: "Copy username")
                        }
                    }
                    field("Password") {
                        if item.password.isEmpty {
                            Group {
                                if SignIn.isCodeOnly(item) {
                                    Text("No password. This login only has a website code. Use Edit to add a password.")
                                } else {
                                    Text("No password. This login signs in with a passkey.")
                                }
                            }
                            .foregroundStyle(.secondary)
                        } else {
                            Text(showPassword ? item.password : String(repeating: "•", count: 12))
                                .font(.body.monospaced())
                                .textSelection(.enabled)
                                .lineLimit(showPassword ? nil : 1)
                            let bits = Generator.passwordStrengthBits(item.password)
                            Text("Password strength: \(Generator.tier(bits).title), about \(Int(bits.rounded())) bits")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    } trailing: {
                        if !item.password.isEmpty {
                            Button {
                                showPassword.toggle()
                            } label: {
                                Image(systemName: showPassword ? "eye.slash" : "eye")
                            }
                            .buttonStyle(.borderless)
                            .accessibilityLabel(showPassword ? "Hide password" : "Show password")
                        }
                    }
                    if !item.password.isEmpty {
                        Button("Copy password") { copy(item.password) }
                            .accessibilityIdentifier("copyPassword")
                    }
                    if !item.url.isEmpty {
                        field("Website") {
                            Text(item.url).textSelection(.enabled)
                        } trailing: {
                            copyButton(item.url, label: "Copy website")
                        }
                    }
                    let category = item.category.trimmingCharacters(in: .whitespaces)
                    if !category.isEmpty {
                        field("Category") { Text(verbatim: category) }
                    }
                    dateRows(item)
                }
            } else {
                Section { dateRows(item) }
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
                                    Text("Created \(Self.day(created))").font(.footnote).foregroundStyle(.secondary)
                                }
                                if let used = passkey["last_used"]?.stringValue, !used.isEmpty {
                                    Text("Last used \(Self.day(used))").font(.footnote).foregroundStyle(.secondary)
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
                            Text(verbatim: Self.day(revision.replacedAt)).font(.footnote).foregroundStyle(.secondary)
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
        .coveredSheet(isPresented: $editing) {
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
                let removesLogin = Self.lastPasskeyIsAll(item)
                do {
                    try model.deletePasskey(loginName: item.name, credentialId: choice.id)
                    if removesLogin { dismiss() }
                } catch {
                    self.error = error.displayText
                }
            }
        } message: { choice in
            Text(Self.lastPasskeyIsAll(item)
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

    /// Whether deleting the login's one passkey leaves nothing to sign in with, so the login goes too.
    private static func lastPasskeyIsAll(_ item: SavedPassword) -> Bool {
        item.password.isEmpty && !SignIn.hasCode(item.extras) && Passkeys.passkeys(in: item.extras).count == 1
    }

    /// A small label above its value, with an optional button on the right.
    private func field<Value: View, Trailing: View>(
        _ label: LocalizedStringKey,
        @ViewBuilder value: () -> Value,
        @ViewBuilder trailing: () -> Trailing
    ) -> some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 2) {
                Text(label).font(.caption).foregroundStyle(.secondary)
                value()
            }
            Spacer(minLength: 8)
            trailing()
        }
    }

    private func field<Value: View>(_ label: LocalizedStringKey, @ViewBuilder value: () -> Value) -> some View {
        field(label, value: value, trailing: { EmptyView() })
    }

    @ViewBuilder private func dateRows(_ item: SavedPassword) -> some View {
        if !item.created.isEmpty {
            field("Created") { Text(verbatim: Self.day(item.created)) }
        }
        if !item.modified.isEmpty {
            field("Changed") { Text(verbatim: Self.day(item.modified)) }
        }
        field("Last used") {
            if item.lastUsed.isEmpty {
                Text("Not used yet").accessibilityIdentifier("notUsedYet")
            } else {
                Text(verbatim: Self.day(item.lastUsed))
            }
        }
    }

    /// A stored day such as 2026-11-20 in this iPhone's own date format, such as "Nov 20, 2026".
    static func day(_ stamp: String) -> String {
        let text = String(stamp.prefix(10))
        let parser = DateFormatter()
        parser.locale = Locale(identifier: "en_US_POSIX")
        parser.calendar = Calendar(identifier: .gregorian)
        parser.dateFormat = "yyyy-MM-dd"
        guard let date = parser.date(from: text) else { return text }
        return date.formatted(date: .abbreviated, time: .omitted)
    }

    private func copyButton(_ value: String, label: LocalizedStringKey) -> some View {
        Button {
            copy(value)
        } label: {
            Image(systemName: "doc.on.doc")
        }
        .buttonStyle(.borderless)
        .accessibilityLabel(label)
    }

    private func copy(_ value: String) {
        model.copy(value, from: name)
        let seconds = model.clipboardSeconds
        copied = seconds > 0
            ? String(localized: "Copied. It is cleared from the clipboard after \(seconds) seconds.")
            : String(localized: "Copied.")
    }
}
