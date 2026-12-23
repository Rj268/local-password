import SwiftUI
import UIKit

/// Light, dark, or the iPhone's own setting. Set on the windows, so sheets and alerts follow too.
enum Appearance: String, CaseIterable {
    case light, dark, system

    static let key = "appearance"

    private var style: UIUserInterfaceStyle {
        switch self {
        case .light: .light
        case .dark: .dark
        case .system: .unspecified
        }
    }

    @MainActor
    func apply() {
        for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
            for window in scene.windows { window.overrideUserInterfaceStyle = style }
        }
    }
}

/// Applies the chosen appearance when the app opens, comes back, and when the choice changes.
struct FollowsAppearance: ViewModifier {
    @AppStorage(Appearance.key) private var appearance = Appearance.system
    @Environment(\.scenePhase) private var scenePhase

    func body(content: Content) -> some View {
        content
            .onAppear { appearance.apply() }
            .onChange(of: appearance) { _, chosen in chosen.apply() }
            .onChange(of: scenePhase) { _, _ in appearance.apply() }
    }
}
