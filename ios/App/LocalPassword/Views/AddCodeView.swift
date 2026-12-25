import AVFoundation
import LocalPasswordKit
import PhotosUI
import SwiftUI

/// Adding website codes: scan, then choose the login, or look over Google Authenticator's codes.
struct AddCodeView: View {
    @Environment(AppModel.self) private var model
    /// The last step shown, so the page keeps its content while it closes.
    @State private var step: AppModel.CodeStep

    init(step: AppModel.CodeStep) {
        _step = State(initialValue: step)
    }

    var body: some View {
        NavigationStack {
            Group {
                switch step {
                case .scan(let progress): ScanCodeView(progress: progress)
                case .place(let setup): PlaceCodeView(setup: setup, items: model.items).id(setup)
                case .review(let progress): ReviewCodesView(progress: progress)
                }
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { model.cancelAddingCode() }
                        .accessibilityIdentifier("cancelCode")
                }
            }
        }
        // The app switcher's picture shows no codes; the cover on the page behind does not reach a sheet.
        .overlay { if model.hidesContent { PrivacyCover() } }
        .onChange(of: model.codeStep) { _, next in
            if let next { step = next }
        }
    }
}

// MARK: Scan

private struct ScanCodeView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openURL) private var openURL
    let progress: ExportProgress
    @State private var access = AVCaptureDevice.authorizationStatus(for: .video)
    @State private var picture: PhotosPickerItem?
    @State private var typed = ""

    private var collecting: Bool { !progress.parts.isEmpty }

    var body: some View {
        Form {
            Section {
                if collecting {
                    Text("Read \(progress.parts.count) of \(progress.size) QR codes. Choose Next in Google Authenticator and scan the next one.")
                } else {
                    Text("Turn on two-factor sign-in in the website's security settings, then point the camera at the QR code it shows.")
                }
            }
            if CodeCamera.isAvailable { camera }
            if let problem = model.codeProblem {
                Section { MessageText(text: problem) }
            }
            Section {
                if collecting {
                    Button("Use the codes so far") {
                        model.codeProblem = nil
                        model.codeStep = .review(progress)
                    }
                }
                PhotosPicker(selection: $picture, matching: .images) { Text("Open a picture") }
            }
            if !collecting {
                Section {
                    TextField("Or type the setup key", text: $typed)
                        .font(.body.monospaced())
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .accessibilityIdentifier("setupKey")
                        .submitLabel(.next)
                        .onSubmit(next)
                    if !typed.trimmingCharacters(in: .whitespaces).isEmpty {
                        Button("Next", action: next)
                            .accessibilityIdentifier("nextCode")
                    }
                } footer: {
                    Text("Moving from Google Authenticator? There, choose Transfer accounts, then Export accounts, and scan its QR code here to bring in all your codes. If it is on this iPhone, take a photo of the QR code with another device and scan the photo.")
                }
            }
        }
        .navigationTitle("Scan a QR code")
        .task {
            if access == .notDetermined, CodeCamera.isAvailable {
                access = await AVCaptureDevice.requestAccess(for: .video) ? .authorized : .denied
            }
        }
        .onChange(of: picture) { _, chosen in
            guard let chosen else { return }
            picture = nil
            Task { await model.readCodePicture(try? await chosen.loadTransferable(type: Data.self)) }
        }
    }

    private func next() {
        if !typed.trimmingCharacters(in: .whitespaces).isEmpty { model.codeTyped(typed) }
    }

    @ViewBuilder private var camera: some View {
        if access == .authorized {
            Section {
                CodeCamera { model.codeSeen($0) }
                    .aspectRatio(1, contentMode: .fit)
                    .listRowInsets(EdgeInsets())
                    .accessibilityLabel("Camera picture")
            }
        } else if access != .notDetermined {
            Section {
                Text("Local Password needs the camera to scan the code. Pictures are read on this iPhone and never kept.")
                Button("Open Settings") {
                    if let settings = URL(string: UIApplication.openSettingsURLString) { openURL(settings) }
                }
            }
        }
    }
}

// MARK: Choose the login

private struct PlaceCodeView: View {
    private enum Place { case suggested, other, new }

    @Environment(AppModel.self) private var model
    let setup: CodeSetup
    private let match: SavedPassword?
    private let others: [SavedPassword]
    @State private var place: Place
    @State private var other: SavedPassword?
    @State private var newName: String
    @State private var picking = false

