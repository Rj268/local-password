import LocalPasswordKit
import SwiftUI

struct VaultListView: View {
    @Environment(AppModel.self) private var model
    @State private var search = ""
    @State private var adding = false
    @State private var addingWords = false
    @State private var showingCheckup = false
    @State private var showingSettings = false
    @State private var showingGenerator = false
    @State private var toDelete: String?
    @State private var error: String?
    /// "" shows every category.
    @State private var category = ""

    private var biometricName: String { BiometricKey.name ?? "Face ID" }
    private var offerTitle: String { String(localized: "Use \(biometricName) to unlock?") }
    private var offerButton: String { String(localized: "Turn on \(biometricName)") }
    private var offerMessage: String {
        String(localized: "\(biometricName) unlocks your vault without typing the passphrase. You can turn it off in Settings.")
    }

    private var matching: [SavedPassword] {
        let words = search.lowercased().split(separator: " ").map(String.init)
        let wanted = Entries.nameKey(category)
        let found = model.items.filter { item in
            (category.isEmpty || Entries.nameKey(item.category.trimmingCharacters(in: .whitespaces)) == wanted)
                && words.allSatisfy { word in
                    [item.name, item.username, item.url, item.category].contains { $0.lowercased().contains(word) }
                }
        }
        guard model.sortMode == .attention else { return VaultActions.sorted(found, by: model.sortMode) }
        let health = model.health
        return VaultActions.sorted(found, by: .attention, needsAttention: health.needsAttention)
    }

    var body: some View {
        NavigationStack {
            List {
                if model.isReadOnly {
                    Section {
                        Text("This vault opens read only because it was made by an older version. Open it once in the computer app to add a recovery key, then copy it here again.")
                            .font(.callout)
                    }
                }
                let favorites = matching.filter { $0.favorite && !$0.archived }
                if !favorites.isEmpty {
                    Section("Favorites") { rows(favorites) }
                }
                let others = matching.filter { !$0.favorite && !$0.archived }
                if !others.isEmpty {
                    Section {
                        rows(others)
                    } header: {
                        if !favorites.isEmpty { Text("Logins") }
                    }
                }
                let archived = matching.filter(\.archived)
                if !archived.isEmpty {
                    Section("Archived") { rows(archived) }
                }
            }
            .listStyle(.insetGrouped)
            .overlay {
                if model.items.isEmpty {
                    ContentUnavailableView("No logins yet", systemImage: "key",
                                           description: Text("Tap + to add your first login."))
                } else if matching.isEmpty {
                    ContentUnavailableView.search(text: search)
                }
            }
            .searchable(text: $search, prompt: "Search logins")
            .navigationTitle(category.isEmpty ? Text("Vault") : Text(verbatim: category))
            .navigationDestination(for: String.self) { name in
                EntryDetailView(name: name)
            }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        model.lock()
                    } label: {
                        Label("Lock", systemImage: "lock")
                    }
                    .accessibilityIdentifier("lock")
                }
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Menu {
                        Picker(selection: Binding(get: { model.sortMode }, set: { model.sortMode = $0 })) {
                            Text("Needs a look, then favorites").tag(SavedSort.attention)
                            Text("Recently used").tag(SavedSort.recent)
                            Text("Recently changed").tag(SavedSort.changed)
                        } label: {
                            Label("Sort by", systemImage: "arrow.up.arrow.down")
                        }
                        .pickerStyle(.menu)
                        let categories = VaultActions.categories(model.items)
                        if !categories.isEmpty || !category.isEmpty {
                            Picker(selection: $category) {
                                Text("All categories").tag("")
                                ForEach(categories, id: \.self) { Text($0).tag($0) }
                            } label: {
                                Label("Category", systemImage: "folder")
                            }
                            .pickerStyle(.menu)
                        }
                        Divider()
                        Button {
                            addingWords = true
                        } label: {
                            Label("Add recovery words", systemImage: "list.number")
                        }
                        .disabled(model.isReadOnly)
                        Button {
                            showingCheckup = true
                        } label: {
                            Label("Security checkup", systemImage: "checkmark.shield")
                        }
                        Button {
                            showingGenerator = true
                        } label: {
                            Label("Password generator", systemImage: "wand.and.stars")
                        }
                        Button {
                            showingSettings = true
                        } label: {
                            Label("Settings", systemImage: "gear")
                        }
                    } label: {
                        Label("More", systemImage: "ellipsis.circle")
                    }
                    Button {
                        adding = true
                    } label: {
                        Label("Add login", systemImage: "plus")
                    }
                    .accessibilityIdentifier("addLogin")
                    .disabled(model.isReadOnly)
                }
            }
            .sheet(isPresented: $adding) { EntryEditView(original: nil) }
            .sheet(isPresented: $addingWords) { RecoveryWordsEditView(original: nil) }
            .sheet(isPresented: $showingCheckup) { NavigationStack { CheckupView() } }
            .sheet(isPresented: $showingSettings) { SettingsView() }
            .sheet(isPresented: $showingGenerator) { NavigationStack { GeneratorView(onUse: nil) } }
            .confirmationDialog("Delete this login?", isPresented: Binding(
                get: { toDelete != nil }, set: { if !$0 { toDelete = nil } }
            ), titleVisibility: .visible) {
                Button("Delete \(toDelete ?? "")", role: .destructive) {
                    if let name = toDelete {
                        do { try model.delete(name: name) } catch { self.error = error.displayText }
                    }
                    toDelete = nil
                }
            } message: {
                Text("It is removed from this iPhone's vault. This cannot be undone.")
            }
            .alert(offerTitle, isPresented: Binding(
                get: { model.biometricOffer != nil },
                set: { if !$0 { model.biometricOffer = nil } }
            )) {
                Button(offerButton) { Task { await model.setBiometrics(true) } }
                Button("Not now", role: .cancel) {}
            } message: {
                Text(offerMessage)
            }
            .alert("Not saved", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(error ?? "")
            }
        }
    }

    private func rows(_ items: [SavedPassword]) -> some View {
        ForEach(items, id: \.name) { item in
            NavigationLink(value: item.name) {
                EntryRow(item: item)
            }
            .accessibilityIdentifier("login-\(item.name)")
            .swipeActions(edge: .leading) {
                if RecoveryWords.holdsPassword(item) {
                    Button {
                        model.copy(item.password)
                    } label: {
                        Label("Copy password", systemImage: "doc.on.doc")
                    }
                    .tint(.accentColor)
                }
            }
            .swipeActions(edge: .trailing) {
                if !model.isReadOnly {
                    Button(role: .destructive) {
                        toDelete = item.name
                    } label: {
                        Label("Delete", systemImage: "trash")
                    }
                }
            }
        }
    }
}

struct EntryRow: View {
    let item: SavedPassword

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(item.name).font(.body)
                let detail = RecoveryWords.isRecoveryWords(item) ? "" : (item.username.isEmpty ? item.url : item.username)
                if !detail.isEmpty {
                    Text(detail).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                }
            }
            Spacer()
            if RecoveryWords.isRecoveryWords(item) {
                Image(systemName: "list.number")
                    .foregroundStyle(.secondary)
                    .accessibilityLabel("Recovery words")
            }
            if Passkeys.hasPasskeys(item.extras) {
                Image(systemName: "person.badge.key")
                    .foregroundStyle(.secondary)
                    .accessibilityLabel("Has a passkey")
            }
            if item.favorite {
                Image(systemName: "star.fill")
                    .foregroundStyle(.yellow)
                    .accessibilityLabel("Favorite")
            }
        }
    }
}
