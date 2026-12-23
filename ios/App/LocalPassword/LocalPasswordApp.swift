import SwiftUI

@main
struct LocalPasswordApp: App {
    @State private var model = AppModel()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .onChange(of: scenePhase) { _, phase in model.scenePhaseChanged(phase) }
                .onOpenURL { url in
                    if url.isFileURL { model.openedFile = PickedFile(url: url) }
                }
                .modifier(ReceivesCredentialExchange(model: model))
                .modifier(FollowsAppearance())
                .onAppear { Diagnostics.shared.start() }
        }
    }
}
