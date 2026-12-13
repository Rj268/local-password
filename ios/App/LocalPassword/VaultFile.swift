import Foundation

/// Where the vault lives: one encrypted file in the app's own Application Support folder,
/// with the copy before the last save next to it. Like the Android app, it is left out of
/// iCloud and computer backups; the Export button is how to keep a copy elsewhere.
enum VaultFile {
    static var directory: URL {
        URL.applicationSupportDirectory.appendingPathComponent("Local Password", isDirectory: true)
    }

    static var url: URL { directory.appendingPathComponent("saved.vault") }
    static var previousURL: URL { directory.appendingPathComponent("previous.vault") }

    static var exists: Bool { FileManager.default.fileExists(atPath: url.path) }

    static func read() throws -> [UInt8] {
        Array(try Data(contentsOf: url))
    }

    /// Replaces the vault in one step, keeping the copy it replaces. The file can only be
    /// read while the iPhone is unlocked.
    static func write(_ bytes: [UInt8]) throws {
        let manager = FileManager.default
        try manager.createDirectory(at: directory, withIntermediateDirectories: true)
        var folder = directory
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? folder.setResourceValues(values)
        if manager.fileExists(atPath: url.path) {
            try? manager.removeItem(at: previousURL)
            try? manager.copyItem(at: url, to: previousURL)
        }
        try Data(bytes).write(to: url, options: [.atomic, .completeFileProtection])
    }
}
