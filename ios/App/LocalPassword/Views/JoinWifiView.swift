import LocalPasswordKit
import SwiftUI

/// Add a device: offers this iPhone's encrypted vault to a new device on the same Wi-Fi. The new
/// device finds it by itself and types only the code shown here.
struct AddDeviceView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var offer: WifiJoin.DeviceOffer?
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
                        if !offer.announced {
                            LabeledContent("Address", value: offer.whereToConnect)
                        }
                    } footer: {
                        if offer.announced {
                            Text("On the new device, choose Join my other devices, then Over Wi-Fi, and enter this code. Both devices need the same Wi-Fi. The passphrase stays on this iPhone.")
                        } else {
                            Text("This iPhone cannot announce itself on the network. On the new device, use Receive vault and type this address instead.")
                        }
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
            .navigationTitle("Add a device")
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
            let started = try WifiJoin.DeviceOffer(
                payload: try VaultFile.read(),
                discovery: BonjourDiscovery(serviceType: WifiSyncProtocol.joinServiceType)
            )
            try started.start()
            offer = started
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 300_000_000)
                if started.sent {
                    model.recordCopy()
                    Diagnostics.shared.note(.sendVault)
                    model.setWifiSync(true)
                    status = String(localized: "The vault was sent. When the new device unlocks it, Sync over Wi-Fi keeps them in step.")
                    started.stop()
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
                if !started.offer.isOpen {
                    return
                }
            }
        } catch {
            self.error = error.displayText
        }
    }
}

/// Join over Wi-Fi: gets the vault from a device showing Add a device, with only its code, then
/// asks for its passphrase or recovery key before it becomes this iPhone's vault. Sync over Wi-Fi
/// then turns on.
struct JoinWifiView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var code = ""
    @State private var working = false
    @State private var error: String?
    @State private var received: PickedFile?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Pairing code", text: $code)
                        .keyboardType(.numberPad)
                        .textContentType(.oneTimeCode)
                        .accessibilityIdentifier("joinCode")
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("On a device that has your vault, open Settings and choose Add a device. Type the code it shows. Both devices need the same Wi-Fi. The passphrase is not sent.")
                        if working {
                            Text("Looking for the device that shows the code.")
                        }
                        MessageText(text: error)
                    }
                }
            }
            .navigationTitle("Join over Wi-Fi")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if working {
                        ProgressView()
                    } else {
                        Button("Join", action: join).disabled(code.isEmpty)
                    }
                }
            }
            .interactiveDismissDisabled(working)
            .coveredSheet(item: $received, onDismiss: finish) { file in
                OpenVaultFileView(url: file.url, received: true)
            }
        }
    }

    private static var receivedFile: URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("Joined.vault")
    }

    private func join() {
        guard !working else { return }
        working = true
        error = nil
        let code = code
        Task {
            do {
                let bytes = try await Task.detached(priority: .userInitiated) {
                    try WifiJoin.join(code: code, discovery: {
                        BonjourDiscovery(serviceType: WifiSyncProtocol.joinServiceType)
                    })
                }.value
                try Data(bytes).write(to: Self.receivedFile, options: [.atomic, .completeFileProtection])
                // The vault is kept only once its passphrase opens it; then Sync over Wi-Fi turns on.
                model.joinTurnsOnWifiSync = true
                received = PickedFile(url: Self.receivedFile)
            } catch {
                self.error = error.displayText
            }
            working = false
        }
    }

    private func finish() {
        model.joinTurnsOnWifiSync = false
        try? FileManager.default.removeItem(at: Self.receivedFile)
        dismiss()
    }
}
