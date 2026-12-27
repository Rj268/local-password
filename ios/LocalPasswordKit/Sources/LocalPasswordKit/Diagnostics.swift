import Foundation

/// One JSON object per line in a small file, the newest `limit` lines kept.
public struct RecordFile: Sendable {
    public let url: URL
    public let limit: Int

    public init(url: URL, limit: Int) {
        self.url = url
        self.limit = limit
    }

    public func read() -> [String] {
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { return [] }
        return Array(text.split(separator: "\n").map(String.init)
            .filter { $0.hasPrefix("{") && $0.hasSuffix("}") }.suffix(limit))
    }

    /// Adds one line. A failure never interrupts what was being recorded.
    public func append(_ record: String) {
        let kept = (read() + [record]).suffix(limit)
        var folder = url.deletingLastPathComponent()
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? folder.setResourceValues(values)
        try? Data(kept.map { $0 + "\n" }.joined().utf8).write(to: url, options: .atomic)
    }

    public func clear() {
        try? FileManager.default.removeItem(at: url)
    }
}

/// Opt-in local activity log: what sync, imports and transfers did, as counts and times only. Never a
/// name, username, address, password or file path. The same events and counts as ActivityLog.kt
/// and activity_log.py.
public enum ActivityLog {
    public static let maxRecords = 200
    public static let fileName = "activity.jsonl"

    /// What can happen, and the counts each event may carry. Nothing else can be written.
    public enum Event: String, CaseIterable {
        case sync, importVault = "import_vault", importCsv = "import_csv", receiveVault = "receive_vault"
        case sendVault = "send_vault", importApp = "import_app", exportApp = "export_app"
    }

    public enum Count: String, CaseIterable {
        case added, updated, removed, matched, renamed, skipped, conflicts, kept, devices
        case otherPassphrase = "other_passphrase", unreadable, entries
    }

    /// One JSON line; counts of zero are left out.
    public static func entry(_ event: Event, _ counts: [Count: Int] = [:], time: String = Edits.utcNow()) -> String {
        let fields = counts.filter { $0.value > 0 }.sorted { $0.key.rawValue < $1.key.rawValue }
            .map { ",\"\($0.key.rawValue)\":\($0.value)" }.joined()
        return "{\"time\":\"\(time)\",\"event\":\"\(event.rawValue)\"\(fields)}"
    }
}

/// Opt-in local crash records: where in the code a crash happened, never the error text or values.
/// iOS describes the crash when the app next opens (MetricKit); only the parts named here are kept.
public enum CrashRecord {
    public static let maxRecords = 20
    public static let maxFrames = 30
    public static let fileName = "diagnostics.jsonl"

    /// One JSON line. `callStacks` is MetricKit's call stack tree: from it come each step's binary
    /// name, build ID and position in that binary, for the thread that crashed.
    public static func line(callStacks: Data, signal: Int?, exception: Int?, version: String, system: String,
                            time: String) -> String {
        var record: [String: Any] = [
            "time": time, "version": version, "platform": "ios", "os": system, "frames": frames(callStacks),
        ]
        if let signal { record["signal"] = signal }
        if let exception { record["exception"] = exception }
        guard let data = try? JSONSerialization.data(withJSONObject: record, options: [.sortedKeys]) else { return "{}" }
        return String(decoding: data, as: UTF8.self)
    }

    static func frames(_ callStacks: Data) -> [[Any]] {
        guard let tree = (try? JSONSerialization.jsonObject(with: callStacks)) as? [String: Any],
              let stacks = tree["callStacks"] as? [[String: Any]],
              let stack = stacks.first(where: { $0["threadAttributed"] as? Bool == true }) ?? stacks.first else { return [] }
        var found: [[Any]] = []
        var next = (stack["callStackRootFrames"] as? [[String: Any]])?.first
        while let frame = next, found.count < maxFrames {
            found.append([frame["binaryName"] as? String ?? "", frame["binaryUUID"] as? String ?? "",
                          (frame["offsetIntoBinaryTextSegment"] as? NSNumber)?.int64Value ?? 0])
            next = (frame["subFrames"] as? [[String: Any]])?.first
        }
        return found
    }

    /// Readable copy for a bug report: exactly what was recorded, plus the activity log when given.
    public static func exportText(_ records: [String], activity: [String]? = nil) -> String {
        let log = activity.map { ",\n\"local_password_activity\":[\n\($0.joined(separator: ",\n"))\n]" } ?? ""
        return "{\"local_password_diagnostics\":[\n\(records.joined(separator: ",\n"))\n]\(log)}\n"
    }
}
