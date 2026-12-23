import LocalPasswordKit
import SwiftUI

/// Random passwords or word passphrases. With `onUse`, it fills a login's password.
struct GeneratorView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let onUse: ((String) -> Void)?
    /// In the tab bar: no Done button, and Save to Vault instead of Use this password.
    var inTab = false

    private enum Kind: String, CaseIterable {
        case characters = "Characters", words = "Words"

        var title: LocalizedStringKey {
            switch self {
            case .characters: "Characters"
            case .words: "Words"
            }
        }
    }

    @AppStorage("generator.kind") private var kind = Kind.characters
    @AppStorage("generator.length") private var length = 20
    @AppStorage("generator.uppercase") private var uppercase = true
    @AppStorage("generator.lowercase") private var lowercase = true
    @AppStorage("generator.digits") private var digits = true
    @AppStorage("generator.symbols") private var symbols = true
    @AppStorage("generator.avoidAmbiguous") private var avoidAmbiguous = false
    @AppStorage("generator.excluded") private var excluded = ""
    @AppStorage("generator.words") private var wordCount = Generator.defaultWords
    @AppStorage("generator.separator") private var separator = "-"
    @AppStorage("generator.capitalize") private var capitalize = false
    @State private var value = ""
    @State private var bits = 0.0
    @State private var problem: String?
    @State private var copied = false
    @State private var naming = false
    @State private var saveName = ""
    @State private var saveError: String?
    @State private var savedName: String?

    var body: some View {
        Form {
            Section {
                Picker("Kind", selection: $kind) {
                    ForEach(Kind.allCases, id: \.self) { Text($0.title).tag($0) }
                }
                .pickerStyle(.segmented)
            }
            Section {
                Text(value.isEmpty ? " " : value)
                    .font(.title3.monospaced())
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityLabel("Generated: \(value)")
                    .accessibilityIdentifier("generatedValue")
                    .accessibilityValue(value)
                ProgressView(value: Generator.meterFraction(bits))
                    .tint(bits >= Generator.strongBits ? Color.accentColor : .orange)
                Text("\(Generator.tier(bits).title), about \(Int(bits.rounded())) bits")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } footer: {
                MessageText(text: problem)
            }
            Section {
                Button("Generate again", action: generate)
                Button(copied ? "Copied" : "Copy") {
                    model.copy(value)
                    copied = true
                }
                .disabled(value.isEmpty)
                if let onUse {
                    Button("Use this password") { onUse(value) }
                        .accessibilityIdentifier("usePassword")
                        .disabled(value.isEmpty)
                }
                if inTab {
                    Button("Save to Vault") {
                        saveName = ""
                        naming = true
                    }
                    .accessibilityIdentifier("saveToVault")
                    .disabled(value.isEmpty || model.isReadOnly)
                }
            }
            if kind == .characters {
                Section("Characters") {
                    Stepper("Length: \(length)", value: $length, in: 8...128)
                    Toggle("Uppercase (A–Z)", isOn: $uppercase)
                    Toggle("Lowercase (a–z)", isOn: $lowercase)
                    Toggle("Digits (0–9)", isOn: $digits)
                    Toggle("Symbols (!@#…)", isOn: $symbols)
                    Toggle("Avoid look-alikes (0 O o 1 l I |)", isOn: $avoidAmbiguous)
                    LabeledContent("Also exclude") {
                        TextField("None", text: $excluded)
                            .multilineTextAlignment(.trailing)
                            .font(.body.monospaced())
                            .autocorrectionDisabled()
                            .textInputAutocapitalization(.never)
                            .accessibilityLabel("Also exclude")
                            .accessibilityIdentifier("alsoExclude")
                    }
                }
            } else {
                Section("Words") {
                    Stepper("Words: \(wordCount)", value: $wordCount, in: 3...12)
                    Picker("Between words", selection: $separator) {
                        Text("Hyphen").tag("-")
                        Text("Space").tag(" ")
                        Text("Underscore").tag("_")
                        Text("Period").tag(".")
                    }
                    Toggle("Capitalize words", isOn: $capitalize)
                }
            }
        }
        .navigationTitle("Password generator")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if !inTab {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        .alert("Name this password", isPresented: $naming) {
            TextField("Email, bank, router", text: $saveName)
                .accessibilityIdentifier("saveName")
            Button("Save", action: save)
            Button("Cancel", role: .cancel) { saveName = "" }
        }
        .alert("Not saved", isPresented: Binding(get: { saveError != nil }, set: { if !$0 { saveError = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(saveError ?? "")
        }
        .safeAreaInset(edge: .bottom) {
            if let savedName {
                SavedBanner(name: savedName) {
                    self.savedName = nil
                    model.vaultPath = [savedName]
                    model.tab = .vault
                } onClose: {
                    self.savedName = nil
                }
                .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .animation(.default, value: savedName)
        .task(id: savedName) {
            guard savedName != nil else { return }
            try? await Task.sleep(for: .seconds(6))
            savedName = nil
        }
        .onAppear(perform: generate)
        .onChange(of: settingsKey) { _, _ in generate() }
    }

    /// Saves under the typed name, then starts the next password with an empty name.
    private func save() {
        let name = saveName
        saveName = ""
        do {
            savedName = try model.saveGenerated(name: name, password: value)
            generate()
        } catch {
            saveError = error.displayText
        }
    }

    /// Any change to the options makes a new value.
    private var settingsKey: String {
        "\(kind)\(length)\(uppercase)\(lowercase)\(digits)\(symbols)\(avoidAmbiguous)\(excluded)\(wordCount)\(separator)\(capitalize)"
    }

    private func generate() {
        copied = false
        do {
            if kind == .characters {
                let pool = try Generator.characterPool(uppercase: uppercase, lowercase: lowercase, digits: digits,
                                                       symbols: symbols, excludeAmbiguous: avoidAmbiguous,
                                                       excluded: excluded)
                value = try Generator.password(length: length, pool: pool)
                bits = Generator.characterBits(length: length, pool: pool)
            } else {
                value = try Generator.passphrase(wordCount: wordCount, separator: separator, capitalize: capitalize)
                bits = Generator.passphraseBits(wordCount: wordCount)
            }
            problem = nil
        } catch {
            value = ""
            bits = 0
            problem = error.displayText
        }
    }
}

/// "Saved as …" with View, shown after Save to Vault, as on Android.
struct SavedBanner: View {
    let name: String
    let onView: () -> Void
    let onClose: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Text("Saved as \(name).")
                .lineLimit(2)
            Spacer(minLength: 0)
            Button("View", action: onView)
                .bold()
                .accessibilityIdentifier("viewSaved")
            Button(action: onClose) {
                Image(systemName: "xmark")
            }
            .accessibilityLabel("Close")
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
        .padding(.horizontal, 16)
        .padding(.bottom, 8)
    }
}
