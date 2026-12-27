import LocalPasswordKit
import SwiftUI

/// Adds a login, or edits one. Passkeys are kept as they are.
struct EntryEditView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    /// The login as the form opened with it. A sync can change the saved one while the form is open.
    @State private var original: SavedPassword?
    /// Called with the saved name, which an edit may have changed.
    var onSaved: (String) -> Void = { _ in }
    @State private var draft: SavedPassword
    @State private var twoStepKey: String
    @State private var showPassword = false
    @State private var generating = false
    @State private var error: String?

    init(original: SavedPassword?, onSaved: @escaping (String) -> Void = { _ in }) {
        _original = State(initialValue: original)
        self.onSaved = onSaved
        _draft = State(initialValue: original ?? SavedPassword(name: "", password: ""))
        _twoStepKey = State(initialValue: original.map(Totp.text) ?? "")
    }

    private var hasCode: Bool { !twoStepKey.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    private var needsPassword: Bool { !Passkeys.hasPasskeys(draft.extras) && !hasCode }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Name", text: $draft.name)
                        .textInputAutocapitalization(.words)
                        .accessibilityIdentifier("name")
                    TextField("Username or email", text: $draft.username)
                        .textContentType(.username)
                        .accessibilityIdentifier("username")
                        .keyboardType(.emailAddress)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                }
                Section {
                    HStack {
                        Group {
                            if showPassword {
                                TextField("Password", text: $draft.password)
                            } else {
                                SecureField("Password", text: $draft.password)
                            }
                        }
                        .font(.body.monospaced())
                        .accessibilityIdentifier("password")
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        Button {
                            showPassword.toggle()
                        } label: {
                            Image(systemName: showPassword ? "eye.slash" : "eye")
                        }
                        .buttonStyle(.borderless)
                        .accessibilityLabel(showPassword ? "Hide password" : "Show password")
                    }
                    Button("Generate a password") { generating = true }
                        .accessibilityIdentifier("generatePassword")
                } footer: {
                    if Passkeys.hasPasskeys(draft.extras) {
                        Text("This login has a passkey, so the password can be left empty.")
                    } else if hasCode && draft.password.isEmpty {
                        Text("This login has a website code, so the password can be left empty.")
                    } else if original != nil && draft.password != original?.password {
                        Text("The old password is kept under Previous passwords.")
                    }
                }
                Section {
                    TextField("Website", text: $draft.url)
                        .accessibilityIdentifier("website")
                        .keyboardType(.URL)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                    TextField("Category", text: $draft.category)
                        .accessibilityIdentifier("category")
                    Toggle("Favorite", isOn: $draft.favorite)
                        .accessibilityIdentifier("favorite")
                    if original != nil {
                        Toggle("Archived", isOn: $draft.archived)
                    }
                }
                Section {
                    TextField("Setup key or otpauth:// link", text: $twoStepKey, axis: .vertical)
                        .font(.body.monospaced())
                        .accessibilityIdentifier("twoStepKey")
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                } header: {
                    Text("Two-factor key (TOTP)")
                } footer: {
                    Text("Optional. Paste the setup key or otpauth:// link a site shows when you turn on an authenticator app.")
                }
                Section("Notes") {
                    TextEditor(text: $draft.notes).frame(minHeight: 100)
                }
                if let error {
                    Section {
                        MessageText(text: error)
                    }
                }
            }
            .navigationTitle(original == nil ? "Add login" : "Edit login")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", action: save)
                        .accessibilityIdentifier("save")
                        .disabled(draft.name.trimmingCharacters(in: .whitespaces).isEmpty
                            || (needsPassword && draft.password.isEmpty))
                }
            }
            .coveredSheet(isPresented: $generating) {
                NavigationStack {
                    GeneratorView { value in
                        draft.password = value
                        showPassword = true
                        generating = false
                    }
                }
            }
        }
    }

    private func save() {
        do {
            if let original {
                // Only a changed key is checked, so an unreadable one can be kept while editing other fields.
                let changedKey = twoStepKey == Totp.text(original) ? nil : twoStepKey
                try model.update(original, with: draft, twoStepKey: changedKey)
            } else {
                try model.add(try Totp.withKey(draft, setupKey: twoStepKey))
            }
            // A saved login goes first in the list, under its stored name.
            onSaved(model.items.first?.name ?? draft.name)
            dismiss()
        } catch {
            self.error = error.displayText
        }
    }
}
