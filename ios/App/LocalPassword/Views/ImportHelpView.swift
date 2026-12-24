import SwiftUI

/// Where each password manager and browser keeps its CSV export: the same steps as on the computer
/// and Android. Each name links to its maker's own help page; the browser opens only on a tap.
struct ImportHelpView: View {
    private struct Steps: Identifiable {
        let name: String
        let steps: LocalizedStringKey
        let help: String
        var id: String { name }
    }

    private let managers = [
        Steps(name: "Chrome",
              steps: "Open the ⋮ menu, then Passwords and autofill, then Google Password Manager. Open its Settings and choose Export passwords.",
              help: "https://support.google.com/chrome/answer/13068232"),
        Steps(name: "Microsoft Edge",
              steps: "Open the … menu, then Passwords. Open the … menu there and choose Export passwords.",
              help: "https://support.microsoft.com/en-us/edge/export-passwords-in-microsoft-edge"),
        Steps(name: "Firefox",
              steps: "Open about:logins, open its … menu, then choose Export Logins (Export Passwords in some versions).",
              help: "https://support.mozilla.org/kb/export-login-data-firefox"),
        Steps(name: "Bitwarden",
              steps: "In the web app, choose Tools, then Export vault, with the .csv file format.",
              help: "https://bitwarden.com/help/export-your-data/"),
        Steps(name: "1Password",
              steps: "On a Mac choose File, then Export. On Windows open the … menu at the top of the sidebar, then Export. Pick the CSV format.",
              help: "https://support.1password.com/export/"),
        Steps(name: "LastPass",
              steps: "In the browser extension choose Account, then Fix a problem yourself, then Export vault items, then Export data for use anywhere.",
              help: "https://community.lastpass.com/kb/articles/40-export-vault-data-from-lastpass-as-a-generic-csv-file%EF%BB%BF"),
        Steps(name: "KeePassXC",
              steps: "Choose Database, then Export, then CSV File.",
              help: "https://keepassxc.org/docs/KeePassXC_UserGuide"),
    ]

    var body: some View {
        Form {
            Section {
                Text("On a computer, export a CSV file from the app you use now. Move it to this iPhone, for example with AirDrop or a cable, then choose Import a CSV file.")
                if AppModel.canExchangeCredentials {
                    Text("If the other app is on this iPhone and can send its logins to another app, choose Local Password there. That needs no file and brings passkeys too.")
                }
            }
            ForEach(managers) { manager in
                Section {
                    Text(manager.steps)
                    if let help = URL(string: manager.help) {
                        Link("Help from \(manager.name)", destination: help)
                    }
                } header: {
                    Text(verbatim: manager.name)
                }
            }
            Section {
                Text("If a menu has moved, look for Export in that app's settings. The export file is not encrypted, so delete it after importing.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .navigationTitle("Import help")
        .navigationBarTitleDisplayMode(.inline)
    }
}
