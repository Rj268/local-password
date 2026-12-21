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
        .onChange(of: model.screen) { _, screen in
            if screen == .unlocked, model.pendingImportToken != nil {
                Task { await model.runPendingImport() }
            }
        }
        .alert("Logins from another app", isPresented: Binding(
            get: { model.transferMessage != nil },
            set: { if !$0 { model.transferMessage = nil } }
        )) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(model.transferMessage ?? "")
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
