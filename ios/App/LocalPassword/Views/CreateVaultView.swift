import LocalPasswordKit
import SwiftUI

/// Choose a passphrase, write down the recovery key, then type two of its words back.
struct CreateVaultView: View {
    @Environment(AppModel.self) private var model
    private enum Step { case passphrase, recovery, check }

    @State private var step = Step.passphrase
    @State private var passphrase = ""
    @State private var again = ""
    @State private var showPassphrase = false
    @State private var recoveryKey = ""
    @State private var positions: [Int] = []
    @State private var answers = ["", ""]
    @State private var working = false
    @State private var error: String?

    var body: some View {
        Form {
            switch step {
            case .passphrase: passphraseStep
            case .recovery: recoveryStep
            case .check: checkStep
            }
        }
        .navigationTitle("Create a vault")
        .navigationBarTitleDisplayMode(.inline)
        .navigationBarBackButtonHidden(working)
    }

    // MARK: Passphrase

    private var problem: String? { PassphrasePolicy.problem(passphrase).map(KitText.translate) }

    @ViewBuilder private var passphraseStep: some View {
        Section {
            Text("The passphrase unlocks the vault. Nobody can reset it, so pick one you will remember. Four or more random words work well.")
                .foregroundStyle(.secondary)
        }
        Section {
            Group {
                if showPassphrase {
                    TextField("Passphrase", text: $passphrase).accessibilityIdentifier("passphrase")
                    TextField("Type it again", text: $again).accessibilityIdentifier("passphraseAgain")
                } else {
                    SecureField("Passphrase", text: $passphrase).accessibilityIdentifier("passphrase")
                    SecureField("Type it again", text: $again).accessibilityIdentifier("passphraseAgain")
                }
            }
            .textContentType(.newPassword)
            .autocorrectionDisabled()
            .textInputAutocapitalization(.never)
            Toggle("Show passphrase", isOn: $showPassphrase)
            Button("Suggest a passphrase") {
                if let suggestion = try? Generator.passphrase(wordCount: Generator.defaultWords) {
                    passphrase = suggestion
                    again = suggestion
                    showPassphrase = true
                }
            }
            .accessibilityIdentifier("suggestPassphrase")
        } footer: {
            VStack(alignment: .leading, spacing: 4) {
                if let rating = PassphrasePolicy.rating(passphrase) {
                    Text("\(rating.rating.title): about \(Int(rating.bits.rounded())) bits (estimate).")
                }
                if !passphrase.isEmpty, let problem {
                    MessageText(text: problem)
                } else if !again.isEmpty && again != passphrase {
                    MessageText(text: String(localized: "The two passphrases are different."))
                }
            }
        }
        Section {
            Button("Continue") {
                recoveryKey = (try? Generator.recoveryKey()) ?? ""
                positions = RecoveryCheck.positions()
                answers = ["", ""]
                step = .recovery
            }
            .accessibilityIdentifier("continue")
            .disabled(problem != nil || passphrase != again || Generator.wordlist.isEmpty)
        }
    }

    // MARK: Recovery key

    private var recoveryWords: [String] { recoveryKey.split(separator: " ").map(String.init) }

    @ViewBuilder private var recoveryStep: some View {
        Section {
            Text("This is your recovery key. It opens the vault if you forget the passphrase. Write the eight words on paper and keep it somewhere safe. It is shown only once.")
        }
        Section("Recovery key") {
            Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 8) {
                ForEach(0..<4, id: \.self) { row in
                    GridRow {
                        word(row)
                        word(row + 4)
                    }
                }
            }
            .padding(.vertical, 4)
        }
        Section {
            Button("I wrote it down") { step = .check }
                .accessibilityIdentifier("wroteItDown")
            Button("Back", role: .cancel) { step = .passphrase }
        }
    }

    private func word(_ index: Int) -> some View {
        HStack(spacing: 6) {
            Text("\(index + 1).").foregroundStyle(.secondary).monospacedDigit()
            Text(index < recoveryWords.count ? recoveryWords[index] : "").font(.body.monospaced())
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("recoveryWord-\(index)")
        .accessibilityValue(index < recoveryWords.count ? recoveryWords[index] : "")
    }

    // MARK: Check

    private var firstWord: Int { positions.first.map { $0 + 1 } ?? 1 }
    private var secondWord: Int { positions.last.map { $0 + 1 } ?? 2 }

    @ViewBuilder private var checkStep: some View {
        Section {
            Text("To check you have the recovery key, type word \(firstWord) and word \(secondWord) from what you wrote down.")
                .accessibilityIdentifier("checkPrompt")
                .accessibilityValue(positions.map { String($0 + 1) }.joined(separator: " "))
        }
        Section {
            ForEach(positions.indices, id: \.self) { index in
                TextField("Word \(positions[index] + 1)", text: $answers[index])
                    .accessibilityIdentifier("answer-\(index)")
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
            }
        } footer: {
            MessageText(text: error)
        }
        Section {
            if working {
                HStack {
                    ProgressView()
                    Text("Creating the vault…").padding(.leading, 8)
                }
            } else {
                Button("Create vault", action: create)
                    .accessibilityIdentifier("createVaultButton")
                    .disabled(answers.contains { $0.trimmingCharacters(in: .whitespaces).isEmpty })
                Button("Show the recovery key again") { step = .recovery }
            }
        }
    }

    private func create() {
        guard RecoveryCheck.matches(recoveryKey: recoveryKey, positions: positions, answers: answers) else {
            error = String(localized: "Those words do not match the recovery key. Check what you wrote down.")
            return
        }
        working = true
        error = nil
        Task {
            do {
                try await model.create(passphrase: passphrase, recoveryKey: recoveryKey)
            } catch {
                self.error = error.displayText
            }
            working = false
        }
    }
}
