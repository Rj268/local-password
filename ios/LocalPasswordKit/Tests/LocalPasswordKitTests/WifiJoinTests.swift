import Foundation
@testable import LocalPasswordKit
import XCTest

/// Join over Wi-Fi on this computer: the same cases as tests/test_wifi_join.py and WifiJoinTest.kt.
final class WifiJoinTests: XCTestCase {
    private var running: [WifiJoin.DeviceOffer] = []

    /// An in-memory stand-in for Bonjour. Port 0 only listens, as the real one does.
    final class Bus {
        let lock = NSLock()
        let host: String
        var announced: [(peer: WifiPeer, txt: [String: String], owner: ObjectIdentifier)] = []
        var listeners: [(owner: ObjectIdentifier, found: (WifiPeer) -> Void)] = []
        var ports: [UInt16] = []

        init(host: String = "127.0.0.1") { self.host = host }

        final class Member: WifiDiscovery {
            let bus: Bus
            var denied: Bool { false }

            init(bus: Bus) { self.bus = bus }

            func start(port: UInt16, txt: [String: String], found: @escaping (WifiPeer) -> Void,
                       lost: @escaping (String) -> Void) throws {
                let me = ObjectIdentifier(self)
                bus.lock.lock()
                bus.ports.append(port)
                var tell: [(WifiPeer) -> Void] = []
                var heard: [WifiPeer] = bus.announced.map(\.peer)
                if port != 0 {
                    let peer = try XCTUnwrap(BonjourDiscovery.peer(host: bus.host, port: port, txt: txt))
                    bus.announced.append((peer, txt, me))
                    tell = bus.listeners.map(\.found)
                    heard = heard.filter { $0 != peer }
                    for listener in tell { listener(peer) }
                }
                bus.listeners.append((me, found))
                bus.lock.unlock()
                for peer in heard { found(peer) }
            }

            func stop() {
                let me = ObjectIdentifier(self)
                bus.lock.lock()
                bus.announced.removeAll { $0.owner == me }
                bus.listeners.removeAll { $0.owner == me }
                bus.lock.unlock()
            }
        }

        func member() -> Member { Member(bus: self) }
    }

    override func tearDown() {
        running.forEach { $0.stop() }
        running = []
        super.tearDown()
    }

    private func payload() -> [UInt8] { Array("LPV2".utf8) + WifiSyncProtocol.randomBytes(200) }

    private func offer(_ bus: Bus, _ payload: [UInt8]) throws -> WifiJoin.DeviceOffer {
        let offer = try WifiJoin.DeviceOffer(payload: payload, discovery: bus.member(), host: "127.0.0.1")
        try offer.start()
        running.append(offer)
        return offer
    }

    private func join(_ bus: Bus, _ code: String) throws -> [UInt8] {
        try WifiJoin.join(code: code, discovery: { bus.member() }, seconds: 3, allowLoopback: true)
    }

    func testTheCodeAloneBringsTheVault() throws {
        let bus = Bus()
        let vault = payload()
        let waiting = try offer(bus, vault)
        XCTAssertTrue(waiting.announced)
        XCTAssertEqual(try join(bus, waiting.code), vault)
        XCTAssertTrue(waiting.sent)
    }

    func testAWrongCodeCountsAsOneWrongCode() throws {
        let bus = Bus()
        let waiting = try offer(bus, payload())
        let wrong = waiting.code == "000000" ? "111111" : "000000"
        XCTAssertThrowsError(try join(bus, wrong))
        XCTAssertEqual(waiting.offer.wrongCodes, 1)
        XCTAssertFalse(waiting.sent)
    }

    func testWithTwoOffersTheCodePicksItsOwn() throws {
        let bus = Bus()
        let first = try offer(bus, payload())
        let secondVault = payload()
        var second = try offer(bus, secondVault)
        while second.code == first.code {
            second.stop()
            second = try offer(bus, secondVault)
        }
        XCTAssertEqual(try join(bus, second.code), secondVault)
        XCTAssertFalse(first.sent)
    }

    func testNothingWaitingSaysSo() {
        XCTAssertThrowsError(try WifiJoin.join(code: "123456", discovery: { Bus().member() }, seconds: 0.3,
                                               allowLoopback: true)) { error in
            XCTAssertEqual((error as? VaultError)?.message, WifiJoin.noDeviceFound)
        }
    }

    func testABadCodeIsRefusedBeforeLooking() {
        var looked = false
        XCTAssertThrowsError(try WifiJoin.join(code: "12ab", discovery: {
            looked = true
            return Bus().member()
        }))
        XCTAssertFalse(looked)
    }

    func testTheAnnouncementSaysNothingAboutTheVault() throws {
        let bus = Bus()
        _ = try offer(bus, payload())
        let txt = try XCTUnwrap(bus.announced.first?.txt)
        XCTAssertEqual(Set(txt.keys), ["n", "t"])
        XCTAssertEqual(txt["t"], String(repeating: "00", count: WifiSyncProtocol.beaconTagBytes))
        XCTAssertEqual(txt["n"]?.count, WifiSyncProtocol.beaconNonceBytes * 2)
        XCTAssertNotEqual(WifiJoin.announcement()["n"], WifiJoin.announcement()["n"])
    }

    func testTheNewDeviceOnlyListens() throws {
        let bus = Bus()
        let waiting = try offer(bus, payload())
        _ = try join(bus, waiting.code)
        XCTAssertEqual(bus.ports, [waiting.offer.port, 0])
    }

    func testOffersOutsideTheLocalNetworkAreIgnored() throws {
        let bus = Bus(host: "8.8.8.8")
        _ = try offer(bus, payload())
        XCTAssertEqual(try WifiJoin.findDevices(discovery: bus.member(), seconds: 0.3, allowLoopback: true), [])
    }

    func testATypedAddressNeedsNoDiscovery() throws {
        let bus = Bus()
        let vault = payload()
        let waiting = try offer(bus, vault)
        var looked = false
        let blob = try WifiJoin.join(code: waiting.code, discovery: {
            looked = true
            return bus.member()
        }, address: "127.0.0.1:\(waiting.offer.port)")
        XCTAssertEqual(blob, vault)
        XCTAssertFalse(looked)
    }

    func testJoinUsesItsOwnServiceType() {
        XCTAssertEqual(WifiSyncProtocol.joinServiceType, "_lpjoin._tcp")
        XCTAssertNotEqual(WifiSyncProtocol.joinServiceType, WifiSyncProtocol.serviceType)
    }
}
