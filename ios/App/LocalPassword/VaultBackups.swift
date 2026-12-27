import Foundation
import LocalPasswordKit

/// Copies of the vault file kept on this iPhone, as VaultBackups.kt does on Android: one a day
/// before the first change, and one before each import, merge or restore. Ten of each kind are
/// kept. They are encrypted like the vault, left out of iCloud and computer backups, and only
/// readable while the iPhone is unlocked.
enum VaultBackups {
    static let keep = 10

    enum Tag: String {
        case auto
        case beforeImport = "before-import"
        case beforeMerge = "before-merge"
        case beforeCsvImport = "before-csv-import"
        case beforeAppImport = "before-app-import"
        case beforeRestore = "before-restore"
    }

    struct Backup: Identifiable, Hashable {
        let url: URL
        let date: Date
        let tag: String
        var id: URL { url }
    }

    static var folder: URL { VaultFile.directory.appendingPathComponent("backups", isDirectory: true) }

    private static let stampFormat: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "UTC")
        formatter.dateFormat = "yyyyMMdd'T'HHmmssSSSSSS'Z'"
        return formatter
    }()

    /// saved-<UTC time to the microsecond>-<tag>.vault
    static func list() -> [Backup] {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []
        return names.compactMap { name -> Backup? in
            guard name.hasPrefix("saved-"), name.hasSuffix(".vault") else { return nil }
            let middle = name.dropFirst("saved-".count).dropLast(".vault".count)
            guard let dash = middle.firstIndex(of: "-"),
                  let date = stampFormat.date(from: String(middle[..<dash])) else { return nil }
            return Backup(url: folder.appendingPathComponent(name), date: date,
                          tag: String(middle[middle.index(after: dash)...]))
        }.sorted { $0.url.lastPathComponent > $1.url.lastPathComponent }
    }

    /// Copies the vault file as it is now, unless it is the same as the newest copy. Throws when that
    /// fails: an import, merge or restore changes nothing without this copy.
    static func make(_ tag: Tag, now: Date = Date()) throws {
        guard VaultFile.exists else { return }
        do {
            let bytes = try VaultFile.read()
            if let newest = list().first, let saved = try? Data(contentsOf: newest.url), Array(saved) == bytes {
                return
            }
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            var url = folder
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try? url.setResourceValues(values)
            let name = "saved-\(stampFormat.string(from: now))-\(tag.rawValue).vault"
            try Data(bytes).write(to: folder.appendingPathComponent(name), options: [.withoutOverwriting,
                                                                                    .completeFileProtection])
        } catch {
            throw VaultError.invalid(String(localized: "Could not back up the current vault, so nothing was changed. Free some space on this iPhone and try again."))
        }
        prune()
    }

    /// The daily copy: made before the first change of the day (UTC, as the file names). A login is
    /// saved also when this copy fails.
    static func makeDailyIfDue(now: Date = Date()) {
        let day = String(stampFormat.string(from: now).prefix(8))
        let madeToday = list().contains { $0.tag == Tag.auto.rawValue
            && $0.url.lastPathComponent.hasPrefix("saved-\(day)") }
        if !madeToday { try? make(.auto, now: now) }
    }

    /// Keeps the newest ten daily copies and the newest ten of the others.
    static func prune() {
        let all = list()
        let daily = all.filter { $0.tag == Tag.auto.rawValue }
        let others = all.filter { $0.tag != Tag.auto.rawValue }
        for old in daily.dropFirst(keep) + others.dropFirst(keep) {
            try? FileManager.default.removeItem(at: old.url)
        }
    }

    /// Deletes copies sealed with the same keys as `file`, so an old passphrase or recovery key
    /// cannot open them after a change. The key section is the header and both wraps.
    static func removeSealedLike(_ file: [UInt8]) {
        let length = file.starts(with: Array("LPV2".utf8)) ? 48 + 60 + 60 : 32
        guard file.count >= length else { return }
        let keys = file.prefix(length)
        for backup in list() {
            guard let data = try? Data(contentsOf: backup.url), data.count >= length,
                  Array(data.prefix(length)) == Array(keys) else { continue }
            try? FileManager.default.removeItem(at: backup.url)
        }
    }
}
