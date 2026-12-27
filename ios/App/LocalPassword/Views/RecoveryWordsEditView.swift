import LocalPasswordKit
import SwiftUI

/// Adds or edits a recovery words entry: a wallet seed phrase or another app's recovery words.
/// The words are stored in order, one space apart; list numbering and commas are removed.
struct RecoveryWordsEditView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    /// The login as the form opened with it. A sync can change the saved one while the form is open.
    @State private var original: SavedPassword?
    var onSaved: (String) -> Void = { _ in }
    @State private var name: String
    @State private var words: String
    @State private var category: String
    @State private var notes: String
    @State private var favorite: Bool
    @State private var error: String?

    init(original: SavedPassword?, onSaved: @escaping (String) -> Void = { _ in }) {
        _original = State(initialValue: original)
        self.onSaved = onSaved
        _name = State(initialValue: original?.name ?? "")
        _words = State(initialValue: original?.password ?? "")
        _category = State(initialValue: original?.category ?? "")
        _notes = State(initialValue: original?.notes ?? "")
        _favorite = State(initialValue: original?.favorite ?? false)
    }

    private var count: Int { (try? RecoveryWords.clean(words)).map { RecoveryWords.words($0).count } ?? 0 }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Name, such as the wallet or app", text: $name)
                        .textInputAutocapitalization(.words)
                }
                Section {
                    TextEditor(text: $words)
                        .font(.body.monospaced())
                        .frame(minHeight: 140)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .accessibilityIdentifier("recoveryWords")
                } header: {
                    Text("Recovery words")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Type or paste the words in order. Numbering such as 1. or 2) is removed.")
                        if count > 0 { Text("\(count) words") }
                    }
                }
                Section {
                    TextField("Category", text: $category)
                    Toggle("Favorite", isOn: $favorite)
                }
                Section("Notes") {
                    TextEditor(text: $notes).frame(minHeight: 80)
                }
                Section {
                    Text("Recovery words are never offered in AutoFill and never sent to the breach check.")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                    MessageText(text: error)
                }
            }
            .navigationTitle(original == nil ? "Add recovery words" : "Edit recovery words")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", action: save)
                        .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty || count == 0)
                }
            }
        }
    }

    private func save() {
        do {
            let cleaned = try RecoveryWords.clean(words)
            if let original {
                var changed = original
                changed.name = name
                changed.password = cleaned
                changed.category = category
                changed.notes = notes
                changed.favorite = favorite
                try model.update(original, with: changed)
            } else {
                try model.add(SavedPassword(name: name, password: cleaned, notes: notes, category: category,
                                            favorite: favorite, extras: RecoveryWords.marked([:])))
            }
            onSaved(model.items.first?.name ?? name)
            dismiss()
        } catch {
            self.error = error.displayText
        }
    }
}

/// The words of a recovery words entry, numbered, hidden until Show.
struct RecoveryWordsSection: View {
    let item: SavedPassword
    let copy: (String) -> Void
    @State private var shown = false

    var body: some View {
        let words = RecoveryWords.words(item.password)
        Section {
            if shown {
                Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 6) {
                    ForEach(0..<((words.count + 1) / 2), id: \.self) { row in
                        GridRow {
                            cell(words, row)
                            cell(words, row + (words.count + 1) / 2)
                        }
                    }
                }
                .padding(.vertical, 4)
                .textSelection(.enabled)
            } else {
                Text("\(words.count) words, hidden").foregroundStyle(.secondary)
            }
            Button(shown ? "Hide words" : "Show words") { shown.toggle() }
            Button("Copy all words") { copy(item.password) }
        } header: {
            Text("Recovery words")
        } footer: {
            Text("Anyone with these words can take what they protect. Do not paste them into a website or send them to anyone.")
        }
    }

    @ViewBuilder private func cell(_ words: [String], _ index: Int) -> some View {
        if index < words.count {
            HStack(spacing: 6) {
                Text(verbatim: "\(index + 1).").foregroundStyle(.secondary).monospacedDigit()
                Text(words[index]).font(.body.monospaced())
            }
        } else {
            Text(verbatim: "")
        }
    }
}
