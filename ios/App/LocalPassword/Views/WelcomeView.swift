import SwiftUI

struct WelcomeView: View {
    @State private var importing = false
    @State private var fileToOpen: PickedFile?
    @State private var receiving = false
    @State private var joining = false
    @State private var choosingJoin = false
    @State private var joiningWifi = false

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
                    // White on the light green of dark mode is too faint to read.
                    Text("Create a vault").frame(maxWidth: .infinity)
                        .foregroundStyle(Color("OnAccent"))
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
                    choosingJoin = true
                } label: {
                    Text("Join my other devices").frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
                .accessibilityIdentifier("joinDevices")
                .confirmationDialog("Join my other devices", isPresented: $choosingJoin, titleVisibility: .visible) {
                    Button("Over Wi-Fi") { joiningWifi = true }
                    Button("With a sync folder") { joining = true }
                    Button("Cancel", role: .cancel) {}
                } message: {
                    Text("Over Wi-Fi: on a device that has your vault, choose Add a device in Settings, then type the 6-digit code it shows. With a sync folder: choose the folder your other devices share through iCloud Drive, Syncthing or a similar app.")
                }
                Text("Open a vault from the computer or Android app, sent by AirDrop, saved in Files, or sent over Wi-Fi. Or join the vault your other devices share through a sync folder.")
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                    .foregroundStyle(.secondary)
            }
            .padding()
            .fileImporter(isPresented: $importing, allowedContentTypes: [.localPasswordVault, .data]) { result in
                if case .success(let url) = result { fileToOpen = PickedFile(url: url) }
            }
            .coveredSheet(item: $fileToOpen) { picked in
                OpenVaultFileView(url: picked.url)
            }
            .coveredSheet(isPresented: $receiving) {
                ReceiveVaultView()
            }
            .coveredSheet(isPresented: $joining) {
                JoinDevicesView()
            }
            .coveredSheet(isPresented: $joiningWifi) {
                JoinWifiView()
            }
        }
    }
}

/// A file chosen in the Files picker, for the sheet that opens it.
struct PickedFile: Identifiable {
    let url: URL
    var id: String { url.absoluteString }
}
