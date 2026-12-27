import Foundation
@testable import LocalPasswordKit
import XCTest

/// Sync over Wi-Fi between devices on this computer: the same cases as tests/test_wifi_sync.py
/// and WifiSyncTest.kt.
final class WifiSyncTests: XCTestCase {
    private let recovery = "one two three four five six seven eight"
    private var running: [WifiSync] = []
    private var folders: [URL] = []

    /// An in-memory stand-in for Bonjour: every member hears every other one.
    final class Bus {
        let lock = NSLock()
        var members: [Member] = []

        final class Member: WifiDiscovery {
            let bus: Bus
            var found: ((WifiPeer) -> Void)?
            var peer: WifiPeer?
            var denied: Bool { false }

            init(bus: Bus) { self.bus = bus }

            func start(port: UInt16, txt: [String: String], found: @escaping (WifiPeer) -> Void,
                       lost: @escaping (String) -> Void) throws {
                let me = try XCTUnwrap(BonjourDiscovery.peer(host: "127.0.0.1", port: port, txt: txt))
                bus.lock.lock()
                let others = bus.members
                self.found = found
                peer = me
                bus.members.append(self)
                bus.lock.unlock()
                for other in others {
                    if let theirs = other.peer { found(theirs) }
                    other.found?(me)
                }
            }

            func stop() {
                bus.lock.lock()
                bus.members.removeAll { $0 === self }
                bus.lock.unlock()
            }
        }

        func member() -> Member { Member(bus: self) }
    }

    final class Device {
        let folder: URL
        let opened: OpenVault
        var items: [SavedPassword]
        var settings: SyncSettings

        init(_ name: String, items: [SavedPassword], opened: OpenVault) throws {
            folder = FileManager.default.temporaryDirectory.appendingPathComponent("wifi-\(name)-\(UUID().uuidString)")
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            self.items = items
            self.opened = opened
            settings = SyncSettings(device: FolderSync.newDeviceId())
        }

        @discardableResult
        func merge(_ second: Int) throws -> SyncOutcome {
            let outcome = try FolderSync.sync(store: DirectorySyncStore(folder: folder), settings: settings,
                                              opened: opened, local: items,
                                              now: String(format: "2026-12-01T01:00:%02dZ", second))
            settings = outcome.settings
            if let merged = outcome.items { items = merged }
            return outcome
        }

        var copies: Int {
            ((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []).filter(FolderSync.isDeviceFile).count
        }
    }

    private lazy var shared: OpenVault = try! vault("shared passphrase")

    private func vault(_ passphrase: String) throws -> OpenVault {
        try Vault.create(passphrase: passphrase, recoveryKey: recovery, items: [], n: 1 << 14).vault
    }

    private func device(_ name: String, _ items: [SavedPassword], opened: OpenVault? = nil) throws -> Device {
        let made = try Device(name, items: items, opened: opened ?? shared)
        folders.append(made.folder)
        return made
    }

    private func service(_ device: Device, _ bus: Bus) throws -> WifiSync {
        let sync = try WifiSync(folder: device.folder, opened: device.opened, device: device.settings.device,
                                discovery: bus.member(), host: "127.0.0.1")
        running.append(sync)
        return sync
    }

    private func wait(_ condition: () -> Bool) {
        let deadline = Date().addingTimeInterval(15)
        while !condition(), Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
    }

    override func tearDown() {
        running.forEach { $0.stop() }
        running = []
        folders.forEach { try? FileManager.default.removeItem(at: $0) }
        folders = []
    }

    func testTwoDevicesSwapCopiesAndMerge() throws {
        let bus = Bus()
        let phone = try device("phone", [SavedPassword(name: "Bank", password: "bank-secret")])
        let laptop = try device("laptop", [SavedPassword(name: "Mail", password: "mail-secret")])
        try phone.merge(1)
        try laptop.merge(2)
        try service(phone, bus).start()
        try service(laptop, bus).start()
        wait { phone.copies == 2 && laptop.copies == 2 }
        XCTAssertEqual(phone.copies, 2)
        XCTAssertEqual(laptop.copies, 2)
        try phone.merge(3)
        try laptop.merge(4)
        XCTAssertEqual(phone.items.map(\.name).sorted(), ["Bank", "Mail"])
        XCTAssertEqual(laptop.items.map(\.name).sorted(), ["Bank", "Mail"])
        wait { self.running.allSatisfy { $0.status().devices == 1 } }
        XCTAssertTrue(running.allSatisfy { $0.status().devices == 1 && $0.status().running })
    }

