import LocalPasswordKit
import SwiftUI

struct VaultListView: View {
    @Environment(AppModel.self) private var model
    @State private var search = ""
    @State private var adding = false
    @State private var addingWords = false
    @State private var confirmBreachCheck = false
    @State private var toDelete: String?
    @State private var error: String?
    /// "" shows every category.
    @State private var category = ""
    @State private var favoritesOnly = false
    @State private var archivedOnly = false
    /// Only logins that need a look for this reason; nil shows them all.
    @State private var review: HealthReview?
    @State private var showHealth = false

    private var biometricName: String { BiometricKey.name ?? "Face ID" }
    private var offerTitle: String { String(localized: "Use \(biometricName) to unlock?") }
    private var offerButton: String { String(localized: "Turn on \(biometricName)") }
    private var offerMessage: String {
        String(localized: "\(biometricName) unlocks your vault without typing the passphrase. You can turn it off in Settings.")
    }

    private var matching: [SavedPassword] {
        let words = search.lowercased().split(separator: " ").map(String.init)
        let wanted = Entries.nameKey(category)
        let health = model.health
        let found = model.items.filter { item in
            (!archivedOnly || item.archived)
                && (!favoritesOnly || item.favorite)
                && (review.map { !item.archived && health.matches(item, $0) } ?? true)
                && (category.isEmpty || Entries.nameKey(item.category.trimmingCharacters(in: .whitespaces)) == wanted)
                && words.allSatisfy { word in
                    [item.name, item.username, item.url, item.category].contains { $0.lowercased().contains(word) }
                }
        }
        guard model.sortMode == .attention else { return VaultActions.sorted(found, by: model.sortMode) }
        return VaultActions.sorted(found, by: .attention, needsAttention: health.needsAttention)
    }

    /// Filters and a sort other than the first one that are on.
    private var activeFilters: Int {
        [favoritesOnly, review != nil, archivedOnly, !category.isEmpty, model.sortMode != .attention].filter { $0 }.count
    }

    private func clearFilters() {
        favoritesOnly = false
        archivedOnly = false
        review = nil
        category = ""
        model.sortMode = .attention
    }