    init(setup: CodeSetup, items: [SavedPassword]) {
        self.setup = setup
        let match = WebsiteCodes.suggested(for: setup, in: items)
        let others = WebsiteCodes.logins(for: setup, in: items).filter { $0.name != match?.name }
        self.match = match
        self.others = others
        _place = State(initialValue: match != nil ? .suggested : (setup.title.isEmpty && !others.isEmpty ? .other : .new))
        // The vault rules know no languages, so a code without a name gets its title here.
        var titled = setup
        if titled.title.isEmpty { titled.issuer = String(localized: "Website code") }
        _newName = State(initialValue: WebsiteCodes.newLoginName(for: titled, in: items))
    }

    private var into: SavedPassword? {
        switch place {
        case .suggested: match
        case .other: other
        case .new: nil
        }
    }

    private var canSave: Bool {
        place == .new ? !newName.trimmingCharacters(in: .whitespaces).isEmpty : into != nil
    }

    var body: some View {
        Form {
            Section {
                HStack(spacing: 12) {
                    NameAndAccount(name: setup.title.isEmpty ? String(localized: "Website code") : setup.title,
                                   account: setup.issuer.isEmpty ? "" : setup.account)
                    Spacer(minLength: 8)
                    CodeDigits(config: try? Totp.parse(setup.stored))
                }
            }
            Section {
                if let match {
                    choice(.suggested, id: "placeSuggested") {
                        LetterBadge(name: match.name)
                        NameAndAccount(name: match.name, account: match.username)
                    }
                }
                if !others.isEmpty {
                    Button {
                        place = .other
                        picking = true
                    } label: {
                        HStack(spacing: 12) {
                            radio(place == .other)
                            Text("Another login")
                            Spacer(minLength: 8)
                            if let other { Text(verbatim: other.name).foregroundStyle(.secondary).lineLimit(1) }
                            Image(systemName: "chevron.right").font(.footnote.bold()).foregroundStyle(.tertiary)
                                .accessibilityHidden(true)
                        }
                    }
                    .foregroundStyle(.primary)
                    .accessibilityAddTraits(place == .other ? .isSelected : [])
                }
                choice(.new, id: "placeNew") { Text("A new login") }
                if place == .new {
                    TextField("Name", text: $newName)
                        .accessibilityIdentifier("newCodeName")
                }
            } header: {
                Text("Add it to")
            } footer: {
                if let into, SignIn.hasCode(into.extras) {
                    Text("\(into.name) already has a code. Saving replaces it with this one.")
                        .foregroundStyle(Color.codeWarning)
                } else if setup.title.isEmpty {
                    Text("The website will ask for the code above to finish turning on two-factor sign-in.")
                } else {
                    Text("\(setup.title) will ask for the code above to finish turning on two-factor sign-in.")
                }
            }
            if let problem = model.codeProblem {
                Section { MessageText(text: problem) }
            }
            WideButton(title: "Save and copy code", id: "saveCode", isEnabled: canSave) {
                model.saveCode(setup, into: into?.name, newName: newName)
            }
        }
        .navigationTitle("Add code")
        .navigationDestination(isPresented: $picking) {
            CodeLoginPicker(logins: others, chosen: $other)
        }
    }

    private func radio(_ selected: Bool) -> some View {
        Image(systemName: selected ? "largecircle.fill.circle" : "circle")
            .foregroundStyle(selected ? Color.accentColor : Color.secondary)
            .accessibilityHidden(true)
    }

    private func choice<Content: View>(_ value: Place, id: String, @ViewBuilder content: () -> Content) -> some View {
        let label = HStack(spacing: 12) {
            radio(place == value)
            content()
            Spacer(minLength: 0)
        }
        return Button { place = value } label: { label.contentShape(Rectangle()) }
            .foregroundStyle(.primary)
            .accessibilityAddTraits(place == value ? .isSelected : [])
            .accessibilityIdentifier(id)
    }
}

private struct CodeLoginPicker: View {
    @Environment(\.dismiss) private var dismiss
    let logins: [SavedPassword]
    @Binding var chosen: SavedPassword?
    @State private var search = ""

    private var shown: [SavedPassword] {
        let query = search.trimmingCharacters(in: .whitespaces)
        if query.isEmpty { return logins }
        return logins.filter { item in
            [item.name, item.username].contains { $0.localizedCaseInsensitiveContains(query) }
        }
    }

