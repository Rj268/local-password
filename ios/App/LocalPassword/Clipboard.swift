import UIKit
import UniformTypeIdentifiers

/// Copies stay on this iPhone (no Universal Clipboard) and expire on their own.
enum Clipboard {
    static let choices = [0, 15, 30, 60]
    static let defaultSeconds = 30
    private static var lastChange: Int?

    static func copy(_ text: String, clearAfter seconds: Int) {
        var options: [UIPasteboard.OptionsKey: Any] = [.localOnly: true]
        if seconds > 0 { options[.expirationDate] = Date().addingTimeInterval(TimeInterval(seconds)) }
        UIPasteboard.general.setItems([[UTType.utf8PlainText.identifier: text]], options: options)
        lastChange = UIPasteboard.general.changeCount
    }

    /// Clears the clipboard on lock, but only if it still holds what this app put there.
    static func clearIfOurs() {
        guard let change = lastChange, UIPasteboard.general.changeCount == change else { return }
        UIPasteboard.general.items = []
        lastChange = nil
    }
}
