import SwiftUI

struct WelcomeView: View {
    @State private var importing = false
    @State private var fileToOpen: PickedFile?
    @State private var receiving = false
    @State private var joining = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 24) {
                Spacer()
                Image(systemName: "lock.shield")
                    .font(.system(size: 72))
                    .foregroundStyle(.tint)
                    .accessibilityHidden(true)
                Text("Local Password")
                    .font(.largeTitle.bold())
                Text("Your logins stay in an encrypted vault on this iPhone. No account, no server, no tracking.")
                    .multilineTextAlignment(.center)
                    .foregroundStyle(.secondary)
                Spacer()
                NavigationLink {
                    CreateVaultView()
                } label: {
                    Text("Create a vault").frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .accessibilityIdentifier("createVault")
                Button {
                    importing = true
                } label: {
                    Text("Open a vault file").frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
                .accessibilityIdentifier("openVaultFile")
                Button {
                    receiving = true
                } label: {
                    Text("Receive over Wi-Fi").frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
                .accessibilityIdentifier("receiveVault")
                Button {
                    joining = true
                } label: {
                    Text("Join my other devices").frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
                .accessibilityIdentifier("joinDevices")
                Text("Open a vault from the computer or Android app, sent by AirDrop, saved in Files, or sent over Wi-Fi. Or join the vault your other devices share through a sync folder.")
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                    .foregroundStyle(.secondary)
            }
            .padding()
            .fileImporter(isPresented: $importing, allowedContentTypes: [.localPasswordVault, .data]) { result in
                if case .success(let url) = result { fileToOpen = PickedFile(url: url) }
            }
            .sheet(item: $fileToOpen) { picked in
                OpenVaultFileView(url: picked.url)
            }
            .sheet(isPresented: $receiving) {
                ReceiveVaultView()
            }
            .sheet(isPresented: $joining) {
                JoinDevicesView()
            }
        }
    }
}

/// A file chosen in the Files picker, for the sheet that opens it.
struct PickedFile: Identifiable {
    let url: URL
    var id: String { url.absoluteString }
}
