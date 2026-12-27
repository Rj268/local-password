import Foundation
import LocalPasswordKit
import XCTest

/// Sync folder merges, checked against sync_vectors.json, sync_random_vectors.json and
/// computer.lpsync, which the desktop and Android tests use too, and two devices syncing
/// through a real folder.
final class FolderSyncTests: XCTestCase {
    private var folder: URL!

    override func setUpWithError() throws {
        folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: folder)
    }

    private func copy(of data: [String: JSONValue]) throws -> DeviceCopy {
        var object = data
        object["format"] = .string(FolderSync.format)
        object["version"] = .int(FolderSync.codeVersion)
        return try FolderSync.decode(Array(try JSONValue.object(object).encoded()))
    }

    private func checkVectors(_ file: String, atLeast: Int) throws {
        let cases = try XCTUnwrap(SharedFixtures.json(file)["cases"]?.arrayValue).objects
        XCTAssertGreaterThanOrEqual(cases.count, atLeast)
        for vector in cases {
            let name = vector["name"]?.stringValue ?? "?"
            let local = try (vector["local"]?.arrayValue ?? []).objects.map { try Entries.entry(from: $0) }
            let base = try vector["base"]?.objectValue.map { try copy(of: $0) }
            let peers = try (vector["peers"]?.arrayValue ?? []).objects.map { try copy(of: $0) }
            let forget = (vector["forget"]?.objectValue ?? [:]).compactMapValues(\.stringValue)
            let result = try FolderSync.merge(local: local, base: base, peers: peers,
                                              device: vector["device"]!.stringValue!, now: vector["now"]!.stringValue!,
                                              forget: forget)
            let expect = try XCTUnwrap(vector["expect"]?.objectValue)
            let written = try XCTUnwrap(JSONValue.parse(Data(try FolderSync.encode(result.copy))).objectValue)
            XCTAssertEqual(written["entries"], expect["entries"], name)
            XCTAssertEqual(written["deleted"], expect["deleted"], name)
            let items = try result.items.map { JSONValue.object(try FolderSync.entryJson($0)) }
            XCTAssertEqual(items, expect["entries"]?.arrayValue?.objects.compactMap { $0["entry"] }, name)
            XCTAssertEqual(
                [result.added, result.updated, result.removed, result.conflicts, result.clamped, result.kept].map(Int64.init),
                ["added", "updated", "removed", "conflicts", "clamped", "kept"].map { expect[$0]?.intValue ?? -1 },
                name)
            XCTAssertEqual(JSONValue.object(result.copy.forgotten.mapValues { .string($0) }), expect["forgotten"], name)
        }
    }

    func testMergeMatchesTheSharedVectors() throws {
        try checkVectors("sync_vectors.json", atLeast: 50)
    }

    func testMergeMatchesTheRandomVectors() throws {
        try checkVectors("sync_random_vectors.json", atLeast: 40)
    }

    // MARK: Manage devices

    func testARemovedDeviceIsDeletedEverywhereAndItsLoginsStay() throws {
        let key = try opened()
        let computer = Device([SavedPassword(name: "Email", password: "one", modified: stamp(1))], id("a"), key, folder)
        let oldPhone = Device([SavedPassword(name: "Only on the old phone", password: "x", modified: stamp(2))], id("c"),
                              key, folder)
        let newPhone = Device([], id("d"), key, folder)
        try computer.sync(1)
        try oldPhone.sync(3)
        try newPhone.sync(4)
        let before = try computer.sync(5)
        XCTAssertEqual(before.devices, 2)
        XCTAssertEqual(before.peers.first?.kind, "iphone")

        let outcome = try FolderSync.sync(store: computer.store, settings: computer.settings, opened: key,
                                          local: computer.items, now: stamp(6), forget: [id("c"): stamp(6)])
        computer.settings = outcome.settings
        if let changed = outcome.items { computer.items = changed }
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.appendingPathComponent(FolderSync.fileName(id("c"))).path))
        XCTAssertEqual(outcome.peers.map(\.device), [id("d")])
        XCTAssertEqual(outcome.devices, 1)
        XCTAssertNotNil(computer.entry("Only on the old phone"))
        XCTAssertEqual(try newPhone.sync(7).devices, 1)

        // Still in use: its next change brings it back.
        oldPhone.items.append(SavedPassword(name: "New", password: "y", modified: stamp(8)))
        try oldPhone.sync(9)
        XCTAssertEqual(try computer.sync(10).devices, 2)
    }

    func testCopiesRoundTripKindAndRemovalsAndIgnoreUnknownKinds() throws {
        let copy = DeviceCopy(device: id("a"), written: stamp(1), entries: [], deleted: [:], kind: "ipad",
                              forgotten: [id("c"): stamp(1)])
        XCTAssertEqual(try FolderSync.decode(try FolderSync.encode(copy)), copy)
        var odd = copy
        odd.kind = "toaster"
        XCTAssertEqual(try FolderSync.decode(try FolderSync.encode(odd)).kind, "")
        var plain = copy
        plain.kind = ""
        plain.forgotten = [:]
        XCTAssertFalse(String(decoding: try FolderSync.encode(plain), as: UTF8.self).contains("forgotten"))
    }

    func testOpensAndMergesACopyWrittenByTheComputer() throws {
        let blob = try SharedFixtures.bytes("computer.lpsync")
        let (opened, raw) = try Vault.openSealed(secret: "correct horse battery", blob: blob)
        let copy = try FolderSync.decode(raw)
        XCTAssertEqual(copy.device, "c0ffee00c0ffee00")
        XCTAssertEqual(copy.entries.map(\.name), ["Email", "Router"])
        XCTAssertEqual(copy.deleted, [RemovedLogin("Old site"): Removal("2026-11-25T09:00:00Z")])
        XCTAssertEqual(copy.entries.first?.changed, "2026-11-20T10:00:00Z")
        XCTAssertEqual(try Vault.sameKeyBytes(blob, opened), raw)
        XCTAssertNoThrow(try Vault.openSealed(secret: "ONE two three four five six seven eight", blob: blob))

        try Data(blob).write(to: folder.appendingPathComponent("local-password-c0ffee00c0ffee00.lpsync"))
        let local = [SavedPassword(name: "Old site", password: "x", modified: "2026-11-01T00:00:00Z")]
        let outcome = try FolderSync.sync(store: DirectorySyncStore(folder: folder),
                                          settings: SyncSettings(device: String(repeating: "a", count: 16)),
                                          opened: opened, local: local, now: "2026-11-30T13:00:00Z")
        let merged = try XCTUnwrap(outcome.items)
        XCTAssertEqual(merged.map(\.name), ["Email", "Router"])
        XCTAssertEqual(merged[1].password, "router-\u{e9}-secret")
        XCTAssertEqual(merged[1].extras["totp"], .string("JBSWY3DPEHPK3PXP"))
        XCTAssertEqual(merged[0].history.map(\.password), ["mail-secret-1"])
        XCTAssertEqual(outcome.devices, 1)
        XCTAssertTrue(FileManager.default.fileExists(
            atPath: folder.appendingPathComponent(FolderSync.fileName(String(repeating: "a", count: 16))).path))
    }

    // MARK: Devices sharing a folder

    private final class Device {
        var items: [SavedPassword]
        var settings: SyncSettings
        var opened: OpenVault
        let store: SyncStore

        init(_ items: [SavedPassword], _ device: String, _ opened: OpenVault, _ folder: URL,
             coordinated: Bool = false) {
            self.items = items
            settings = SyncSettings(device: device)
            self.opened = opened
            store = coordinated ? CoordinatedSyncStore(folder: folder) : DirectorySyncStore(folder: folder)
        }

        @discardableResult
        func sync(_ second: Int) throws -> SyncOutcome {
            let outcome = try FolderSync.sync(store: store, settings: settings, opened: opened, local: items,
                                              now: FolderSyncTests.stamp(second))
            settings = outcome.settings
            if let changed = outcome.items { items = changed }
            return outcome
        }

        func entry(_ name: String) -> SavedPassword? {
            items.first { $0.name == name }
        }

        /// Like the app's screens: an edit moves modified, and a new password puts the old one in the history.
        func edit(_ name: String, _ second: Int, _ change: (inout SavedPassword) -> Void) {
            items = items.map { item in
                guard item.name == name else { return item }
                var next = item
                change(&next)
                next.modified = FolderSyncTests.stamp(second)
                if next.password != item.password {
                    let old = PasswordRevision(password: item.password, replacedAt: next.modified)
                    next.history = Array(([old] + item.history).prefix(5))
                }
                return next
            }
        }

        @discardableResult
        func remove(_ name: String) throws -> SavedPassword {
            items.remove(at: try XCTUnwrap(items.firstIndex { $0.name == name }))
        }

        /// What the app does with this device's copy when its passphrase changes.
        func changeKey(_ new: OpenVault) {
            settings = FolderSync.resealOwnCopy(store: store, settings: settings, old: opened, new: new)
            opened = new
        }
    }

    /// Enough syncs for every change to reach every device.
    private func settle(_ second: Int, _ devices: Device...) throws {
        for round in 0..<3 {
            for (index, device) in devices.enumerated() { try device.sync(second + round * devices.count + index) }
        }
    }

    private func login(_ name: String, _ password: String, _ second: Int = 0, username: String = "") -> SavedPassword {
        SavedPassword(name: name, password: password, username: username, created: stamp(second), modified: stamp(second))
    }

    private static func stamp(_ second: Int) -> String {
        String(format: "2026-12-01T00:%02d:%02dZ", second / 60, second % 60)
    }

    private func stamp(_ second: Int) -> String { Self.stamp(second) }

    private func opened(_ passphrase: String = "shared passphrase") throws -> OpenVault {
        try Vault.create(passphrase: passphrase, recoveryKey: "one two three four five six seven eight", items: [],
                         n: 1 << 14).vault
    }

    private func id(_ letter: Character) -> String { String(repeating: letter, count: 16) }

    func testDevicesSyncThroughCoordinatedFileAccess() throws {
        // The store the iPhone app uses for folders in Files, against a plain folder here.
        let key = try opened()
        let a = Device([SavedPassword(name: "Email", password: "one", modified: stamp(1))], id("a"), key, folder,
                       coordinated: true)
        let b = Device([], id("b"), key, folder, coordinated: true)
        XCTAssertTrue(a.store.available)
        try a.sync(10)
        XCTAssertEqual(try b.sync(11).added, 1)
        XCTAssertEqual(b.entry("Email")?.password, "one")
        XCTAssertEqual(Set(b.store.names()), [FolderSync.fileName(id("a")), FolderSync.fileName(id("b"))])
        XCTAssertNil(b.store.read(FolderSync.fileName(id("a")), limit: 10), "larger than the limit")
        try b.store.delete(FolderSync.fileName(id("b")))
        XCTAssertEqual(b.store.names(), [FolderSync.fileName(id("a"))])
        XCTAssertFalse(CoordinatedSyncStore(folder: folder.appendingPathComponent("gone")).available)
    }

    func testTwoDevicesExchangeAddsEditsAndDeletions() throws {
        let key = try opened()
        let start = [SavedPassword(name: "Email", password: "one", modified: stamp(1)),
                     SavedPassword(name: "Bank", password: "bank", modified: stamp(1))]
        let a = Device(start, id("a"), key, folder), b = Device(start, id("b"), key, folder)
        try a.sync(10)
        try b.sync(11)

        a.items.append(SavedPassword(name: "Shop", password: "shop", modified: stamp(20)))
        try a.sync(21)
        XCTAssertEqual(try b.sync(22).added, 1)
        XCTAssertEqual(b.entry("Shop")?.password, "shop")

        b.items = b.items.map { item in
            guard item.name == "Email" else { return item }
            var changed = item
            changed.password = "two"
            changed.modified = stamp(30)
            return changed
        }
        try b.sync(31)
        try a.sync(32)
        XCTAssertEqual(a.entry("Email")?.password, "two")
        XCTAssertEqual(a.entry("Email")?.history.first?.password, "one")

        a.items.removeAll { $0.name == "Bank" }
        try a.sync(40)
        XCTAssertEqual(try b.sync(41).removed, 1)
        XCTAssertNil(b.entry("Bank"))

        XCTAssertFalse(try a.sync(50).wrote)
        XCTAssertFalse(try b.sync(51).wrote)
        XCTAssertEqual(a.items.map { "\($0.name)=\($0.password)" }.sorted(),
                       b.items.map { "\($0.name)=\($0.password)" }.sorted())
    }

    /// The password changed on one device, and then something else on one that had not synced yet.
    func testAnotherChangeNeverBringsAnOldPasswordBack() throws {
        let key = try opened()
        func passkeys(lastUsed: String?) -> [String: JSONValue] {
            var passkey: [String: JSONValue] = [
                "credential_id": .string("YQ"), "rp_id": .string("bank.example"), "algorithm": .int(-7), "private_key": .string("eA"),
            ]
            passkey["last_used"] = lastUsed.map { .string($0) }
            return ["passkeys": .array([.object(passkey)])]
        }
        let used = passkeys(lastUsed: stamp(40))
        let changes: [(String, (Device) -> Void)] = [
            ("a star", { $0.items[0].favorite = true }),
            ("the archive", { $0.items[0].archived = true }),
            ("a note", { $0.edit("Bank", 40) { $0.notes = "n" } }),
            ("a website code", { $0.edit("Bank", 40) { $0.extras["totp"] = .string("JBSWY3DPEHPK3PXP") } }),
            ("a new name", { $0.edit("Bank", 40) { $0.name = "Credit union" } }),
            ("a passkey sign-in", { $0.items[0].extras = used }),
        ]
        for (what, change) in changes {
            let shared = folder.appendingPathComponent(what)
            try FileManager.default.createDirectory(at: shared, withIntermediateDirectories: true)
            var start = login("Bank", "bank-one", username: "me")
            start.extras = passkeys(lastUsed: nil)
            let here = Device([start], id("a"), key, shared), there = Device([start], id("b"), key, shared)
            try settle(10, here, there)
            there.edit("Bank", 30) { $0.password = "bank-two" }
            try there.sync(31)
            change(here)
            let changed = here.items[0]
            try settle(50, here, there)
            for device in [here, there] {
                XCTAssertEqual(device.items.count, 1, what)
                let item = device.items[0]
                XCTAssertEqual(item.password, "bank-two", what)
                XCTAssertEqual(item.history.map(\.password), ["bank-one"], what)
                XCTAssertEqual([item.name, item.notes], [changed.name, changed.notes], what)
                XCTAssertEqual([item.favorite, item.archived], [changed.favorite, changed.archived], what)
                XCTAssertEqual(item.extras, changed.extras, what)
            }
        }
    }

    func testADeletionDoesNotTakeAnUnseenPasswordAlong() throws {
        let key = try opened()
        let start = [login("Email", "email-one"), login("Bank", "bank-one")]
        let a = Device(start, id("a"), key, folder), b = Device(start, id("b"), key, folder)
        try settle(10, a, b)
        b.edit("Bank", 30) { $0.password = "bank-two" }
        try b.sync(31)
        try a.remove("Bank")
        XCTAssertEqual(try a.sync(40).kept, 1)
        try settle(50, a, b)
        for device in [a, b] { XCTAssertEqual(device.entry("Bank")?.password, "bank-two") }
        // Removed again, now that this device has the new password.
        let gone = try a.remove("Bank")
        XCTAssertEqual(try a.sync(60).kept, 0)
        try settle(70, a, b)
        for device in [a, b] { XCTAssertEqual(device.items.map(\.name), ["Email"]) }
        // Undo after the removal has synced.
        a.items.append(gone)
        XCTAssertEqual(try a.sync(80).removed, 0)
        try settle(90, a, b)
        for device in [a, b] { XCTAssertEqual(Set(device.items.map(\.name)), ["Email", "Bank"]) }
    }

    func testRenamesAndTwoAccountsUnderOneNameLoseNothing() throws {
        let key = try opened()
        let start = [login("Bank", "bank-one")]
        let a = Device(start, id("a"), key, folder), b = Device(start, id("b"), key, folder)
        try settle(10, a, b)
        a.edit("Bank", 20) { $0.name = "Credit union" }
        b.edit("Bank", 25) { $0.name = "My bank" }
        a.items.append(login("Shop", "for-ann", 20, username: "ann"))
        b.items.append(login("Shop", "for-bob", 25, username: "bob"))
        try a.sync(30)
        try settle(40, a, b)
        for device in [a, b] {
            XCTAssertEqual(device.items.map { "\($0.name)=\($0.password)" }.sorted(),
                           ["My bank=bank-one", "Shop (2)=for-bob", "Shop=for-ann"])
        }
    }

    /// Swift finds an accent typed as one character or as two equal, so it needs its own care to keep both logins.
    func testNamesThatOnlyLookTheSameAreBothKept() throws {
        let key = try opened()
        let composed = "Caf\u{e9}", decomposed = "Cafe\u{301}"
        XCTAssertEqual(composed, decomposed)
        let a = Device([login(composed, "one", 1, username: "ann")], id("a"), key, folder)
        let b = Device([login(decomposed, "two", 2, username: "bob")], id("b"), key, folder)
        try settle(10, a, b)
        for device in [a, b] {
            XCTAssertEqual(Set(device.items.map(\.password)), ["one", "two"])
            XCTAssertEqual(Set(device.items.map { Entries.nameKey($0.name) }).count, 2)
        }
        let stored = #"{"version": 2, "entries": [{"name": "Caf\u00e9", "password": "one"}, {"name": "Cafe\u0301", "password": "two"}]}"#
        XCTAssertEqual(try Entries.parse(stored).map(\.password).sorted(), ["one", "two"])
    }

    func testACopyWithMalformedTimesIsDamaged() throws {
        let copy = try FolderSync.merge(local: [login("Email", "email-one")], base: nil, peers: [], device: id("e"),
                                        now: stamp(1)).copy
        var good = try XCTUnwrap(JSONValue.parse(Data(try FolderSync.encode(copy))).objectValue)
        good["deleted"] = .array([.object([
            "name": .string("Bank"), "deleted": .string(stamp(1)), "created": .string(stamp(0)), "others": .string(stamp(0)),
        ])])
        let back = try FolderSync.decode(Array(try JSONValue.object(good).encoded()))
        XCTAssertEqual(back.entries.map(\.times), copy.entries.map(\.times))
        XCTAssertEqual(back.deleted[RemovedLogin("Bank", created: stamp(0))]?.ids, ["\(stamp(0)) Bank"])
        let broken: [(String, String, JSONValue)] = [
            ("entries", "others", .int(5)), ("entries", "fields", .array([])),
            ("entries", "fields", .object(["url": .int(5)])), ("entries", "ids", .string("x")),
            ("entries", "ids", .array([.int(5)])), ("deleted", "created", .int(5)), ("deleted", "others", .null),
            ("deleted", "ids", .object([:])),
        ]
        for (part, name, value) in broken {
            var bad = good
            var row = try XCTUnwrap(good[part]?.arrayValue?.objects.first)
            row[name] = value
            bad[part] = .array([.object(row)])
            XCTAssertThrowsError(try FolderSync.decode(Array(try JSONValue.object(bad).encoded())), "\(part) \(name)") {
                XCTAssertEqual(($0 as? VaultError)?.message, "A synced copy is damaged.")
            }
        }
    }

    func testCopiesWithAnotherPassphraseOrHalfCopiedAreSkipped() throws {
        let key = try opened()
        let other = try opened("another passphrase")
        try Device([SavedPassword(name: "Secret", password: "x")], id("d"), other, folder).sync(1)
        try Device([SavedPassword(name: "Shop", password: "s")], id("e"), key, folder).sync(2)
        let file = folder.appendingPathComponent(FolderSync.fileName(id("e")))
        let whole = try Data(contentsOf: file)
        try whole.prefix(whole.count / 2).write(to: file)

        let a = Device([], id("a"), key, folder)
        let outcome = try a.sync(10)
        XCTAssertEqual(outcome.otherPassphrase, 1)
        XCTAssertEqual(outcome.unreadable, 1)
        XCTAssertNil(a.entry("Secret"))
        XCTAssertNil(a.entry("Shop"))

        try whole.write(to: file)
        try a.sync(11)
        XCTAssertEqual(a.entry("Shop")?.password, "s")

        let store = DirectorySyncStore(folder: folder)
        let found = FolderSync.unlockOtherCopy(store: store, settings: a.settings, opened: key,
                                               secret: "another passphrase")
        XCTAssertEqual(found?.dataKey, other.dataKey)
        XCTAssertNil(FolderSync.unlockOtherCopy(store: store, settings: a.settings, opened: key,
                                                secret: "wrong passphrase"))
    }

    func testAPhoneWithNoVaultJoinsTheOtherDevices() throws {
        let key = try opened()
        let a = Device([SavedPassword(name: "Email", password: "e", modified: stamp(1))], id("a"), key, folder)
        let b = Device([SavedPassword(name: "Bank", password: "b", modified: stamp(2))], id("b"), key, folder)
        try a.sync(1)
        try b.sync(2)
        try a.sync(3)
        try Device([SavedPassword(name: "Secret", password: "x")], id("d"), try opened("another passphrase"), folder)
            .sync(4)
        let store = DirectorySyncStore(folder: folder)

        let empty = folder.appendingPathComponent("empty")
        try FileManager.default.createDirectory(at: empty, withIntermediateDirectories: true)
        XCTAssertFalse(FolderSync.hasDeviceFiles(store: DirectorySyncStore(folder: empty)))
        XCTAssertFalse(FolderSync.hasDeviceFiles(
            store: DirectorySyncStore(folder: folder.appendingPathComponent("missing"))))
        XCTAssertTrue(FolderSync.hasDeviceFiles(store: store))
        XCTAssertThrowsError(try FolderSync.join(store: DirectorySyncStore(folder: empty), secret: "shared passphrase")) {
            XCTAssertEqual(($0 as? VaultError)?.message, "No other device has synced to this folder yet.")
        }
        XCTAssertThrowsError(try FolderSync.join(store: store, secret: "wrong passphrase")) {
            XCTAssertEqual(($0 as? VaultError)?.message,
                           "That passphrase or recovery key did not open the files in this folder.")
        }

        for secret in ["shared passphrase", "  ONE two three four five six seven EIGHT "] {
            let joined = try FolderSync.join(store: store, secret: secret, now: stamp(10))
            XCTAssertEqual(joined.vault.dataKey, key.dataKey)
            XCTAssertEqual(joined.vault.passphraseWrap, key.passphraseWrap)
            XCTAssertEqual(joined.vault.items.map(\.name).sorted(), ["Bank", "Email"])
            XCTAssertEqual(joined.devices, 2)
            XCTAssertEqual(joined.otherPassphrase, 1)
            XCTAssertEqual(joined.settings.written, "")
            XCTAssertNotNil(joined.settings.device.range(of: "^[0-9a-f]{16}$", options: .regularExpression))
        }

        let joined = try FolderSync.join(store: store, secret: "shared passphrase", now: stamp(10))
        let shop = SavedPassword(name: "Shop", password: "s", modified: stamp(11))
        let c = Device(joined.vault.items + [shop], joined.settings.device, joined.vault, folder)
        XCTAssertEqual(try c.sync(11).removed, 0)
        try a.sync(12)
        XCTAssertEqual(a.items.map(\.name).sorted(), ["Bank", "Email", "Shop"])
    }

    func testALoginRemovedBeforeAPassphraseChangeStaysRemoved() throws {
        let old = try opened()
        let start = [login("Email", "email-one"), login("Bank", "bank-one")]
        let a = Device(start, id("a"), old, folder), b = Device(start, id("b"), old, folder, coordinated: true)
        try settle(10, a, b)
        try a.remove("Bank")
        try a.sync(20)
        // b has not synced since. a changes its passphrase, and b takes the new one over.
        let changed = try opened("changed passphrase")
        a.changeKey(changed)
        let own = try XCTUnwrap(a.store.read(FolderSync.fileName(id("a")), limit: FolderSync.maxSyncFile))
        XCTAssertNil(try Vault.sameKeyBytes(own, old))
        XCTAssertEqual(try a.sync(30).otherPassphrase, 1)
        b.changeKey(try XCTUnwrap(FolderSync.unlockOtherCopy(store: b.store, settings: b.settings, opened: old,
                                                             secret: "changed passphrase")))
        try settle(40, a, b)
        for device in [a, b] { XCTAssertEqual(device.items.map(\.name), ["Email"]) }
        XCTAssertEqual([a, b].map(\.settings.device), [id("a"), id("b")])
        XCTAssertEqual(try a.sync(60).otherPassphrase, 0)
    }

    func testACopyThatIsNotThisDevicesLastOneIsNotSealedAgain() throws {
        let old = try opened(), changed = try opened("changed passphrase")
        let a = Device([login("Email", "email-one")], id("a"), old, folder)
        try a.sync(1)
        let file = folder.appendingPathComponent(FolderSync.fileName(id("a")))
        let before = try Data(contentsOf: file)
        for settings in [SyncSettings(device: id("a")), SyncSettings(device: id("a"), written: String(repeating: "0", count: 64)),
                         SyncSettings(written: a.settings.written)] {
            XCTAssertEqual(FolderSync.resealOwnCopy(store: a.store, settings: settings, old: old, new: changed), settings)
        }
        XCTAssertEqual(FolderSync.resealOwnCopy(store: a.store, settings: a.settings, old: changed, new: changed), a.settings,
                       "sealed with another key")
        XCTAssertEqual(try Data(contentsOf: file), before)
    }

    func testAFileOnlyTheOldPassphraseOpensIsListedAndCanBeRemoved() throws {
        let old = try opened(), changed = try opened("changed passphrase")
        try Device([login("Lost", "x")], id("d"), old, folder).sync(1)
        try FileManager.default.copyItem(at: folder.appendingPathComponent(FolderSync.fileName(id("d"))),
                                         to: folder.appendingPathComponent("local-password-\(id("d")).sync-conflict-1.lpsync"))
        let a = Device([login("Email", "email-one")], id("a"), changed, folder, coordinated: true)
        let b = Device([login("Email", "email-one")], id("b"), changed, folder)
        try settle(10, a, b)
        var outcome = try a.sync(20)
        XCTAssertEqual(outcome.otherPassphrase, 2)
        XCTAssertEqual(outcome.locked, [id("d")])

        XCTAssertTrue(FolderSync.removeLockedFiles(store: a.store, device: id("b"), opened: changed),
                      "a file this vault opens is never removed")
        XCTAssertTrue(FolderSync.removeLockedFiles(store: a.store, device: id("d"), opened: changed))
        XCTAssertEqual(Set(a.store.names()), [FolderSync.fileName(id("a")), FolderSync.fileName(id("b"))])
        outcome = try a.sync(30)
        XCTAssertEqual(outcome.locked, [])
    }

    func testAReplacedVaultMergesAndASharedDeviceNameSplits() throws {
        let key = try opened()
        let start = [SavedPassword(name: "Email", password: "one"), SavedPassword(name: "Bank", password: "b")]
        let a = Device(start, id("a"), key, folder), b = Device(start, id("b"), key, folder)
        try a.sync(1)
        try b.sync(2)

        a.items = [try XCTUnwrap(a.entry("Email"))]
        a.settings = FolderSync.forgetBase(a.settings)
        let outcome = try a.sync(3)
        XCTAssertEqual(outcome.removed, 0)
        XCTAssertEqual(Set(a.items.map(\.name)), ["Email", "Bank"])
        XCTAssertNotEqual(a.settings.device, id("a"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.appendingPathComponent(FolderSync.fileName(id("a"))).path))
        let names = try FileManager.default.contentsOfDirectory(atPath: folder.path)
        XCTAssertEqual(names.filter(FolderSync.isDeviceFile).count, 2)
    }

    func testRefusesWithoutAFolderAndRejectsNewerCopies() throws {
        let missing = DirectorySyncStore(folder: folder.appendingPathComponent("gone"))
        XCTAssertThrowsError(try FolderSync.sync(store: missing, settings: SyncSettings(), opened: try opened(), local: []))
        let raw = String(decoding: try FolderSync.encode(DeviceCopy(device: id("f"), written: stamp(1), entries: [], deleted: [:])),
                         as: UTF8.self)
            .replacingOccurrences(of: "\"version\":1", with: "\"version\":4")
        XCTAssertThrowsError(try FolderSync.decode(Array(raw.utf8))) { error in
            XCTAssertTrue((error as? VaultError)?.message.contains("newer version") == true)
        }
        XCTAssertTrue(FolderSync.isDeviceFile("local-password-0123456789abcdef.sync-conflict-20261201-120000-ABC.lpsync"))
        XCTAssertFalse(FolderSync.isDeviceFile("local-password-0123.lpsync"))
        XCTAssertFalse(FolderSync.isDeviceFile(".local-password-0123456789abcdef.lpsync.tmp"))
    }
}
