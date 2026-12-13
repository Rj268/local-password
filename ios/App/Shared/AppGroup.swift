import Foundation

/// The app and its AutoFill extension share the vault through this App Group. Without the
/// entitlement (an unsigned Simulator build) there is no shared container, and the app keeps
/// the vault in its own folder as before.
enum AppGroup {
    static let identifier = "group.app.localpassword"

    static var container: URL? {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: identifier)
    }
}
