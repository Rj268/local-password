import CryptoKit
import Foundation

/// Where this device syncs. Holds no passwords.
public struct SyncSettings: Equatable {
    public var device: String
    /// SHA-256 of the file this device wrote last, so the next sync knows it as its own.
    public var written: String

    public init(device: String = "", written: String = "") {
        self.device = device
        self.written = written
    }
}

/// One login as a device published it, with when it last changed.
public struct StampedEntry: Equatable {
    public var name: String
    public var entry: [String: JSONValue]
    public var stamp: String
}

/// One device's published state: its logins in order, and names deleted with when.
public struct DeviceCopy: Equatable {
    public var device: String
    public var written: String
    public var entries: [StampedEntry]
    public var deleted: [String: String]
    /// What kind of device wrote it ("iphone", "windows", ...; "" from older versions).
    public var kind: String
    /// Devices removed with Manage devices: device ID to when it was removed.
    public var forgotten: [String: String]

    public init(device: String, written: String, entries: [StampedEntry], deleted: [String: String],
                kind: String = "", forgotten: [String: String] = [:]) {
        self.device = device
        self.written = written
        self.entries = entries
        self.deleted = deleted
        self.kind = kind
        self.forgotten = forgotten
    }

    func entry(named name: String) -> StampedEntry? {
        entries.first { $0.name == name }
    }
}

/// Another device whose copy a sync read: for Manage devices.
public struct PeerDevice: Equatable, Identifiable {
    public var device: String
    public var kind: String
    public var written: String
    public var id: String { device }

    public init(device: String, kind: String, written: String) {
        self.device = device
        self.kind = kind
        self.written = written
    }
}

/// A merge's result. `conflicts` counts names edited here since the last sync that a newer
/// edit or deletion elsewhere replaced; `clamped` counts stamps lowered to now + the clock limit.
public struct SyncMerge {
    public var items: [SavedPassword]
    public var copy: DeviceCopy
    public var added = 0
    public var updated = 0
    public var removed = 0
    public var conflicts = 0
    public var clamped = 0
}

public struct SyncOutcome {
    /// nil when nothing changed on this device.
    public var items: [SavedPassword]?
    public var settings: SyncSettings
    public var added = 0
    public var updated = 0
    public var removed = 0
    public var devices = 0
    public var otherPassphrase = 0
    public var unreadable = 0
    public var wrote = false
    public var conflicts = 0
    public var clamped = 0
    public var peers: [PeerDevice] = []
}

/// A new device's vault, made from the device copies in a sync folder.
public struct JoinResult {
    /// The other devices' keys, with every copy sealed with them merged into its items.
    public var vault: OpenVault
    public var settings: SyncSettings
    public var devices = 0
    public var otherPassphrase = 0
}

/// The shared folder. A plain folder in tests; on iPhone, a folder chosen in Files.
public protocol SyncStore {
    var available: Bool { get }
    /// File names directly in the folder.
    func names() -> [String]
    /// The file's bytes, or nil when it is missing, unreadable, or larger than `limit`.
    func read(_ name: String, limit: Int) -> [UInt8]?
    func write(_ name: String, _ blob: [UInt8]) throws
    func delete(_ name: String) throws
}

public struct DirectorySyncStore: SyncStore {
    public let folder: URL

    public init(folder: URL) {
        self.folder = folder
    }

    public var available: Bool {
        var isDirectory: ObjCBool = false
        return FileManager.default.fileExists(atPath: folder.path, isDirectory: &isDirectory) && isDirectory.boolValue
    }

    public func names() -> [String] {
        (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []
    }

    public func read(_ name: String, limit: Int) -> [UInt8]? {
        let url = folder.appendingPathComponent(name)
        guard let size = (try? url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])),
              size.isRegularFile == true, (size.fileSize ?? 0) <= limit,
              let data = try? Data(contentsOf: url) else { return nil }
        return data.count <= limit ? Array(data) : nil
    }

    public func write(_ name: String, _ blob: [UInt8]) throws {
        try Data(blob).write(to: folder.appendingPathComponent(name), options: .atomic)
    }

    public func delete(_ name: String) throws {
        try FileManager.default.removeItem(at: folder.appendingPathComponent(name))
    }
}

