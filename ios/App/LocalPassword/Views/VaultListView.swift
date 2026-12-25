import LocalPasswordKit
import SwiftUI
import UniformTypeIdentifiers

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
    @State private var choosingCsv = false
    @State private var importMessage: String?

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
                && (!model.codesOnly || (hasListedCode(item) && (archivedOnly || !item.archived)))
                && (!favoritesOnly || item.favorite)
                && (review.map { !item.archived && health.matches(item, $0) } ?? true)
                && (category.isEmpty || Entries.nameKey(item.category.trimmingCharacters(in: .whitespaces)) == wanted)
                && words.allSatisfy { word in
                    [item.name, item.username, item.url, item.category].contains { $0.lowercased().contains(word) }
                }
        }
        return VaultActions.sorted(found, by: model.sortMode, needsAttention: health.needsAttention)
    }

    private func hasListedCode(_ item: SavedPassword) -> Bool {
        SignIn.hasCode(item.extras) && !RecoveryWords.isRecoveryWords(item)
    }

    /// Filters and a sort other than the first one that are on.
    private var activeFilters: Int {
        [favoritesOnly, review != nil, archivedOnly, !category.isEmpty, model.sortMode != .name].filter { $0 }.count
    }

    private func clearFilters() {
        favoritesOnly = false
        archivedOnly = false
        review = nil
        category = ""
        model.sortMode = .name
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
                let found = matching
                if !model.items.isEmpty {
                    // Filters, More and one summary line sit on the page itself, not in a box.
                    Section {
                        controls
                            .listRowBackground(Color.clear)
                            .listRowSeparator(.hidden)
                            .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))
                        summaryLine(count: found.count)
                            .listRowBackground(Color.clear)
                            .listRowSeparator(.hidden)
                            // Clear of the section's round corners, which cut off a second line.
                            .listRowInsets(EdgeInsets(top: 0, leading: 4, bottom: 12, trailing: 4))
                    }
                    .listSectionSpacing(4)
                    if showHealth && !model.codesOnly {
                        Section { healthChoices }
                    }
                }
                let active = found.filter { !$0.archived }
                if !active.isEmpty {
                    Section {
                        list(active)
                    }
                }
                let archived = found.filter(\.archived)
                if !archived.isEmpty {
                    Section("Archived") { list(archived) }
                }
                if model.codesOnly && !model.items.contains(where: { !$0.archived && hasListedCode($0) }) {
                    Section {
                        Text("No codes yet. When a website offers two-factor sign-in with an authenticator app, scan its QR code here and Local Password shows the codes.")
                            .foregroundStyle(.secondary)
                    }
                } else if !model.items.isEmpty && found.isEmpty {
                    Section {
                        Text("No logins match this search and these filters.")
                            .foregroundStyle(.secondary)
                        if activeFilters > 0 {
                            Button("Clear filters", action: clearFilters)
                        }
                    }
                }
                if model.codesOnly {
                    Section {
                        Button {
                            model.startAddingCode()
                        } label: {
                            Text("Scan a QR code").frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.large)
                        .disabled(model.isReadOnly)
                        .accessibilityIdentifier("scanCode")
                        .listRowInsets(EdgeInsets())
                        .listRowBackground(Color.clear)
                    }
                }
            }
            .listStyle(.insetGrouped)
            .overlay(alignment: .bottom) { codeNote }
            .overlay {
                if model.items.isEmpty {
                    ContentUnavailableView {
                        Label("No logins yet", systemImage: "key")
                    } description: {
                        Text("Add your first login, import a CSV file from another app, or sync with your other devices in Settings.")
                    } actions: {
                        VStack(spacing: 10) {
                            Button {
                                adding = true
                            } label: {
                                Text("Add a login").frame(maxWidth: 260)
                                    .foregroundStyle(model.isReadOnly ? Color.secondary : Color("OnAccent"))
                            }
                            .buttonStyle(.borderedProminent)
                            .disabled(model.isReadOnly)
                            Button {
                                choosingCsv = true
                            } label: {
                                Text("Import a CSV file").frame(maxWidth: 260)
                            }
                            .buttonStyle(.bordered)
                            .disabled(model.isReadOnly)
                            Button {
                                model.startAddingCode()
                            } label: {
                                Text("Scan a QR code").frame(maxWidth: 260)
                            }
                            .buttonStyle(.bordered)
                            .disabled(model.isReadOnly)
                            Button {
                                model.tab = .settings
                            } label: {
                                Text("Sync with my other devices").frame(maxWidth: 260)
                            }
                            .buttonStyle(.bordered)
                        }
                    }
                }
            }
            .searchable(text: $search, prompt: model.codesOnly ? Text("Search codes") : Text("Search logins"))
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
            .alert("Import", isPresented: Binding(get: { importMessage != nil }, set: { if !$0 { importMessage = nil } })) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(importMessage ?? "")
            }
            .coveredSheet(isPresented: $adding) { EntryEditView(original: nil) }
            .coveredSheet(isPresented: $addingWords) { RecoveryWordsEditView(original: nil) }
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
                    Text("Name").tag(SavedSort.name)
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
                Group {
                    if activeFilters == 0 {
                        Label("Filters", systemImage: "line.3.horizontal.decrease.circle")
                    } else {
                        Label("Filters (\(activeFilters))", systemImage: "line.3.horizontal.decrease.circle.fill")
                    }
                }
                .labelStyle(PillLabelStyle())
            }
            .accessibilityIdentifier("filters")
            codesButton
            Menu {
                Button {
                    model.startAddingCode()
                } label: {
                    Label("Scan a QR code", systemImage: "qrcode.viewfinder")
                }
                .disabled(model.isReadOnly)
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
                    .labelStyle(PillLabelStyle())
            }
            Spacer(minLength: 0)
            if activeFilters > 0 {
                Button(action: clearFilters) {
                    // Only the cross where three buttons leave no room for the words.
                    ViewThatFits(in: .horizontal) {
                        Label("Clear filters", systemImage: "xmark").labelStyle(PillLabelStyle())
                        Label("Clear filters", systemImage: "xmark").labelStyle(.iconOnly)
                    }
                }
                .accessibilityIdentifier("clearFilters")
            }
        }
        .buttonStyle(.bordered)
        .controlSize(.small)
        .labelStyle(.titleAndIcon)
    }

    /// Turns the Codes view on and off; filled while it is on.
    @ViewBuilder private var codesButton: some View {
        if model.codesOnly {
            Button {
                model.codesOnly = false
            } label: {
                Label("Codes", systemImage: "checkmark")
                    .labelStyle(PillLabelStyle())
                    .foregroundStyle(Color("OnAccent"))
            }
            .buttonStyle(.borderedProminent)
            .accessibilityAddTraits(.isSelected)
            .accessibilityIdentifier("codes")
        } else {
            Button {
                model.codesOnly = true
            } label: {
                Label("Codes", systemImage: "lock.rotation").labelStyle(PillLabelStyle())
            }
            .accessibilityIdentifier("codes")
        }
    }

    /// The count and password health on one line; tap it to see the counts and pick the logins to look at.
    @ViewBuilder private func summaryLine(count: Int) -> some View {
        if model.codesOnly {
            Text("\(count) logins")
                .font(.subheadline)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            healthLine(count: count)
        }
    }

    private func healthLine(count: Int) -> some View {
        let attention = model.health.summary.attention
        let logins = String(localized: "\(count) logins")
        let health = attention == 0
            ? String(localized: "Password health: nothing to review")
            : String(localized: "Password health: \(attention) to review")
        return Button {
            withAnimation { showHealth.toggle() }
        } label: {
            HStack(alignment: .firstTextBaseline) {
                Text(verbatim: "\(logins). \(health)")
                    .foregroundStyle(.primary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: showHealth ? "chevron.up" : "chevron.down")
                    .foregroundStyle(Color.accentColor)
                    .accessibilityHidden(true)
            }
            .font(.subheadline)
        }
        .buttonStyle(.plain)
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

    @ViewBuilder private func list(_ items: [SavedPassword]) -> some View {
        if model.codesOnly { codeRows(items) } else { rows(items) }
    }

    /// The Codes view: tap a login to copy its code.
    private func codeRows(_ items: [SavedPassword]) -> some View {
        ForEach(items, id: \.name) { item in
            let config = Totp.of(item)
            Button {
                if config == nil { model.vaultPath = [item.name] } else { model.copyCode(item) }
            } label: {
                HStack(spacing: 12) {
                    LetterBadge(name: item.name)
                    NameAndAccount(name: item.name, account: item.username.isEmpty ? item.url : item.username)
                    Spacer(minLength: 8)
                    CodeDigits(config: config)
                }
                .contentShape(Rectangle())
            }
            .foregroundStyle(.primary)
            .accessibilityHint(config == nil ? Text("Opens the login") : Text("Copies the code"))
            .accessibilityIdentifier("code-\(item.name)")
        }
    }

    /// Says that a code was copied, for a few seconds.
    @ViewBuilder private var codeNote: some View {
        if let note = model.codeNote {
            Text(verbatim: note.text)
                .font(.subheadline)
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
                .background(.regularMaterial, in: Capsule())
                .padding(.bottom, 12)
                .padding(.horizontal, 16)
                .accessibilityIdentifier("codeNote")
                .task(id: note.id) {
                    AccessibilityNotification.Announcement(note.text).post()
                    try? await Task.sleep(for: .seconds(4))
                    if !Task.isCancelled, model.codeNote == note { model.codeNote = nil }
                }
        }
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
                        model.copy(item.password, from: item.name)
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

    var body: some View {
        HStack(spacing: 12) {
            LetterBadge(name: item.name)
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

/// Icon and text close together. In a list, a plain Label leaves room for a column of icons.
private struct PillLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 5) {
            configuration.icon
            configuration.title
        }
    }
}
