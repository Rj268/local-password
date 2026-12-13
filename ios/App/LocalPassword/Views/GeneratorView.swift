import LocalPasswordKit
import SwiftUI

/// Random passwords or word passphrases. With `onUse`, it fills a login's password.
struct GeneratorView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let onUse: ((String) -> Void)?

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
    @AppStorage("generator.words") private var wordCount = Generator.defaultWords
    @AppStorage("generator.separator") private var separator = "-"
    @AppStorage("generator.capitalize") private var capitalize = false
    @State private var value = ""
    @State private var bits = 0.0
    @State private var problem: String?
    @State private var copied = false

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
                    .tint(bits >= Generator.strongBits ? .green : .orange)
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
            }
            if kind == .characters {
                Section("Characters") {
                    Stepper("Length: \(length)", value: $length, in: 8...128)
                    Toggle("Uppercase (A–Z)", isOn: $uppercase)
                    Toggle("Lowercase (a–z)", isOn: $lowercase)
                    Toggle("Digits (0–9)", isOn: $digits)
                    Toggle("Symbols (!@#…)", isOn: $symbols)
                    Toggle("Avoid look-alikes (0 O o 1 l I |)", isOn: $avoidAmbiguous)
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
            ToolbarItem(placement: .cancellationAction) {
                Button("Done") { dismiss() }
            }
        }
        .onAppear(perform: generate)
        .onChange(of: settingsKey) { _, _ in generate() }
    }

    /// Any change to the options makes a new value.
    private var settingsKey: String {
        "\(kind)\(length)\(uppercase)\(lowercase)\(digits)\(symbols)\(avoidAmbiguous)\(wordCount)\(separator)\(capitalize)"
    }

    private func generate() {
        copied = false
        do {
            if kind == .characters {
                let pool = try Generator.characterPool(uppercase: uppercase, lowercase: lowercase, digits: digits,
                                                       symbols: symbols, excludeAmbiguous: avoidAmbiguous)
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
