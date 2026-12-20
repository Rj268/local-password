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
