import Foundation

// Build check for BridgeClient.swift, run by tools/check_safari_bridge.py against the real
// Python bridge. Usage: check FOLDER ORIGIN [message]
// Prints the reply as JSON: what the extension would get for a fill of ORIGIN, or, with
// "message", what SafariWebExtensionHandler would answer for that raw message (JSON on stdin).
let arguments = CommandLine.arguments
guard arguments.count >= 3 else {
    FileHandle.standardError.write(Data("usage: check FOLDER ORIGIN [message]\n".utf8))
    exit(2)
}
let reply: [String: Any]
if arguments.count == 4 && arguments[3] == "message" {
    let input = FileHandle.standardInput.readDataToEndOfFile()
    reply = SafariWebExtensionHandler.answer(try? JSONSerialization.jsonObject(with: input))
} else {
    reply = BridgeClient(folder: URL(fileURLWithPath: arguments[1])).fill(origin: arguments[2])
}
let output = try JSONSerialization.data(withJSONObject: reply, options: [.sortedKeys])
FileHandle.standardOutput.write(output)
FileHandle.standardOutput.write(Data("\n".utf8))
