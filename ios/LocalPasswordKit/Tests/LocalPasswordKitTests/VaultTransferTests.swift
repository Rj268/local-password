import LocalPasswordKit
import XCTest

/// Wi-Fi transfer between two copies of the Swift code over this machine's loopback address.
/// The exchange itself is checked against the other apps in TransferPakeTests.
final class VaultTransferTests: XCTestCase {
    private let payload = Array("LPV2".utf8) + (0..<200).map { UInt8(truncatingIfNeeded: $0) }

    private func offer(code: String = "123456") throws -> VaultTransfer.Offer {
        let offer = try VaultTransfer.Offer(payload: payload, code: code, host: "127.0.0.1")
        try offer.start()
        XCTAssertGreaterThan(offer.port, 0)
        return offer
    }

    private func message(_ error: Error) -> String {
        if case VaultError.invalid(let text) = error { return text }
        return "\(error)"
    }

    func testTheRightCodeReceivesTheVault() throws {
        let offer = try offer()
        defer { offer.stop() }
        let received = try VaultTransfer.receive(code: "123 456", address: "127.0.0.1:\(offer.port)", timeout: 10)
        XCTAssertEqual(received, payload)
        XCTAssertTrue(offer.sent)
        XCTAssertEqual(offer.wrongCodes, 0)
    }

    func testThreeWrongCodesStopTheOffer() throws {
        let offer = try offer()
        defer { offer.stop() }
        for attempt in 1...VaultTransfer.maxWrongCodes {
            XCTAssertThrowsError(try VaultTransfer.receive(code: "000000", address: "127.0.0.1:\(offer.port)",
                                                           timeout: 10)) { error in
                XCTAssertEqual(self.message(error), "That pairing code was refused.")
            }
            XCTAssertEqual(offer.wrongCodes, attempt)
        }
        XCTAssertNotNil(offer.failure)
        XCTAssertFalse(offer.isOpen)
        XCTAssertFalse(offer.sent)
        XCTAssertThrowsError(try VaultTransfer.receive(code: "123456", address: "127.0.0.1:\(offer.port)", timeout: 3))
    }

    /// A device that leaves the Wi-Fi in the middle of an exchange, as in VaultSyncTest.kt.
    func testADroppedConnectionDoesNotEndTheOffer() throws {
        let offer = try offer()
        defer { offer.stop() }
        let sid = [UInt8](repeating: 1, count: TransferPake.sidBytes)
        let point = TransferPake.x25519([UInt8](repeating: 2, count: 32), TransferPake.generator(code: "000000", sid: sid))
        let hello = TransferPake.magicV2 + sid + point
        for count in [0, 1, 30, hello.count] {
            let fd = socket(AF_INET, SOCK_STREAM, 0)
            var address = sockaddr_in()
            address.sin_family = sa_family_t(AF_INET)
            address.sin_port = offer.port.bigEndian
            address.sin_addr.s_addr = inet_addr("127.0.0.1")
            let connected = withUnsafePointer(to: &address) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
            }
            XCTAssertEqual(connected, 0)
            XCTAssertEqual(send(fd, Array(hello.prefix(count)), count, 0), count)
            if count == hello.count {
                // The sender's proof tells whether the guess was right, so dropping it now counts as one.
                var proof = [UInt8](repeating: 0, count: 2 + TransferPake.pointBytes + TransferPake.tagBytes)
                XCTAssertEqual(recv(fd, &proof, proof.count, MSG_WAITALL), proof.count)
            }
            // Close without the normal end.
            var abrupt = linger(l_onoff: 1, l_linger: 0)
            setsockopt(fd, SOL_SOCKET, SO_LINGER, &abrupt, socklen_t(MemoryLayout<linger>.size))
            close(fd)
        }
        let received = try VaultTransfer.receive(code: "123456", address: "127.0.0.1:\(offer.port)", timeout: 10)
        XCTAssertEqual(received, payload)
        XCTAssertEqual(offer.wrongCodes, 1)
        XCTAssertNil(offer.failure)
    }

    func testAnOfferTimesOutClosesItsPortAndItsCodeStopsWorking() throws {
        let offer = try VaultTransfer.Offer(payload: payload, code: "123456", host: "127.0.0.1")
        offer.seconds = 0.6
        try offer.start()
        defer { offer.stop() }
        let port = offer.port
        let deadline = Date().addingTimeInterval(5)
        while !offer.expired, Date() < deadline { Thread.sleep(forTimeInterval: 0.01) }
        XCTAssertTrue(offer.expired)
        XCTAssertFalse(offer.sent)
        XCTAssertFalse(offer.isOpen)
        XCTAssertEqual(offer.failure.map(message),
                       "The offer timed out after two minutes, so its code no longer works and nothing was sent. "
                           + "Start a new one to get a new code.")
        XCTAssertThrowsError(try VaultTransfer.receive(code: "123456", address: "127.0.0.1:\(port)", timeout: 3))
    }

    func testACancelledOfferIsNotReportedAsTimedOut() throws {
        let offer = try VaultTransfer.Offer(payload: payload, code: "123456", host: "127.0.0.1")
        offer.seconds = 0.6
        try offer.start()
        offer.stop()
        Thread.sleep(forTimeInterval: 0.9)
        XCTAssertFalse(offer.expired)
        XCTAssertNil(offer.failure)
    }

    func testCodesAndAddressesAreChecked() throws {
        XCTAssertEqual(try VaultTransfer.normalizeCode(" 12-34 56 "), "123456")
        XCTAssertThrowsError(try VaultTransfer.normalizeCode("12345"))
        XCTAssertEqual(VaultTransfer.newPairingCode().count, 6)
        for address in ["192.168.1.20", ":123", "host:", "host:0", "host:70000"] {
            XCTAssertThrowsError(try VaultTransfer.receive(code: "123456", address: address, timeout: 1), address)
        }
        XCTAssertThrowsError(try VaultTransfer.Offer(payload: Array("not a vault".utf8)))
    }

    func testNothingListeningIsNamed() throws {
        let offer = try offer()
        let port = offer.port
        offer.stop()
        Thread.sleep(forTimeInterval: 0.6)
        XCTAssertThrowsError(try VaultTransfer.receive(code: "123456", address: "127.0.0.1:\(port)", timeout: 2)) { error in
            XCTAssertEqual(self.message(error), "Could not reach the other device.")
        }
    }
}
