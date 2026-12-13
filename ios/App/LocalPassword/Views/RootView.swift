import LocalPasswordKit
import SwiftUI

struct RootView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        ZStack {
            switch model.screen {
            case .welcome:
                WelcomeView()
            case .locked:
                UnlockView()
            case .unlocked:
                VaultListView()
            }
            if model.hidesContent {
                PrivacyCover()
            }
        }
        .sheet(item: $model.openedFile) { picked in
            OpenVaultFileView(url: picked.url, replacing: model.screen != .welcome)
        }
    }
}

/// Shown in the app switcher, so the logins are not in the snapshot.
struct PrivacyCover: View {
    var body: some View {
        ZStack {
            Color(.systemBackground).ignoresSafeArea()
            Image(systemName: "lock.fill")
                .font(.system(size: 48))
                .foregroundStyle(.secondary)
                .accessibilityLabel("Local Password")
        }
    }
}

/// A message under a form, in red for problems.
struct MessageText: View {
    let text: String?
    var isError = true

    var body: some View {
        if let text, !text.isEmpty {
            Text(text)
                .font(.callout)
                .foregroundStyle(isError ? Color.red : Color.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

extension Error {
    /// The text to show for an error: the vault's own wording where there is one.
    var displayText: String {
        if let vault = self as? LocalPasswordKit.VaultError { return KitText.translate(vault.message) }
        return localizedDescription
    }
}
