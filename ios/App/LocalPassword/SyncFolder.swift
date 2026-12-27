import Foundation
import LocalPasswordKit

/// The sync folder the person chose in Files (iCloud Drive, a Syncthing folder or another
/// provider), kept as a bookmark so the app can open it again after a restart, and this
/// device's sync settings. Each device writes its own encrypted file there.
enum SyncFolder {
    private static let bookmarkKey = "syncFolderBookmark"
    private static let deviceKey = "syncDevice"
    private static let writtenKey = "syncWritten"
    private static let defaults = UserDefaults.standard

    static var isChosen: Bool { defaults.data(forKey: bookmarkKey) != nil }

    private static let wifiKey = "syncOverWifi"

    /// Sync over Wi-Fi: the copies from the other devices are kept in a private folder,
    /// merged like a sync folder. One or the other is on, never both.
    static var wifiOn: Bool {
        get { defaults.bool(forKey: wifiKey) }
        set { defaults.set(newValue, forKey: wifiKey) }
    }

    private static var wifiFolderURL: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("wifi-sync", isDirectory: true)
    }

    /// The private folder if Sync over Wi-Fi was ever on, without making it.
    static var existingWifiFolder: URL? {
        FileManager.default.fileExists(atPath: wifiFolderURL.path) ? wifiFolderURL : nil
    }

    /// The private folder, made on first use and left out of device backups (it holds
    /// copies the other devices send again).
    static var wifiFolder: URL {
        var url = wifiFolderURL
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
        return url
    }

    /// Remembers a folder from the folder picker. Returns whether it is the folder already chosen.
    @discardableResult
    static func remember(_ url: URL) throws -> Bool {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let same = Self.url()?.standardizedFileURL.path == url.standardizedFileURL.path
        defaults.set(try url.bookmarkData(), forKey: bookmarkKey)
        return same
    }

    static func forget() {
        defaults.removeObject(forKey: bookmarkKey)
    }

    /// Forgets the folder, this device's ID and sync history, and deletes the private Wi-Fi copies.
    /// Files in a chosen sync folder stay: the other devices use them.
    static func reset() {
        for key in [bookmarkKey, deviceKey, writtenKey, wifiKey] { defaults.removeObject(forKey: key) }
        try? FileManager.default.removeItem(at: wifiFolder)
    }

    /// The chosen folder, or nil when there is none or iOS can no longer find it.
    static func url() -> URL? {
        guard let data = defaults.data(forKey: bookmarkKey) else { return nil }
        var stale = false
        guard let url = try? URL(resolvingBookmarkData: data, bookmarkDataIsStale: &stale) else { return nil }
        if stale {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            if let fresh = try? url.bookmarkData() { defaults.set(fresh, forKey: bookmarkKey) }
        }
        return url
    }

    static var settings: SyncSettings {
        get {
            let device = defaults.string(forKey: deviceKey) ?? ""
            let valid = device.range(of: "^[0-9a-f]{16}$", options: .regularExpression) != nil
            return SyncSettings(device: valid ? device : "", written: defaults.string(forKey: writtenKey) ?? "")
        }
        set {
            defaults.set(newValue.device, forKey: deviceKey)
            defaults.set(newValue.written, forKey: writtenKey)
        }
    }
}