/// Keeps the vault in step on several devices through a folder a sync app shares.
/// Each device writes only its own file; the one it wrote last time is the base of a
/// three-way merge. The same rules as folder_sync.py and FolderSync.kt, checked against
/// the same cases in sync_vectors.json.
public enum FolderSync {
    public static let format = "local-password-sync"
    public static let version: Int64 = 1
    /// Written instead of 1 only when a copy has a login with a passkey and no password.
    public static let passkeyVersion: Int64 = 2
    /// Written when a copy holds a login with only a website code (docs/WEBSITE_CODES.md).
    public static let codeVersion: Int64 = 3
    public static let maxSyncFile = 32 * 1024 * 1024
    public static let deletionDays = 180
    public static let maxClockSkewMinutes = 10
    public static let maxDeletions = 5000
    /// Devices removed with Manage devices, kept in each copy so every device drops them.
    public static let maxForgotten = 256
    public static let deviceKinds: Set<String> = ["windows", "mac", "linux", "android", "iphone", "ipad"]
    static let maxHistory = 5
    static let known: Set<String> = [
        "name", "password", "username", "url", "notes", "category", "favorite", "archived",
        "created", "modified", "last_used", "history",
    ]

    public static func fileName(_ device: String) -> String {
        "local-password-\(device).lpsync"
    }

    /// True when another device has written its file to the folder, so a new iPhone can join it.
    public static func hasDeviceFiles(store: SyncStore) -> Bool {
        store.available && store.names().contains { isDeviceFile($0) }
    }