    func testAfterAPassphraseChangeNoCopyOpensWithTheOldOne() throws {
        let phone = try device("phone", [SavedPassword(name: "Bank", password: "bank-secret")])
        let laptop = try device("laptop", [SavedPassword(name: "Mail", password: "mail-secret")])
        try phone.merge(1)
        try laptop.merge(1)
        let theirs = FolderSync.fileName(laptop.settings.device)
        try FileManager.default.copyItem(at: laptop.folder.appendingPathComponent(theirs),
                                         to: phone.folder.appendingPathComponent(theirs))
        try phone.merge(2)
        XCTAssertTrue(FolderSync.deleteOtherKeys(folder: phone.folder, opened: shared))
        XCTAssertEqual(phone.copies, 2, "copies this vault's key opens stay")

        try Data([1, 2, 3]).write(to: phone.folder.appendingPathComponent(FolderSync.fileName("0123456789abcdef")))
        let changed = try vault("changed passphrase")
        let store = DirectorySyncStore(folder: phone.folder)
        let moved = FolderSync.resealOwnCopy(store: store, settings: phone.settings, old: shared, new: changed)
        XCTAssertTrue(FolderSync.deleteOtherKeys(folder: phone.folder, opened: changed))
        let own = FolderSync.fileName(phone.settings.device)
        XCTAssertEqual(store.names(), [own])
        let blob = try XCTUnwrap(store.read(own, limit: FolderSync.maxSyncFile))
        XCTAssertThrowsError(try Vault.openSealed(secret: "shared passphrase", blob: blob))

        // The next sync goes on from this phone's own copy, under the same name.
        let next = try FolderSync.sync(store: store, settings: moved, opened: changed, local: phone.items,
                                       now: "2026-12-01T01:00:09Z")
        XCTAssertEqual(next.settings.device, phone.settings.device)
        XCTAssertFalse(next.wrote, "nothing changed, so the resealed copy stands")
    }

    func testAnExchangeStillRunningWhenSyncStopsSavesNothing() throws {
        let phone = try device("phone", [])
        let laptop = try device("laptop", [SavedPassword(name: "Mail", password: "mail-secret")])
        try laptop.merge(1)
        let name = laptop.settings.device
        let blob = try XCTUnwrap(DirectorySyncStore(folder: laptop.folder).read(FolderSync.fileName(name),
                                                                               limit: FolderSync.maxSyncFile))
        let running = try service(phone, Bus())
        running.start()
        running.stop()
        XCTAssertFalse(running.store.take(name, blob))
        XCTAssertEqual(phone.copies, 0)
        XCTAssertTrue(WifiCopyStore(folder: phone.folder, opened: shared, device: phone.settings.device).take(name, blob))
    }

    func testADeviceRelaysAnotherDevicesCopy() throws {
        let first = try device("first", [SavedPassword(name: "Bank", password: "bank-secret")])
        let hub = try device("hub", [])
        try first.merge(1)
        try hub.merge(2)
        let bus = Bus()
        try service(first, bus).start()
        try service(hub, bus).start()
        wait { hub.copies == 2 }
        running.forEach { $0.stop() }
        running = []
        let late = try device("late", [])
        try late.merge(3)
        let second = Bus()
        try service(hub, second).start()
        try service(late, second).start()
        wait { late.copies == 3 }
        XCTAssertEqual(late.copies, 3)
        try late.merge(4)
        XCTAssertEqual(late.items.map(\.name), ["Bank"])
    }

    func testAnotherVaultIsIgnored() throws {
        let bus = Bus()
        let mine = try device("mine", [SavedPassword(name: "Bank", password: "bank-secret")])
        let theirs = try device("theirs", [SavedPassword(name: "Mail", password: "mail-secret")],
                                opened: try vault("another passphrase"))
        try mine.merge(1)
        try theirs.merge(2)
        try service(mine, bus).start()
        try service(theirs, bus).start()
        Thread.sleep(forTimeInterval: 1.5)
        XCTAssertEqual(mine.copies, 1)
        XCTAssertEqual(theirs.copies, 1)
        XCTAssertTrue(running.allSatisfy { $0.status().devices == 0 })
    }

