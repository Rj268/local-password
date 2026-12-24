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
                MainTabView()
            }
            if model.hidesContent {
                PrivacyCover()
            }
        }
        // The app's own green for switches, buttons and the strength bar, not the iPhone's bright system green.
        .tint(Color.accentColor)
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
        .background {
            // On its own view: two alerts on one view hide each other.
            Color.clear.alert("Website code", isPresented: Binding(
                get: { model.codeAlert != nil },
                set: { if !$0 { model.codeAlert = nil } }
            )) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(model.codeAlert ?? "")
            }
        }
    }
}

/// Vault, Create, Checkup and Settings along the bottom, as the Android app and the computer's side strip.
struct MainTabView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        TabView(selection: $model.tab) {
            VaultListView()
                .tabItem { Label("Vault", systemImage: "key") }
                .tag(AppModel.Tab.vault)
            NavigationStack { GeneratorView(onUse: nil, inTab: true) }
                .tabItem { Label("Create", systemImage: "wand.and.stars") }
                .tag(AppModel.Tab.create)
            NavigationStack { CheckupView(inTab: true) }
                .tabItem { Label("Checkup", systemImage: "checkmark.shield") }
                .tag(AppModel.Tab.checkup)
            SettingsView(inTab: true)
                .tabItem { Label("Settings", systemImage: "gear") }
                .tag(AppModel.Tab.settings)
        }
        .sheet(isPresented: Binding(
            get: { model.codeStep != nil },
            set: { if !$0 { model.cancelAddingCode() } }
        )) {
            AddCodeView(step: model.codeStep ?? .scan(ExportProgress()))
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
