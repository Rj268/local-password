import XCTest
@testable import LocalPasswordKit

final class DiagnosticsTests: XCTestCase {
    private var folder: URL!

    override func setUp() {
        folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: folder)
    }

    func testAnActivityLineHoldsOnlyTheTimeTheEventAndCounts() {
        let line = ActivityLog.entry(.importCsv, [.skipped: 2, .added: 3, .renamed: 0], time: "2026-12-23T09:30:00Z")
        XCTAssertEqual(line, "{\"time\":\"2026-12-23T09:30:00Z\",\"event\":\"import_csv\",\"added\":3,\"skipped\":2}")
        XCTAssertEqual(ActivityLog.entry(.sendVault, time: "t"), "{\"time\":\"t\",\"event\":\"send_vault\"}")
    }

    func testTheFileKeepsTheNewestLinesAndCanBeCleared() {
        let file = RecordFile(url: folder.appendingPathComponent(ActivityLog.fileName), limit: 3)
        XCTAssertEqual(file.read(), [])
        for number in 1...5 { file.append("{\"added\":\(number)}") }
        XCTAssertEqual(file.read(), ["{\"added\":3}", "{\"added\":4}", "{\"added\":5}"])
        file.clear()
        XCTAssertEqual(file.read(), [])
    }

    func testACrashRecordKeepsPositionsInTheCodeOnly() throws {
        let tree = """
        {"callStackPerThread":true,"callStacks":[
          {"threadAttributed":false,"callStackRootFrames":[{"binaryName":"other","offsetIntoBinaryTextSegment":1}]},
          {"threadAttributed":true,"callStackRootFrames":[
            {"binaryName":"LocalPassword","binaryUUID":"ABC","offsetIntoBinaryTextSegment":4096,"address":99,
             "subFrames":[{"binaryName":"SwiftUI","binaryUUID":"DEF","offsetIntoBinaryTextSegment":7}]}]}]}
        """
        let line = CrashRecord.line(callStacks: Data(tree.utf8), signal: 5, exception: 6, version: "1.39.0",
                                    system: "iPhone OS 26.1", time: "2026-12-23T09:30:00Z")
        XCTAssertFalse(line.contains("\n"))
        XCTAssertFalse(line.contains("99"), "a memory address was kept")
        let record = try JSONValue(any: JSONSerialization.jsonObject(with: Data(line.utf8)))
        XCTAssertEqual(record, .object([
            "time": .string("2026-12-23T09:30:00Z"), "version": .string("1.39.0"), "platform": .string("ios"),
            "os": .string("iPhone OS 26.1"), "signal": .int(5), "exception": .int(6),
            "frames": .array([.array([.string("LocalPassword"), .string("ABC"), .int(4096)]),
                              .array([.string("SwiftUI"), .string("DEF"), .int(7)])]),
        ]))
        XCTAssertTrue(CrashRecord.line(callStacks: Data("x".utf8), signal: nil, exception: nil, version: "", system: "",
                                       time: "").contains("\"frames\":[]"))
    }

    func testTheExportIsOneReadableJsonFile() throws {
        for activity: [String]? in [nil, ["{\"event\":\"sync\"}"]] {
            let text = CrashRecord.exportText(["{\"signal\":5}", "{\"signal\":6}"], activity: activity)
            let json = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any])
            XCTAssertEqual((json["local_password_diagnostics"] as? [Any])?.count, 2)
            XCTAssertEqual((json["local_password_activity"] as? [Any])?.count, activity?.count)
        }
    }

    func testTheWordListCreditsNameTheirSourcesAndLicences() {
        XCTAssertTrue(Generator.wordlistNotice.contains("https://www.eff.org/dice"))
        XCTAssertTrue(Generator.wordlistNotice.contains("https://creativecommons.org/licenses/by/3.0/us/"))
        XCTAssertTrue(PassphrasePolicy.commonWordsNotice.contains("Dan Wheeler and Dropbox, Inc."))
        XCTAssertTrue(PassphrasePolicy.commonWordsNotice.contains("https://opendatacommons.org/licenses/by/1-0/"))
    }
}
