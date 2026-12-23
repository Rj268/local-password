import SwiftUI
import UniformTypeIdentifiers

extension UTType {
    /// A .vault file, declared in Info.plist so Files and AirDrop open it in this app.
    static let localPasswordVault = UTType(exportedAs: "app.localpassword.vault", conformingTo: .data)
}

/// The encrypted vault file as a document, so Export can save it to Files or send it by
/// AirDrop. It stays encrypted: opening it needs the passphrase or recovery key.
struct VaultDocument: FileDocument {
    static var readableContentTypes: [UTType] { [.localPasswordVault, .data] }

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

/// Logins as plaintext CSV, for Export CSV. Written private to this app until saved.
struct CsvDocument: FileDocument {
    static var readableContentTypes: [UTType] { [.commaSeparatedText] }

    var text: String

    init(text: String) {
        self.text = text
    }

    init(configuration: ReadConfiguration) throws {
        text = String(decoding: configuration.file.regularFileContents ?? Data(), as: UTF8.self)
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: Data(text.utf8))
    }
}

/// The recorded diagnostics as readable JSON, for Export diagnostics.
struct DiagnosticsDocument: FileDocument {
    static var readableContentTypes: [UTType] { [.json] }

    var text: String

    init(text: String) {
        self.text = text
    }

    init(configuration: ReadConfiguration) throws {
        text = String(decoding: configuration.file.regularFileContents ?? Data(), as: UTF8.self)
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: Data(text.utf8))
    }
}