    var body: some View {
        @Bindable var model = model
        NavigationStack(path: $model.vaultPath) {
            List {
                if model.isReadOnly {
                    Section {
                        Text("This vault opens read only because it was made by an older version. Open it once in the computer app to add a recovery key, then copy it here again.")
                            .font(.callout)
                    }
                }
                if !model.items.isEmpty {
                    Section {
                        controls
                        healthLine
                        if showHealth { healthChoices }
                    }
                }
                let found = matching
                let active = found.filter { !$0.archived }
                if !active.isEmpty {
                    Section {
                        rows(active)
                    } header: {
                        Text("\(found.count) logins")
                    }
                }
                let archived = found.filter(\.archived)
                if !archived.isEmpty {
                    Section("Archived") { rows(archived) }
                }
                if !model.items.isEmpty && found.isEmpty {
                    Section {
                        Text("No logins match this search and these filters.")
                            .foregroundStyle(.secondary)
                        if activeFilters > 0 {
                            Button("Clear filters", action: clearFilters)
                        }
                    }
                }
            }
            .listStyle(.insetGrouped)
            .overlay {
                if model.items.isEmpty {
                    ContentUnavailableView("No logins yet", systemImage: "key",
                                           description: Text("Tap + to add your first login."))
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
                ToolbarItem(placement: .topBarTrailing) {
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
            .confirmationDialog("Check your passwords against known breaches?", isPresented: $confirmBreachCheck,
                                titleVisibility: .visible) {
                Button("Check breaches") { Task { await model.checkBreaches() } }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("This asks Have I Been Pwned whether a password appears in known leaks. Only the first five characters of a SHA-1 hash leave this iPhone, never the password, the full hash, or your vault. Results stay until you lock or check again.")
            }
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

    /// Filters and More on one row, as on Android and the computer.
    private var controls: some View {
        HStack(spacing: 8) {
            Menu {
                Toggle("Favorites", isOn: $favoritesOnly)
                Toggle("Needs attention", isOn: Binding(
                    get: { review == .all }, set: { review = $0 ? .all : nil }
                ))
                Toggle("Archived", isOn: $archivedOnly)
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
            } label: {
                if activeFilters == 0 {
                    Label("Filters", systemImage: "line.3.horizontal.decrease.circle")
                } else {
                    Label("Filters (\(activeFilters))", systemImage: "line.3.horizontal.decrease.circle.fill")
                }
            }
            .accessibilityIdentifier("filters")
            Menu {
                Button {
                    addingWords = true
                } label: {
                    Label("Add recovery words", systemImage: "list.number")
                }
                .disabled(model.isReadOnly)
                Button {
                    confirmBreachCheck = true
                } label: {
                    if model.breachRunning {
                        Label("Checking…", systemImage: "exclamationmark.shield")
                    } else {
                        Label("Check breaches", systemImage: "exclamationmark.shield")
                    }
                }
                .disabled(model.breachRunning)
            } label: {
                Label("More", systemImage: "ellipsis.circle")
            }
            Spacer(minLength: 0)
            if activeFilters > 0 {
                Button(action: clearFilters) {
                    Label("Clear filters", systemImage: "xmark")
                }
                .accessibilityIdentifier("clearFilters")
            }
        }
        .buttonStyle(.bordered)
        .controlSize(.small)
        .labelStyle(.titleAndIcon)
    }

    /// One line; tap it to see the counts and pick the logins to look at.
    private var healthLine: some View {
        let attention = model.health.summary.attention
        return Button {
            withAnimation { showHealth.toggle() }
        } label: {
            HStack {
                if attention == 0 {
                    Text("Password health: nothing to review")
                } else {
                    Text("Password health: \(attention) to review")
                }
                Spacer()
                Image(systemName: showHealth ? "chevron.up" : "chevron.down")
                    .accessibilityHidden(true)
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)
        }
        .accessibilityIdentifier("passwordHealth")
    }

    @ViewBuilder private var healthChoices: some View {
        let summary = model.health.summary
        healthChoice(.weak, "Weak", summary.weak)
        healthChoice(.reused, "Reused", summary.reused)
        healthChoice(.older, "Not changed in 6 months", summary.older)
        if !model.breachCounts.isEmpty {
            healthChoice(.breached, "Found in breaches", summary.breached)
        }
        Text("Worked out on this iPhone. Archived logins and recovery words are left out. Weak means easy to guess; it does not mean the password has leaked.")
            .font(.footnote)
            .foregroundStyle(.secondary)
    }

    private func healthChoice(_ kind: HealthReview, _ title: LocalizedStringKey, _ count: Int) -> some View {
        Button {
            review = review == kind ? nil : kind
        } label: {
            HStack {
                Text(title)
                Spacer()
                Text(verbatim: "\(count)").monospacedDigit().foregroundStyle(.secondary)
                if review == kind {
                    Image(systemName: "checkmark").accessibilityHidden(true)
                }
            }
        }
        .accessibilityAddTraits(review == kind ? .isSelected : [])
    }

    private func rows(_ items: [SavedPassword]) -> some View {
        ForEach(items, id: \.name) { item in
            NavigationLink(value: item.name) {
                EntryRow(item: item) {
                    do { try model.toggleFavorite(name: item.name) } catch { self.error = error.displayText }
                }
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
    var onFavorite: (() -> Void)?

    /// The login's first letter or digit, for the round badge.
    static func badge(_ name: String) -> String {
        name.first(where: { $0.isLetter || $0.isNumber }).map { String($0).uppercased() } ?? "•"
    }

    var body: some View {
        HStack(spacing: 12) {
            Text(verbatim: Self.badge(item.name))
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(Color.accentColor)
                .frame(width: 34, height: 34)
                .background(Circle().fill(Color.accentColor.opacity(0.16)))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(item.name).font(.body).lineLimit(1)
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
            if let onFavorite {
                Button(action: onFavorite) {
                    Image(systemName: item.favorite ? "star.fill" : "star")
                        .foregroundStyle(item.favorite ? .yellow : .secondary)
                }
                .buttonStyle(.borderless)
                .accessibilityLabel(item.favorite ? Text("Remove from favorites") : Text("Add to favorites"))
            } else if item.favorite {
                Image(systemName: "star.fill")
                    .foregroundStyle(.yellow)
                    .accessibilityLabel("Favorite")
            }
        }
    }
}
