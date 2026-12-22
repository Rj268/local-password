import CryptoKit
import Foundation

/// Where the vault lives: one encrypted file in the App Group container the app shares with its
/// AutoFill extension (or the app's own Application Support folder without one), with the copy
/// before the last save next to it. Like the Android app, it is left out of iCloud and computer
/// backups; the Export button is how to keep a copy elsewhere.
enum VaultFile {
    /// The folder before the App Group: the app's own Application Support.
    private static var ownDirectory: URL {
        URL.applicationSupportDirectory.appendingPathComponent("Local Password", isDirectory: true)
    }

    static var directory: URL {
        AppGroup.container?.appendingPathComponent("Local Password", isDirectory: true) ?? ownDirectory
    }

    static var url: URL { directory.appendingPathComponent("saved.vault") }
    static var previousURL: URL { directory.appendingPathComponent("previous.vault") }

    static var exists: Bool { FileManager.default.fileExists(atPath: url.path) }

    /// Moves a vault kept in the app's own folder into the shared container, once. Only the app
    /// calls this.
    static func moveIntoSharedContainer() {
        guard AppGroup.container != nil else { return }
        let manager = FileManager.default
        let old = ownDirectory.appendingPathComponent("saved.vault")
        guard manager.fileExists(atPath: old.path), !exists else { return }
        do {
            try write(Array(try Data(contentsOf: old)))
            try? manager.removeItem(at: ownDirectory)
        } catch {
            // The old file stays where it was; the next start tries again.
        }
    }

    static func read() throws -> [UInt8] {
        Array(try Data(contentsOf: url))
    }

    /// The SHA-256 of the file as it is now, so the app can tell when the AutoFill extension
    /// saved a passkey into it; nil when there is no file.
    static func fingerprint() -> [UInt8]? {
        guard let bytes = try? read() else { return nil }
        return Array(SHA256.hash(data: bytes))
    }

    /// Deletes the vault, the copy before the last save and the automatic backups: everything in
    /// the folder, which holds nothing else. Throws when a file could not be deleted.
    static func deleteAll() throws {
        let manager = FileManager.default
        for folder in [directory, ownDirectory] where manager.fileExists(atPath: folder.path) {
            try manager.removeItem(at: folder)
        }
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
