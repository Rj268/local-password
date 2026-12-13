import Foundation

/// A sync folder in Files. Reads and writes go through NSFileCoordinator, as Files providers
/// such as iCloud Drive require, and a file iCloud has not downloaded yet is asked for and
/// counted as not readable yet, so it is read on a later sync.
public struct CoordinatedSyncStore: SyncStore {
    public let folder: URL

    public init(folder: URL) {
        self.folder = folder
    }
    private var files: FileManager { .default }

    public var available: Bool {
        var isDirectory: ObjCBool = false
        return files.fileExists(atPath: folder.path, isDirectory: &isDirectory) && isDirectory.boolValue
    }

    public func names() -> [String] {
        let listed = (try? files.contentsOfDirectory(atPath: folder.path)) ?? []
        var names = Set<String>()
        for name in listed {
            if name.hasPrefix("."), name.hasSuffix(".icloud") {
                let real = String(name.dropFirst().dropLast(".icloud".count))
                try? files.startDownloadingUbiquitousItem(at: folder.appendingPathComponent(real))
                names.insert(real)
            } else {
                names.insert(name)
            }
        }
        return Array(names)
    }

    public func read(_ name: String, limit: Int) -> [UInt8]? {
        var result: [UInt8]?
        var problem: NSError?
        NSFileCoordinator().coordinate(readingItemAt: folder.appendingPathComponent(name), options: [],
                                       error: &problem) { url in
            guard let size = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize, size <= limit,
                  let data = try? Data(contentsOf: url) else { return }
            result = Array(data)
        }
        return result
    }

    public func write(_ name: String, _ blob: [UInt8]) throws {
        var problem: NSError?
        var failure: Error?
        NSFileCoordinator().coordinate(writingItemAt: folder.appendingPathComponent(name), options: .forReplacing,
                                       error: &problem) { url in
            do {
                try Data(blob).write(to: url, options: .atomic)
            } catch {
                failure = error
            }
        }
        if let failure = failure ?? problem.map({ $0 as Error }) { throw failure }
    }

    public func delete(_ name: String) throws {
        var problem: NSError?
        var failure: Error?
        NSFileCoordinator().coordinate(writingItemAt: folder.appendingPathComponent(name), options: .forDeleting,
                                       error: &problem) { url in
            do {
                try FileManager.default.removeItem(at: url)
            } catch {
                failure = error
            }
        }
        if let failure = failure ?? problem.map({ $0 as Error }) { throw failure }
    }
}