    var body: some View {
        List(shown, id: \.name) { item in
            Button {
                chosen = item
                dismiss()
            } label: {
                HStack(spacing: 12) {
                    LetterBadge(name: item.name)
                    NameAndAccount(name: item.name, account: item.username)
                    Spacer(minLength: 8)
                    if chosen?.name == item.name {
                        Image(systemName: "checkmark").foregroundStyle(Color.accentColor).accessibilityHidden(true)
                    }
                }
                .contentShape(Rectangle())
            }
            .foregroundStyle(.primary)
            .accessibilityAddTraits(chosen?.name == item.name ? .isSelected : [])
        }
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search logins")
        .navigationTitle("Another login")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: Google Authenticator

private struct ReviewCodesView: View {
    @Environment(AppModel.self) private var model
    let progress: ExportProgress

    var body: some View {
        let placed = (try? WebsiteCodes.place(progress.setups, in: model.items)) ?? []
        let adding = placed.filter { !$0.already }.count
        Form {
            Section {
                if placed.isEmpty {
                    Text("There are no codes to add.")
                } else if adding == 0 {
                    Text("All of these codes are in your vault already.")
                }
                ForEach(placed.indices, id: \.self) { index in
                    let one = placed[index]
                    HStack(spacing: 12) {
                        NameAndAccount(name: one.name, account: one.setup.account)
                        Spacer(minLength: 8)
                        Group {
                            if one.already {
                                Text("Already saved")
                            } else if one.isNew {
                                Text("New login")
                            } else {
                                Text("Existing login")
                            }
                        }
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    }
                }
            } footer: {
                VStack(alignment: .leading, spacing: 8) {
                    if progress.skipped > 0 {
                        Text("\(progress.skipped) codes are left out: Local Password does not support their kind. Keep them in Google Authenticator.")
                            .foregroundStyle(Color.red)
                    }
                    if adding > 0 {
                        Text("Try a code or two on their websites before you remove anything from Google Authenticator.")
                    }
                }
            }
            if let problem = model.codeProblem {
                Section { MessageText(text: problem) }
            }
            if adding > 0 {
                WideButton(title: "Add \(adding) codes", id: "addCodes") { model.addCodes(progress) }
            }
        }
        .navigationTitle("Google Authenticator")
    }
}

// MARK: Shared pieces

/// The page's one main button, across its full width.
private struct WideButton: View {
    let title: LocalizedStringKey
    let id: String
    var isEnabled = true
    let action: () -> Void

    var body: some View {
        Section {
            Button(action: action) {
                Text(title)
                    .fontWeight(.semibold)
                    .frame(maxWidth: .infinity)
                    .foregroundStyle(isEnabled ? Color("OnAccent") : Color.secondary)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
            .disabled(!isEnabled)
            .accessibilityIdentifier(id)
            .listRowInsets(EdgeInsets())
            .listRowBackground(Color.clear)
        }
    }
}

/// The login's first letter or digit in a round badge.
struct LetterBadge: View {
    let name: String

    var body: some View {
        Text(verbatim: name.first(where: { $0.isLetter || $0.isNumber }).map { String($0).uppercased() } ?? "•")
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(Color.accentColor)
            .frame(width: 34, height: 34)
            .background(Circle().fill(Color.accentColor.opacity(0.16)))
            .accessibilityHidden(true)
    }
}

struct NameAndAccount: View {
    let name: String
    let account: String

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: name).font(.body).lineLimit(1)
            if !account.isEmpty {
                Text(verbatim: account).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
            }
        }
    }
}

/// The current code and the seconds it has left, at the right of a row.
struct CodeDigits: View {
    let config: TotpConfig?
    /// A code this close to its end is shown in the warning colour.
    private static let lastSeconds = 5

    var body: some View {
        if let config {
            // Just after each whole second, when the code and its seconds change.
            let start = Date(timeIntervalSince1970: Date().timeIntervalSince1970.rounded(.down) + 0.02)
            TimelineView(.periodic(from: start, by: 1)) { context in
                let now = Totp.code(config, at: Int64(context.date.timeIntervalSince1970))
                VStack(alignment: .trailing, spacing: 0) {
                    Text(verbatim: Totp.grouped(now.code)).font(.title3.weight(.semibold).monospacedDigit())
                    Text("\(now.secondsLeft) s")
                        .font(.footnote.monospacedDigit())
                        .foregroundStyle(now.secondsLeft <= Self.lastSeconds ? Color.codeWarning : Color.secondary)
                }
                .fixedSize()
            }
        } else {
            Text("Unreadable").font(.subheadline).foregroundStyle(Color.red)
        }
    }
}

extension Color {
    /// For a code about to change or be replaced: the same warning colours as the other apps.
    static let codeWarning = Color(UIColor { traits in
        traits.userInterfaceStyle == .dark
            ? UIColor(red: 0xE0 / 255, green: 0xA0 / 255, blue: 0x70 / 255, alpha: 1)
            : UIColor(red: 0x8A / 255, green: 0x4B / 255, blue: 0x08 / 255, alpha: 1)
    })
}