    public static func isDeviceFile(_ name: String) -> Bool {
        name.range(of: #"^local-password-[0-9a-f]{16}[^/\\]*\.lpsync$"#, options: .regularExpression) != nil
    }

    public static func newDeviceId() -> String {
        Vault.randomBytes(8).map { String(format: "%02x", $0) }.joined()
    }

    // MARK: Removed devices

    /// The removed devices every copy lists, with this device's new removals; never this device.
    public static func forgottenDevices(base: DeviceCopy?, peers: [DeviceCopy], device: String, now: String,
                                        forget: [String: String] = [:]) throws -> [String: String] {
        guard let nowDate = parseStamp(now) else { throw VaultError.invalid("The clock time is not valid.") }
        let ceiling = formatStamp(nowDate.addingTimeInterval(TimeInterval(maxClockSkewMinutes * 60)))
        let floor = formatStamp(nowDate.addingTimeInterval(-TimeInterval(deletionDays * 24 * 3600)))
        var merged: [String: String] = [:]
        for source in [base?.forgotten ?? [:]] + peers.map(\.forgotten) + [forget] {
            for (other, stamp) in source {
                let bounded = Ordering.less(ceiling, stamp) ? ceiling : stamp
                if other != device && !Ordering.less(bounded, floor) && Ordering.less(merged[other] ?? "", bounded) {
                    merged[other] = bounded
                }
            }
        }
        let newest = merged.sorted { left, right in
            left.value != right.value ? Ordering.less(right.value, left.value) : Ordering.less(right.key, left.key)
        }.prefix(maxForgotten)
        return Dictionary(uniqueKeysWithValues: newest.map { ($0.key, $0.value) })
    }

    /// A copy written no later than its device was removed. A newer one brings the device back.
    public static func isForgotten(_ copy: DeviceCopy, _ forgotten: [String: String]) -> Bool {
        guard let removed = forgotten[copy.device] else { return false }
        return !Ordering.less(removed, copy.written)
    }

    /// One row per device, with its newest copy (a sync app can leave conflicted copies).
    public static func peerDevices(_ peers: [DeviceCopy]) -> [PeerDevice] {
        var newest: [String: DeviceCopy] = [:]
        for peer in peers {
            if let current = newest[peer.device], !Ordering.less(current.written, peer.written) { continue }
            newest[peer.device] = peer
        }
        return newest.values.sorted { left, right in
            left.written != right.written ? Ordering.less(right.written, left.written) : Ordering.less(right.device, left.device)
        }.map { PeerDevice(device: $0.device, kind: $0.kind, written: $0.written) }
    }

    // MARK: Merge

    /// Merges this device's list with the other devices' copies. Devices removed with Manage
    /// devices (`forget`, or listed in any copy) go into this device's copy; their copies are
    /// still merged this once, so nothing only they held is lost.
    public static func merge(local: [SavedPassword], base: DeviceCopy?, peers: [DeviceCopy], device: String,
                             now: String, kind: String = "", forget: [String: String] = [:]) throws -> SyncMerge {
        guard let nowDate = parseStamp(now) else { throw VaultError.invalid("The clock time is not valid.") }
        let forgotten = try forgottenDevices(base: base, peers: peers, device: device, now: now, forget: forget)
        // A stamp later than this clock plus the limit is read, and published, as that bound,
        // so a device whose clock runs ahead cannot win every later edit.
        let ceiling = formatStamp(nowDate.addingTimeInterval(TimeInterval(maxClockSkewMinutes * 60)))
        var clamped = 0
        func bound(_ stamp: String) -> String {
            if !Ordering.less(ceiling, stamp) { return stamp }
            clamped += 1
            return ceiling
        }

        var baseEntries: [String: StampedEntry] = [:]
        for stamped in base?.entries ?? [] where baseEntries[stamped.name] == nil {
            baseEntries[stamped.name] = stamped
        }
        var deleted = (base?.deleted ?? [:]).mapValues { bound($0) }
        var ours = OrderedMap<(entry: [String: JSONValue], stamp: String)>()
        var localJson = OrderedMap<[String: JSONValue]>()
        var edited = Set<String>()
        for item in local {
            let entry = try entryJson(item)
            let name = entry["name"]?.stringValue ?? item.name
            localJson[name] = entry
            let stamp: String
            if let previous = baseEntries[name], same(previous.entry, entry) {
                stamp = bound(previous.stamp)
            } else {
                edited.insert(name)
                stamp = baseEntries[name] != nil ? now : bound(item.modified.isEmpty ? item.created : item.modified)
            }
            ours[name] = (entry, stamp)
        }
        for name in baseEntries.keys where ours[name] == nil {
            deleted[name] = Ordering.later(deleted[name] ?? "", now)
        }

        var versions = OrderedMap<[(entry: [String: JSONValue], stamp: String)]>()
        for (name, version) in ours.pairs {
            versions[name, default: []].append(version)
        }
        for peer in peers {
            for stamped in peer.entries {
                versions[stamped.name, default: []].append((stamped.entry, bound(stamped.stamp)))
            }
            for (name, stamp) in peer.deleted {
                let when = bound(stamp)
                if Ordering.less(deleted[name] ?? "", when) { deleted[name] = when }
            }
        }

        var items: [SavedPassword] = []
        var published = OrderedMap<(entry: [String: JSONValue], stamp: String)>()
        var conflicts = 0
        for (name, found) in versions.pairs {
            let ranked = rank(found)
            let (winnerJson, stamp) = ranked[0]
            if let deletedAt = deleted[name], !Ordering.less(deletedAt, stamp) {
                if edited.contains(name) { conflicts += 1 }
                continue
            }
            if edited.contains(name), let mine = localJson[name], !same(winnerJson, mine) { conflicts += 1 }
            let winner = try Entries.entry(from: winnerJson)
            let losers = try ranked.dropFirst().map { try Entries.entry(from: $0.entry) }
            let lastUsed = ([winner.lastUsed] + losers.map(\.lastUsed)).reduce("") { Ordering.later($0, $1) }
            let extras = Passkeys.withMerged(winner.extras, versions: ranked.map(\.entry))
            // Its last passkeys were deleted on different devices: nothing is left to sign in with.
            if winner.password.isEmpty && !SignIn.needsNoPassword(extras) { continue }
            var merged = winner
            merged.history = mergeHistory(winner: winner, losers: losers, replacedAt: stamp)
            merged.lastUsed = lastUsed
            merged.extras = extras
            items.append(merged)
            published[name] = (try entryJson(merged), stamp)
        }

        // Two devices can each create a name that differs only in letter case. Rename the same
        // one every device would, publish it under the new name, and mark the old name deleted
        // so the other devices drop it instead of renaming again.
        let unique = Entries.distinctNames(items)
        for (before, after) in zip(items, unique) where before.name != after.name {
            published.remove(before.name)
            published[after.name] = (try entryJson(after), now)
            deleted[before.name] = Ordering.later(deleted[before.name] ?? "", now)
        }
        items = unique

        let floor = formatStamp(nowDate.addingTimeInterval(-TimeInterval(deletionDays * 24 * 3600)))
        let kept = deleted
            .filter { !Ordering.less($0.value, floor) && published[$0.key] == nil }
            .sorted { left, right in
                left.value != right.value ? Ordering.less(right.value, left.value) : Ordering.less(right.key, left.key)
            }
            .prefix(maxDeletions)
        let keptDeleted = Dictionary(uniqueKeysWithValues: kept.map { ($0.key, $0.value) })

        let names = Set(published.keys)
        var result = SyncMerge(
            items: items,
            copy: DeviceCopy(device: device, written: now,
                             entries: published.pairs.map { StampedEntry(name: $0.0, entry: $0.1.entry, stamp: $0.1.stamp) },
                             deleted: keptDeleted, kind: kind, forgotten: forgotten)
        )
        result.added = names.filter { localJson[$0] == nil }.count
        result.removed = localJson.keys.filter { !names.contains($0) }.count
        result.updated = published.pairs.filter { name, version in
            guard let mine = localJson[name] else { return false }
            return !same(version.entry, mine)
                || (version.entry["last_used"]?.stringValue ?? "") != (mine["last_used"]?.stringValue ?? "")
        }.count
        result.conflicts = conflicts
        result.clamped = clamped
        return result
    }

    /// Best first: the latest stamp, then the larger tiebreak, so every device picks the same.
    static func rank(_ found: [(entry: [String: JSONValue], stamp: String)])
        -> [(entry: [String: JSONValue], stamp: String)] {
        found.enumerated().sorted { left, right in
            if left.element.stamp != right.element.stamp {
                return Ordering.less(right.element.stamp, left.element.stamp)
            }
            let leftBytes = tiebreak(left.element.entry), rightBytes = tiebreak(right.element.entry)
            if leftBytes != rightBytes { return rightBytes.lexicographicallyPrecedes(leftBytes) }
            return left.offset < right.offset
        }.map(\.element)
    }

    static func mergeHistory(winner: SavedPassword, losers: [SavedPassword], replacedAt: String) -> [PasswordRevision] {
        var revisions: [PasswordRevision] = []
        var seen: Set<String> = [winner.password]
        func keep(_ password: String, _ at: String) {
            // A passkey-only version has no password to remember.
            if password.isEmpty || seen.contains(password) || revisions.count >= maxHistory { return }
            seen.insert(password)
            revisions.append(PasswordRevision(password: password, replacedAt: at))
        }
        for loser in losers { keep(loser.password, replacedAt) }
        for revision in winner.history { keep(revision.password, revision.replacedAt) }
        for loser in losers {
            for revision in loser.history { keep(revision.password, revision.replacedAt) }
        }
        return revisions
    }

    static func tiebreak(_ entry: [String: JSONValue]) -> [UInt8] {
        func text(_ key: String) -> String { entry[key]?.stringValue ?? "" }
        func flag(_ key: String) -> String { entry[key] == .bool(true) ? "1" : "0" }
        var parts = [text("password"), text("username"), text("url"), text("notes"), text("category"),
                     flag("favorite"), flag("archived"), text("created"), text("modified")]
        for key in entry.keys.filter({ !known.contains($0) }).sorted(by: Ordering.less) {
            parts.append("\(key)=\(extraText(entry[key]))")
        }
        for row in entry["history"]?.arrayValue ?? [] {
            guard let revision = row.objectValue else { continue }
            parts.append("\(revision["password"]?.stringValue ?? "")\u{1}\(revision["replaced_at"]?.stringValue ?? "")")
        }
        return Array(parts.joined(separator: "\u{0}").utf8)
    }

    static func extraText(_ value: JSONValue?) -> String {
        switch value {
        case .string(let text)?: return text
        case .array(let list)?:
            let texts = list.compactMap(\.stringValue)
            return texts.count == list.count ? texts.joined(separator: "\u{1}") : ""
        case .bool(let flag)?: return flag ? "true" : "false"
        default: return ""
        }
    }

    /// Equal apart from last_used, which changes on every fill and is merged on its own.
    static func same(_ left: [String: JSONValue], _ right: [String: JSONValue]) -> Bool {
        var left = left, right = right
        left["last_used"] = nil
        right["last_used"] = nil
        return left == right
    }

    /// An entry as it is published: cleaned, as every device writes it.
    public static func entryJson(_ item: SavedPassword) throws -> [String: JSONValue] {
        try Entries.json(for: try Entries.normalize(item))
    }

    // MARK: The file

    public static func encode(_ copy: DeviceCopy) throws -> [UInt8] {
        let written = [version, passkeyVersion, codeVersion][SignIn.fileLevel(copy.entries.map { $0.entry })]
        let deleted = copy.deleted.sorted { left, right in
            left.value != right.value ? Ordering.less(right.value, left.value) : Ordering.less(right.key, left.key)
        }
        var fields: [String: JSONValue] = [
            "format": .string(format),
            "version": .int(written),
            "device": .string(copy.device),
            "written": .string(copy.written),
            "entries": .array(copy.entries.map { .object(["changed": .string($0.stamp), "entry": .object($0.entry)]) }),
            "deleted": .array(deleted.map { .object(["name": .string($0.key), "deleted": .string($0.value)]) }),
        ]
        // Optional fields: older versions ignore them.
        if !copy.kind.isEmpty { fields["kind"] = .string(copy.kind) }
        if !copy.forgotten.isEmpty {
            let removed = copy.forgotten.sorted { Ordering.less($0.key, $1.key) }
            fields["forgotten"] = .array(removed.map { .object(["device": .string($0.key), "forgotten": .string($0.value)]) })
        }
        return Array(try JSONSerialization.data(withJSONObject: JSONValue.object(fields).any, options: [.sortedKeys]))
    }

    public static func decode(_ raw: [UInt8]) throws -> DeviceCopy {
        let damaged = VaultError.invalid("A synced copy is damaged.")
        guard let data = try? JSONValue.parse(Data(raw)).objectValue else { throw damaged }
        guard data["format"] == .string(format) else { throw damaged }
        guard [version, passkeyVersion, codeVersion].contains(where: { data["version"] == .int($0) }) else {
            throw VaultError.invalid("A synced copy was made by a newer version of Local Password. Update this device.")
        }
        guard let device = data["device"]?.stringValue, let written = data["written"]?.stringValue,
              let rows = data["entries"]?.arrayValue, let gone = data["deleted"]?.arrayValue else { throw damaged }
        var entries: [StampedEntry] = []
        var seen = Set<String>()
        for row in rows {
            guard let object = row.objectValue, let changed = object["changed"]?.stringValue,
                  let entry = object["entry"]?.objectValue,
                  let item = try? Entries.entry(from: entry) else { throw damaged }
            if seen.insert(item.name).inserted {
                entries.append(StampedEntry(name: item.name, entry: try entryJson(item), stamp: changed))
            }
        }
        var deleted: [String: String] = [:]
        for row in gone {
            guard let object = row.objectValue, let name = object["name"]?.stringValue,
                  let when = object["deleted"]?.stringValue else { throw damaged }
            deleted[name] = Ordering.later(deleted[name] ?? "", when)
        }
        let kind = data["kind"]?.stringValue.flatMap { deviceKinds.contains($0) ? $0 : nil } ?? ""
        var forgotten: [String: String] = [:]
        if let value = data["forgotten"] {
            guard let rows = value.arrayValue else { throw damaged }
            for row in rows {
                guard let object = row.objectValue, let other = object["device"]?.stringValue,
                      let when = object["forgotten"]?.stringValue else { throw damaged }
                if other.range(of: "^[0-9a-f]{16}$", options: .regularExpression) != nil,
                   when.range(of: "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$", options: .regularExpression) != nil {
                    forgotten[other] = Ordering.later(forgotten[other] ?? "", when)
                }
            }
        }
        return DeviceCopy(device: device, written: written, entries: entries, deleted: deleted, kind: kind, forgotten: forgotten)
    }

    // MARK: Sync

    /// Merges with every device's copy in the folder, then publishes this device's copy.
    /// The returned items are nil when nothing changed here. Copies sealed with another
    /// passphrase are counted, not read.
    public static func sync(store: SyncStore, settings: SyncSettings, opened: OpenVault, local: [SavedPassword],
                            now: String = Edits.utcNow(), forget: [String: String] = [:],
                            kind: String = "iphone") throws -> SyncOutcome {
        if opened.isReadOnly {
            throw VaultError.invalid("Unlock the vault and add a recovery key before syncing it.")
        }
        guard store.available else {
            throw VaultError.invalid(
                "The sync folder is missing. Check that the sync app is running, or choose the folder again.")
        }
        var device = settings.device.isEmpty ? newDeviceId() : settings.device
        var ownName = fileName(device)
        let names = store.names().sorted(by: Ordering.less)
        let ownBlob = names.contains(ownName) ? store.read(ownName, limit: maxSyncFile) : nil
        var base: DeviceCopy?
        var collided = false
        if let ownBlob {
            if !settings.written.isEmpty && sha256(ownBlob) == settings.written {
                if let raw = try? Vault.sameKeyBytes(ownBlob, opened) { base = try? decode(raw) }
            } else {
                // Not the file this device last wrote: read it as a peer under a new name.
                collided = true
            }
        }
        let stale = collided ? ownName : nil
        var staleMerged = false
        if collided {
            device = newDeviceId()
            ownName = fileName(device)
        }

        var peers: [DeviceCopy] = []
        var peerNames: [String] = []
        var otherPassphrase = 0
        var unreadable = 0
        for name in names where isDeviceFile(name) && name != ownName {
            guard let blob = store.read(name, limit: maxSyncFile) else {
                unreadable += 1
                continue
            }
            let raw: [UInt8]?
            do {
                raw = try Vault.sameKeyBytes(blob, opened)
            } catch {
                unreadable += 1
                continue
            }
            guard let raw else {
                otherPassphrase += 1
                continue
            }
            guard let copy = try? decode(raw) else {
                unreadable += 1
                continue
            }
            peers.append(copy)
            peerNames.append(name)
            if name == stale { staleMerged = true }
        }

        let forgotten = try forgottenDevices(base: base, peers: peers, device: device, now: now, forget: forget)
        let dropped = zip(peerNames, peers).filter { $0.0 != stale && isForgotten($0.1, forgotten) }.map(\.0)
        let keptPeers = peers.filter { !isForgotten($0, forgotten) }
        let result = try merge(local: local, base: base, peers: peers, device: device, now: now, kind: kind, forget: forget)
        let changedHere = result.added > 0 || result.updated > 0 || result.removed > 0
        var publish = true
        if let base {
            var mine = result.copy, theirs = base
            mine.written = ""
            theirs.written = ""
            publish = try encode(mine) != encode(theirs)
        }
        var written = collided ? "" : settings.written
        if publish {
            let blob = try Vault.sealBytes(opened, plaintext: try encode(result.copy))
            try store.write(ownName, blob)
            written = sha256(blob)
        }
        if let stale, staleMerged {
            try? store.delete(stale)
        }
        for name in dropped {
            try? store.delete(name)
        }
        var outcome = SyncOutcome(items: changedHere ? result.items : nil,
                                  settings: SyncSettings(device: device, written: written))
        outcome.added = result.added
        outcome.updated = result.updated
        outcome.removed = result.removed
        outcome.devices = Set(keptPeers.map(\.device)).count
        outcome.otherPassphrase = otherPassphrase
        outcome.unreadable = unreadable
        outcome.wrote = publish
        outcome.conflicts = result.conflicts
        outcome.clamped = result.clamped
        outcome.peers = peerDevices(keptPeers)
        return outcome
    }

    /// Opens the vault the other devices share in `store` with its passphrase or recovery key,
    /// for a device that has no vault yet. The first device copy that `secret` opens gives the
    /// key, so this device uses the same passphrase and recovery key as the others; every copy
    /// sealed with that key is merged. Writes nothing: the caller saves the vault and the
    /// settings, and the next sync publishes this device's copy. folder_sync.join_folder and
    /// FolderSync.join on Android do the same.
    public static func join(store: SyncStore, secret: String, now: String = Edits.utcNow()) throws -> JoinResult {
        guard store.available else {
            throw VaultError.invalid(
                "The sync folder is missing. Check that the sync app is running, or choose the folder again.")
        }
        let names = store.names().sorted(by: Ordering.less).filter { isDeviceFile($0) }
        var found: OpenVault?
        var waiting = false
        for name in names {
            guard let blob = store.read(name, limit: maxSyncFile) else {
                // iCloud Drive may not have downloaded it yet; CoordinatedSyncStore asked for it.
                waiting = true
                continue
            }
            guard let opened = try? Vault.openSealed(secret: secret, blob: blob),
                  (try? decode(opened.plaintext)) != nil else { continue }
            found = opened.vault
            break
        }
        guard var vault = found else {
            if names.isEmpty { throw VaultError.invalid("No other device has synced to this folder yet.") }
            if waiting {
                throw VaultError.invalid("Some files are still downloading from iCloud Drive. Try again in a minute.")
            }
            throw VaultError.invalid("That passphrase or recovery key did not open the files in this folder.")
        }
        var peers: [DeviceCopy] = []
        var otherPassphrase = 0
        for name in names {
            guard let blob = store.read(name, limit: maxSyncFile) else { continue }
            let raw: [UInt8]?
            do {
                raw = try Vault.sameKeyBytes(blob, vault)
            } catch {
                continue
            }
            guard let raw else {
                otherPassphrase += 1
                continue
            }
            if let copy = try? decode(raw) { peers.append(copy) }
        }
        let device = newDeviceId()
        vault.items = try merge(local: [], base: nil, peers: peers, device: device, now: now).items
        return JoinResult(vault: vault, settings: SyncSettings(device: device), devices: peers.count,
                          otherPassphrase: otherPassphrase)
    }

    /// After the vault is replaced on purpose, merge without treating missing names as deleted.
    public static func forgetBase(_ settings: SyncSettings) -> SyncSettings {
        SyncSettings(device: settings.device, written: "")
    }

    /// The keys of a device copy that `secret` opens but this vault's key does not, so this
    /// device can switch to the passphrase the other devices use.
    public static func unlockOtherCopy(store: SyncStore, settings: SyncSettings, opened: OpenVault,
                                       secret: String) -> OpenVault? {
        for name in store.names().sorted(by: Ordering.less)
        where isDeviceFile(name) && name != fileName(settings.device) {
            guard let blob = store.read(name, limit: maxSyncFile) else { continue }
            do {
                if try Vault.sameKeyBytes(blob, opened) != nil { continue }
            } catch {
                continue
            }
            guard let found = try? Vault.openSealed(secret: secret, blob: blob),
                  (try? decode(found.plaintext)) != nil else { continue }
            return found.vault
        }
        return nil
    }

    static func sha256(_ blob: [UInt8]) -> String {
        SHA256.hash(data: blob).map { String(format: "%02x", $0) }.joined()
    }

    static func parseStamp(_ text: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        if let date = formatter.date(from: text) { return date }
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter.date(from: text)
    }

    static func formatStamp(_ date: Date) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.string(from: date)
    }
}

/// A dictionary that remembers the order keys were first added, as Kotlin's LinkedHashMap.
struct OrderedMap<Value> {
    private(set) var keys: [String] = []
    private var values: [String: Value] = [:]

    subscript(key: String) -> Value? {
        get { values[key] }
        set {
            if let newValue {
                if values[key] == nil { keys.append(key) }
                values[key] = newValue
            } else {
                remove(key)
            }
        }
    }

    subscript(key: String, default fallback: @autoclosure () -> Value) -> Value {
        get { values[key] ?? fallback() }
        set { self[key] = newValue }
    }

    mutating func remove(_ key: String) {
        guard values.removeValue(forKey: key) != nil else { return }
        keys.removeAll { $0 == key }
    }

    var pairs: [(String, Value)] {
        keys.map { ($0, values[$0]!) }
    }
}
