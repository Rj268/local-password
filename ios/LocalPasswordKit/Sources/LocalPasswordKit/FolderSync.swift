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

/// One device's published state: its logins in order, and the ones removed recently.
public struct DeviceCopy: Equatable {
    public var device: String
    public var written: String
    public var entries: [StampedEntry]
    public var deleted: [RemovedLogin: Removal]
    /// What kind of device wrote it ("iphone", "windows", ...; "" from older versions).
    public var kind: String
    /// Devices removed with Manage devices: device ID to when it was removed.
    public var forgotten: [String: String]

    public init(device: String, written: String, entries: [StampedEntry], deleted: [RemovedLogin: Removal],
                kind: String = "", forgotten: [String: String] = [:]) {
        self.device = device
        self.written = written
        self.entries = entries
        self.deleted = deleted
        self.kind = kind
        self.forgotten = forgotten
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

/// A merge's result. `conflicts` counts logins changed here that a change or removal elsewhere
/// replaced; `clamped` counts rows whose times were lowered to now + the clock limit; `kept`
/// counts logins removed on one device and changed on another, so they were kept.
public struct SyncMerge {
    public var items: [SavedPassword]
    public var copy: DeviceCopy
    public var added = 0
    public var updated = 0
    public var removed = 0
    public var conflicts = 0
    public var clamped = 0
    public var kept = 0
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
    public var kept = 0
    public var peers: [PeerDevice] = []
    /// IDs of the devices whose files another passphrase sealed, for Manage devices.
    public var locked: [String] = []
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
/// Each device writes only its own file; the one it wrote last time is the base of the
/// merge, in which each field of a login takes its newest value on its own. The same rules
/// as folder_sync.py and FolderSync.kt, checked against the same cases in sync_vectors.json.
/// `LoginMerge` has the merge itself.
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

    /// The device ID in a device file's name.
    private static func deviceId(in name: String) -> String {
        String(name.dropFirst("local-password-".count).prefix(16))
    }

    public static func newDeviceId() -> String {
        Vault.randomBytes(8).map { String(format: "%02x", $0) }.joined()
    }

    // MARK: Removed devices

    /// The removed devices every copy lists, with this device's new removals; never this device.
    public static func forgottenDevices(base: DeviceCopy?, peers: [DeviceCopy], device: String, now: String,
                                        forget: [String: String] = [:]) throws -> [String: String] {
        let ceiling = try LoginMerge.ceiling(now), floor = try LoginMerge.floor(now)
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
        try LoginMerge.merge(
            local: local, base: base, peers: peers, device: device, now: now, kind: kind,
            forgotten: try forgottenDevices(base: base, peers: peers, device: device, now: now, forget: forget))
    }

    /// An entry as it is published: cleaned, as every device writes it.
    public static func entryJson(_ item: SavedPassword) throws -> [String: JSONValue] {
        try Entries.json(for: try Entries.normalize(item, anyLength: true))
    }

    // MARK: The file

    private static func timesJson(_ times: FieldTimes?) -> [String: JSONValue] {
        guard let times else { return [:] }
        var row: [String: JSONValue] = ["others": .string(times.others)]
        if !times.known.isEmpty { row["fields"] = .object(times.known.mapValues { .string($0) }) }
        return row
    }

    /// The ids, unless they are only the one that the name and creation time give.
    private static func idsJson(_ ids: [String], name: String, created: String) -> [String: JSONValue] {
        let plain = ExactText(LoginMerge.defaultId(name, created))
        return ids.allSatisfy { ExactText($0) == plain } ? [:] : ["ids": .array(ids.map { .string($0) })]
    }

    private static func json(_ stamped: StampedEntry) -> JSONValue {
        var row: [String: JSONValue] = ["changed": .string(stamped.changed), "entry": .object(stamped.entry)]
        row.merge(timesJson(stamped.times)) { $1 }
        row.merge(idsJson(stamped.ids, name: stamped.name, created: stamped.entry["created"]?.stringValue ?? "")) { $1 }
        return .object(row)
    }

    private static func json(_ login: RemovedLogin, _ removal: Removal) -> JSONValue {
        var row: [String: JSONValue] = ["name": .string(login.name), "deleted": .string(removal.time)]
        if !login.created.isEmpty { row["created"] = .string(login.created) }
        if removal.renamed { row["renamed"] = .bool(true) }
        row.merge(timesJson(removal.seen)) { $1 }
        row.merge(idsJson(removal.ids, name: login.name, created: login.created)) { $1 }
        return .object(row)
    }

    public static func encode(_ copy: DeviceCopy) throws -> [UInt8] {
        let written = [version, passkeyVersion, codeVersion][SignIn.fileLevel(copy.entries.map { $0.entry })]
        var fields: [String: JSONValue] = [
            "format": .string(format),
            "version": .int(written),
            "device": .string(copy.device),
            "written": .string(copy.written),
            "entries": .array(copy.entries.map { json($0) }),
            "deleted": .array(LoginMerge.newestFirst(copy.deleted).map { json($0.key, $0.value) }),
        ]
        // Optional fields, like the times and ids above: older versions ignore them.
        if !copy.kind.isEmpty { fields["kind"] = .string(copy.kind) }
        if !copy.forgotten.isEmpty {
            let removed = copy.forgotten.sorted { Ordering.less($0.key, $1.key) }
            fields["forgotten"] = .array(removed.map { .object(["device": .string($0.key), "forgotten": .string($0.value)]) })
        }
        return Array(try JSONSerialization.data(withJSONObject: JSONValue.object(fields).any, options: [.sortedKeys]))
    }

    private static let damaged = VaultError.invalid("A synced copy is damaged.")

    /// The times in a stored row; nil in a row from 1.39.0 or earlier.
    private static func times(in row: [String: JSONValue]) throws -> FieldTimes? {
        guard let stored = row["others"] else { return nil }
        guard let others = stored.stringValue,
              let fields = (row["fields"] ?? .object([:])).objectValue else { throw damaged }
        return FieldTimes(others: others, known: try fields.mapValues { value in
            guard let time = value.stringValue else { throw damaged }
            return time
        })
    }

    private static func ids(in row: [String: JSONValue]) throws -> [String] {
        guard let stored = row["ids"] else { return [] }
        guard let list = stored.arrayValue, list.allSatisfy({ $0.stringValue != nil }) else { throw damaged }
        return LoginMerge.sorted(LoginMerge.exact(list.compactMap(\.stringValue)))
    }

    public static func decode(_ raw: [UInt8]) throws -> DeviceCopy {
        guard let data = try? JSONValue.parse(Data(raw)).objectValue else { throw damaged }
        guard data["format"] == .string(format) else { throw damaged }
        guard [version, passkeyVersion, codeVersion].contains(where: { data["version"] == .int($0) }) else {
            throw VaultError.invalid("A synced copy was made by a newer version of Local Password. Update this device.")
        }
        guard let device = data["device"]?.stringValue, let written = data["written"]?.stringValue,
              let rows = data["entries"]?.arrayValue, let gone = data["deleted"]?.arrayValue else { throw damaged }
        var entries: [StampedEntry] = []
        var seen = Set<ExactText>()
        for row in rows {
            guard let object = row.objectValue, let changed = object["changed"]?.stringValue,
                  let entry = object["entry"]?.objectValue,
                  let item = try? Entries.entry(from: entry) else { throw damaged }
            let stored = StampedEntry(entry: try entryJson(item), changed: changed, times: try times(in: object),
                                      ids: try ids(in: object))
            if seen.insert(ExactText(item.name)).inserted { entries.append(stored) }
        }
        var deleted: [RemovedLogin: Removal] = [:]
        for row in gone {
            guard let object = row.objectValue, let name = object["name"]?.stringValue,
                  let time = object["deleted"]?.stringValue,
                  let created = (object["created"] ?? .string("")).stringValue else { throw damaged }
            let login = RemovedLogin(name, created: created)
            let seen = try times(in: object)
            var ids = try ids(in: object)
            if ids.isEmpty && seen != nil { ids = [LoginMerge.defaultId(name, created)] }
            let removal = Removal(time, seen: seen, ids: ids, renamed: object["renamed"] == .bool(true))
            deleted[login] = LoginMerge.newer(deleted[login], removal)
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
        var locked: [String] = [] // One for each file, so a device can be in it twice.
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
                locked.append(deviceId(in: name))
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
        outcome.otherPassphrase = locked.count
        outcome.locked = Set(locked).sorted()
        outcome.unreadable = unreadable
        outcome.wrote = publish
        outcome.conflicts = result.conflicts
        outcome.clamped = result.clamped
        outcome.kept = result.kept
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

    /// Seals this device's copy with the vault's new key, and returns the settings to store. For a
    /// passphrase change: the old passphrase then no longer opens the copy, and the next sync still
    /// knows what this device last published, so a login removed here before the change stays
    /// removed. When it cannot be done the settings come back unchanged, and the next sync writes
    /// the copy again from the vault. folder_sync.reseal_own_copy does the same.
    public static func resealOwnCopy(store: SyncStore, settings: SyncSettings, old: OpenVault,
                                     new: OpenVault) -> SyncSettings {
        let name = fileName(settings.device)
        guard !settings.device.isEmpty, !settings.written.isEmpty,
              let blob = store.read(name, limit: maxSyncFile), sha256(blob) == settings.written,
              let raw = try? Vault.sameKeyBytes(blob, old),
              let sealed = try? Vault.sealBytes(new, plaintext: raw),
              (try? store.write(name, sealed)) != nil else { return settings }
        return SyncSettings(device: settings.device, written: sha256(sealed))
    }

    /// Deletes `device`'s files in the folder that this vault's key does not open. For Manage
    /// devices: after a passphrase change, a device no longer in use leaves a file that the old
    /// passphrase still opens. Returns false when one could not be deleted.
    public static func removeLockedFiles(store: SyncStore, device: String, opened: OpenVault) -> Bool {
        var clean = true
        for name in store.names() where isDeviceFile(name) && deviceId(in: name) == device {
            guard let blob = store.read(name, limit: maxSyncFile), !Vault.sealed(with: opened, blob) else { continue }
            if (try? store.delete(name)) == nil { clean = false }
        }
        return clean
    }

    /// Deletes every device copy in `folder` that this vault's key did not seal. For the private
    /// folder of Sync over Wi-Fi, which only this app writes: such a copy is from before a
    /// passphrase change, so the old passphrase still opens it and this vault can no longer read
    /// it. Each device keeps its own vault and sends its copy again once it uses the new
    /// passphrase. Returns false when one could not be deleted.
    public static func deleteOtherKeys(folder: URL, opened: OpenVault) -> Bool {
        guard !opened.recoveryWrap.isEmpty else { return true }
        let store = DirectorySyncStore(folder: folder)
        var clean = true
        for name in store.names() where isDeviceFile(name) {
            guard let start = try? firstBytes(of: folder.appendingPathComponent(name),
                                              count: Vault.sealedPrefix(opened).count) else {
                clean = false
                continue
            }
            if !Vault.sealed(with: opened, start), (try? store.delete(name)) == nil { clean = false }
        }
        return clean
    }

    private static func firstBytes(of url: URL, count: Int) throws -> [UInt8] {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        return Array(try handle.read(upToCount: count) ?? Data())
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
