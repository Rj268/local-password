import SwiftUI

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

/// Puts the cover over a view while the app is inactive or in the background. It only follows
/// `hidesContent`, so it goes away as soon as the app is active again, for example after Face ID.
private struct CoveredWhileAway: ViewModifier {
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        content.overlay {
            if model.hidesContent {
                PrivacyCover()
            }
        }
    }
}

extension View {
    func coveredWhileAway() -> some View {
        modifier(CoveredWhileAway())
    }

    /// `sheet`, with the privacy cover. A sheet is drawn above the view that opens it, and above
    /// that view's cover, so each sheet needs its own. Use these for every sheet, also one opened
    /// from another sheet: tests/test_ios.py refuses a plain `.sheet`.
    func coveredSheet<Content: View>(
        isPresented: Binding<Bool>, @ViewBuilder content: @escaping () -> Content
    ) -> some View {
        sheet(isPresented: isPresented) { content().coveredWhileAway() }
    }

    func coveredSheet<Item: Identifiable, Content: View>(
        item: Binding<Item?>, onDismiss: (() -> Void)? = nil,
        @ViewBuilder content: @escaping (Item) -> Content
    ) -> some View {
        sheet(item: item, onDismiss: onDismiss) { content($0).coveredWhileAway() }
    }
}
