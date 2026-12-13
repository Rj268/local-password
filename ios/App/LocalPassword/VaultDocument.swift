import SwiftUI
import UniformTypeIdentifiers

/// The encrypted vault file as a document, so Export can save it to Files or send it by
/// AirDrop. It stays encrypted: opening it needs the passphrase or recovery key.
struct VaultDocument: FileDocument {
    static var readableContentTypes: [UTType] { [.data] }

    var bytes: [UInt8]

    init(bytes: [UInt8]) {
        self.bytes = bytes
    }

    init(configuration: ReadConfiguration) throws {
        bytes = Array(configuration.file.regularFileContents ?? Data())
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: Data(bytes))
    }
}