    func testAStrangerWhoConnectsGetsNothing() throws {
        let mine = try device("mine", [SavedPassword(name: "Bank", password: "bank-secret")])
        try mine.merge(1)
        let sync = try service(mine, Bus())
        sync.start()
        let stranger = try vault("stranger passphrase")
        let strangerFolder = FileManager.default.temporaryDirectory.appendingPathComponent("stranger-\(UUID().uuidString)")
        folders.append(strangerFolder)
        let store = WifiCopyStore(folder: strangerFolder, opened: stranger, device: FolderSync.newDeviceId())
        let connection = try Connection.connect(host: "127.0.0.1", port: sync.port, timeout: 5, readTimeout: 5)
        XCTAssertThrowsError(try WifiSession.run(connection, initiator: true, key: try WifiSyncProtocol.syncKey(stranger),
                                                 store: store))
        connection.close()
        XCTAssertFalse(FileManager.default.fileExists(atPath: strangerFolder.path))
        XCTAssertEqual(sync.status().devices, 0)
    }

    func testOnlyLocalAddresses() {
        for address in ["10.1.2.3", "172.16.0.1", "172.31.255.255", "192.168.1.20", "169.254.3.4", "fe80::1%en0",
                        "fd12::1", "::ffff:192.168.1.2"] {
            XCTAssertTrue(WifiNetwork.isLocal(address), address)
        }
        for address in ["8.8.8.8", "172.32.0.1", "100.64.0.1", "1.1.1.1", "2001:4860::8888", "::ffff:8.8.8.8",
                        "0.0.0.0", "127.0.0.1", "::1", "example.com", ""] {
            XCTAssertFalse(WifiNetwork.isLocal(address), address)
        }
        XCTAssertTrue(WifiNetwork.isLocal("127.0.0.1", allowLoopback: true))
        XCTAssertTrue(WifiNetwork.isLocal("::1", allowLoopback: true))
    }

    func testStopWipesTheKey() throws {
        let mine = try device("mine", [])
        try mine.merge(1)
        let sync = try service(mine, Bus())
        sync.start()
        sync.stop()
        XCTAssertTrue(sync.key.allSatisfy { $0 == 0 })
        XCTAssertFalse(sync.status().running)
    }

    func testTxtRecordsRoundTrip() {
        let record = BonjourDiscovery.encodeTXT(["n": String(repeating: "1", count: 32), "t": String(repeating: "2", count: 32)])
        let values = BonjourDiscovery.decodeTXT(record)
        XCTAssertNotNil(BonjourDiscovery.peer(host: "192.168.1.2", port: 4000, txt: values))
        XCTAssertNil(BonjourDiscovery.peer(host: "192.168.1.2", port: 4000, txt: ["n": "zz"]))
        XCTAssertEqual(BonjourDiscovery.decodeTXT([3] + Array("a=b".utf8) + [0, 7] + Array("novalue".utf8)), ["a": "b"])
    }

    /// Two announcements through mDNSResponder find each other. Skipped where macOS refuses
    /// this process the local network, as on some CI runners.
    func testBonjourFindsAnotherAnnouncement() throws {
        let first = BonjourDiscovery()
        let second = BonjourDiscovery()
        let lock = NSLock()
        var heard: Set<String> = []
        let found: (WifiPeer) -> Void = { peer in
            lock.lock()
            heard.insert(peer.name)
            lock.unlock()
        }
        let a = String(repeating: "11", count: 16), b = String(repeating: "33", count: 16)
        try first.start(port: 41011, txt: ["n": a, "t": String(repeating: "22", count: 16)], found: found, lost: { _ in })
        try second.start(port: 41012, txt: ["n": b, "t": String(repeating: "44", count: 16)], found: found, lost: { _ in })
        defer {
            first.stop()
            second.stop()
        }
        let deadline = Date().addingTimeInterval(20)
        var done = false
        while !done, Date() < deadline {
            Thread.sleep(forTimeInterval: 0.1)
            lock.lock()
            done = heard.isSuperset(of: [a, b])
            lock.unlock()
        }
        if !done && (first.denied || second.denied) {
            throw XCTSkip("macOS refused this process local network access")
        }
        XCTAssertTrue(done, "mDNSResponder did not report both announcements: \(heard)")
    }
}
