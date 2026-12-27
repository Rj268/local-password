import Foundation

// Build check for the AutoFill extension's bridge code, run by tools/check_autofill_bridge.py
// against the real Python bridge. Usage:
//   check FOLDER get|create      (the request's fields as JSON on stdin)
//   check FOLDER leave           (like create, but the connection ends after a second)
//   check - origin url|domain IDENTIFIER
//   check - texts
// Prints the reply, or the origin, as JSON. "texts" exits non-zero if a text lacks Spanish.
let arguments = CommandLine.arguments
func output(_ value: Any) {
    let data = try! JSONSerialization.data(withJSONObject: value, options: [.sortedKeys, .fragmentsAllowed])
    FileHandle.standardOutput.write(data + Data("\n".utf8))
}
guard arguments.count >= 3 else {
    FileHandle.standardError.write(Data("usage: check FOLDER get|create|leave | check - origin url|domain ID | check - texts\n".utf8))
    exit(2)
}
switch arguments[2] {
case "texts":
    output(["missing": Texts.missing, "es": Texts.text("waiting", languages: ["es-MX"]),
            "en": Texts.text("waiting", languages: ["en-US"])])
    exit(Texts.missing.isEmpty ? 0 : 1)
case "origin":
    output(SystemRequests.origin(forServiceIdentifier: arguments[4], isURL: arguments[3] == "url") ?? NSNull())
case "get", "create", "leave":
    let input = FileHandle.standardInput.readDataToEndOfFile()
    let fields = (try? JSONSerialization.jsonObject(with: input)) as? [String: Any] ?? [:]
    func bytes(_ key: String) -> Data { Data(base64Encoded: fields[key] as? String ?? "") ?? Data() }
    func list(_ key: String) -> [Data] { (fields[key] as? [String] ?? []).compactMap { Data(base64Encoded: $0) } }
    let rpId = fields["rp_id"] as? String ?? ""
    let client = BridgeClient(folder: URL(fileURLWithPath: arguments[1]), opened: { connection in
        guard arguments[2] == "leave" else { return }
        DispatchQueue.global().asyncAfter(deadline: .now() + 1) { connection.stop() }
    })
    if arguments[2] == "get" {
        let message = SystemRequests.signIn(rpId: rpId, clientDataHash: bytes("client_data_hash"), allowed: list("allow"),
                                            userVerification: fields["user_verification"] as? String ?? "")
        output(client.ask(message) { SystemRequests.checkSignIn($0, rpId: rpId) })
    } else {
        let message = SystemRequests.create(
            rpId: rpId, clientDataHash: bytes("client_data_hash"), userName: fields["user_name"] as? String ?? "",
            userHandle: bytes("user_handle"), excluded: list("exclude"),
            userVerification: fields["user_verification"] as? String ?? "")
        output(client.ask(message) { SystemRequests.checkCreate($0, rpId: rpId) })
    }
default:
    exit(2)
}
