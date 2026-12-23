import Foundation
import LocalPasswordKit
import MetricKit

/// Settings → Diagnostics: the opt-in crash records and activity log, as on the computer and
/// Android. Both stay in this app's own folder until exported or turned off; nothing is sent.
@MainActor
@Observable
final class Diagnostics: NSObject, MXMetricManagerSubscriber {
    static let shared = Diagnostics()

    private nonisolated static let crashesOnKey = "crashDiagnostics"
    private nonisolated static let crashesSinceKey = "crashDiagnosticsSince"
    private nonisolated static let activityOnKey = "activityLog"
    private nonisolated static let folder = URL.applicationSupportDirectory.appendingPathComponent("Diagnostics", isDirectory: true)
    private nonisolated static let crashFile = RecordFile(url: folder.appendingPathComponent(CrashRecord.fileName),
                                                          limit: CrashRecord.maxRecords)
    private nonisolated static let activityFile = RecordFile(url: folder.appendingPathComponent(ActivityLog.fileName),
                                                             limit: ActivityLog.maxRecords)

    private(set) var recordsCrashes = UserDefaults.standard.bool(forKey: Diagnostics.crashesOnKey)
    private(set) var logsActivity = UserDefaults.standard.bool(forKey: Diagnostics.activityOnKey)
    private(set) var crashCount = 0
    private(set) var eventCount = 0

    /// Call when the app opens. iOS hands over a crash's description the next time the app runs.
    func start() {
        if recordsCrashes { MXMetricManager.shared.add(self) }
        refresh()
    }

    func refresh() {
        crashCount = Self.crashFile.read().count
        eventCount = Self.activityFile.read().count
    }

    func setRecordsCrashes(_ on: Bool) {
        guard on != recordsCrashes else { return }
        recordsCrashes = on
        UserDefaults.standard.set(on, forKey: Self.crashesOnKey)
        if on {
            // Only crashes from now on are recorded.
            UserDefaults.standard.set(Date(), forKey: Self.crashesSinceKey)
            MXMetricManager.shared.add(self)
        } else {
            MXMetricManager.shared.remove(self)
            UserDefaults.standard.removeObject(forKey: Self.crashesSinceKey)
            Self.crashFile.clear()
        }
        refresh()
    }

    func setLogsActivity(_ on: Bool) {
        logsActivity = on
        UserDefaults.standard.set(on, forKey: Self.activityOnKey)
        if !on { Self.activityFile.clear() }
        refresh()
    }

    /// Adds one line to the activity log when it is on.
    func note(_ event: ActivityLog.Event, _ counts: [ActivityLog.Count: Int] = [:]) {
        guard logsActivity else { return }
        Self.activityFile.append(ActivityLog.entry(event, counts))
        refresh()
    }

    /// Forgets the records when the vault is deleted; the two switches stay as they are.
    func clear() {
        Self.crashFile.clear()
        Self.activityFile.clear()
        refresh()
    }

    func exportText() -> String {
        CrashRecord.exportText(Self.crashFile.read(), activity: logsActivity ? Self.activityFile.read() : nil)
    }

    nonisolated func didReceive(_ payloads: [MXMetricPayload]) {}

    /// iOS calls this on its own queue. Its description also has a memory address and a reason
    /// text; those are never kept.
    nonisolated func didReceive(_ payloads: [MXDiagnosticPayload]) {
        var lines: [String] = []
        for payload in payloads {
            let time = Edits.utcNow(payload.timeStampEnd)
            for crash in payload.crashDiagnostics ?? [] {
                lines.append(CrashRecord.line(
                    callStacks: crash.callStackTree.jsonRepresentation(), signal: crash.signal?.intValue,
                    exception: crash.exceptionType?.intValue, version: crash.applicationVersion,
                    system: crash.metaData.osVersion, time: time))
            }
        }
        let latest = payloads.map(\.timeStampEnd).max()
        let found = lines
        Task { @MainActor in
            guard self.recordsCrashes, let latest,
                  let since = UserDefaults.standard.object(forKey: Self.crashesSinceKey) as? Date, latest >= since else { return }
            let known = Set(Self.crashFile.read())
            for line in found where !known.contains(line) { Self.crashFile.append(line) }
            self.refresh()
        }
    }
}
