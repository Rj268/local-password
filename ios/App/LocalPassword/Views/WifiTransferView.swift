import LocalPasswordKit
import SwiftUI

/// Offers this iPhone's encrypted vault to another device on the same Wi-Fi for two minutes.
/// The other device types the address and the pairing code shown here.
struct SendVaultView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var offer: VaultTransfer.Offer?
    @State private var status: String?
    @State private var error: String?
    @State private var timedOut: String?

    var body: some View {
        NavigationStack {
            Form {
                if let offer {
                    Section {
                        LabeledContent("Pairing code") {
                            Text(offer.code)
                                .font(.title.monospacedDigit().bold())
                                .accessibilityIdentifier("pairingCode")
                        }
                        LabeledContent("Address", value: offer.whereToConnect)
                    } footer: {
                        Text("On the other device, choose Receive vault, then type this address and pairing code. Both devices need the same Wi-Fi. The passphrase stays on this iPhone.")
                    }
                }
                Section {
                    if offer != nil && status == nil && error == nil {
                        HStack(spacing: 12) {
                            ProgressView()
                            Text("Waiting for the other device…")
                        }
                    }
                    MessageText(text: status, isError: false)
                    MessageText(text: error)
                }
            }
            .navigationTitle("Send vault")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
            .task { await run() }
            .onDisappear { offer?.stop() }
            .alert(
                "The offer timed out",
                isPresented: Binding(get: { timedOut != nil }, set: { if !$0 { timedOut = nil } })
            ) {
                Button("OK") { dismiss() }
            } message: {
                Text(timedOut ?? "")
            }
        }
    }

    private func run() async {
        do {
            let started = try VaultTransfer.Offer(payload: try VaultFile.read())
            try started.start()
            offer = started
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 300_000_000)
                if started.sent {
                    model.recordCopy()
                    Diagnostics.shared.note(.sendVault)
                    status = String(localized: "Sent. The other device opens it with this vault's passphrase or recovery key.")
                    return
                }
                if started.expired {
                    started.stop()
                    offer = nil
                    timedOut = started.failure?.displayText
                    return
                }
                if let failure = started.failure {
                    error = failure.displayText
                    return
                }
                if !started.isOpen {
                    return
                }
            }
        } catch {
            self.error = error.displayText
        }
    }
}

/// Receives a vault another device offers over Wi-Fi, then asks for its passphrase or
/// recovery key before it becomes this iPhone's vault.
struct ReceiveVaultView: View {
    @Environment(\.dismiss) private var dismiss
    var replacing = false
    @State private var address = ""
    @State private var code = ""
    @State private var working = false
    @State private var error: String?
    @State private var received: PickedFile?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Address, such as 192.168.1.20:51234", text: $address)
                        .keyboardType(.numbersAndPunctuation)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .accessibilityIdentifier("transferAddress")
                    TextField("Pairing code", text: $code)
                        .keyboardType(.numberPad)
                        .textContentType(.oneTimeCode)
                        .accessibilityIdentifier("transferCode")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("On the other device, choose Send vault. Type the address and the 6-digit code it shows. Both devices need the same Wi-Fi. The passphrase is not sent.")
                        MessageText(text: error)
                    }
                }
            }
            .navigationTitle("Receive vault")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if working {
                        ProgressView()
                    } else {
                        Button("Receive", action: receive).disabled(address.isEmpty || code.isEmpty)
                    }
                }
            }
            .interactiveDismissDisabled(working)
            .coveredSheet(item: $received, onDismiss: finish) { file in
                OpenVaultFileView(url: file.url, replacing: replacing, received: true)
            }
        }
    }

    private static var receivedFile: URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("Received.vault")
    }

    private func receive() {
        guard !working else { return }
        working = true
        error = nil
        let code = code, address = address
        Task {
            do {
                let bytes = try await Task.detached(priority: .userInitiated) {
                    try VaultTransfer.receive(code: code, address: address)
                }.value
                try Data(bytes).write(to: Self.receivedFile, options: [.atomic, .completeFileProtection])
                received = PickedFile(url: Self.receivedFile)
            } catch {
                self.error = error.displayText
            }
            working = false
        }
    }

    /// The received file is only needed until it is opened or the person cancels; an offer
    /// sends once, so a new transfer starts from the other device again.
    private func finish() {
        try? FileManager.default.removeItem(at: Self.receivedFile)
        dismiss()
    }
}
