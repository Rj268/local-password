#if canImport(AuthenticationServices)
import AuthenticationServices
import Foundation

/// Bridges Apple's credential exchange types (iOS 26, macOS 26) and the CXF JSON that
/// `CredentialExchange` reads and writes, so every platform keeps one set of import and export rules.
/// Nothing here touches the network: Apple's system sheet hands the data from one app to the other.
@available(iOS 26.0, macOS 26.0, *)
public enum AppleCredentialExchange {
    static func b64(_ data: Data) -> JSONValue { .string(PasskeySigning.b64url(Array(data))) }

    static func fieldType(_ type: ASImportableEditableField.FieldType) -> String {
        switch type {
        case .string: return "string"
        case .concealedString: return "concealed-string"
        case .email: return "email"
        case .number: return "number"
        case .boolean: return "boolean"
        case .date: return "date"
        case .yearMonth: return "year-month"
        case .wifiNetworkSecurityType: return "wifi-network-security-type"
        case .countryCode: return "country-code"
        case .subdivisionCode: return "subdivision-code"
        @unknown default: return "string"
        }
    }

    static func field(_ value: ASImportableEditableField?) -> JSONValue? {
        guard let value else { return nil }
        return .object(["fieldType": .string(fieldType(value.fieldType)), "value": .string(value.value)])
    }

    /// The CXF type name of a credential Local Password does not keep, so the import report can count it.
    static func otherType(_ credential: ASImportableCredential) -> String {
        switch credential {
        case .address: return "address"
        case .apiKey: return "api-key"
        case .creditCard: return "credit-card"
        case .customFields: return "custom-fields"
        case .driversLicense: return "drivers-license"
        case .generatedPassword: return "generated-password"
        case .identityDocument: return "identity-document"
        case .itemReference: return "item-reference"
        case .passport: return "passport"
        case .personName: return "person-name"
        case .sshKey: return "ssh-key"
        case .wifi: return "wifi"
        default: return "unknown"
        }
    }

    static func credential(_ credential: ASImportableCredential) -> JSONValue {
        switch credential {
        case .basicAuthentication(let basic):
            var out: [String: JSONValue] = ["type": .string("basic-auth")]
            out["username"] = field(basic.userName)
            out["password"] = field(basic.password)
            return .object(out)
        case .totp(let code):
            return .object([
                "type": .string("totp"),
                "secret": .string(CredentialExchange.base32(Array(code.secret))),
                "period": .int(Int64(code.period)),
                "digits": .int(Int64(code.digits)),
                "algorithm": .string(code.algorithm.rawValue),
            ])
        case .note(let note):
            return .object(["type": .string("note"), "content": field(note.content) ?? .null])
        case .passkey(let key):
            return .object([
                "type": .string("passkey"),
                "credentialId": b64(key.credentialID),
                "rpId": .string(key.relyingPartyIdentifier),
                "username": .string(key.userName),
                "userDisplayName": .string(key.userDisplayName),
                "userHandle": b64(key.userHandle),
                "key": b64(key.key),
            ])
        default:
            return .object(["type": .string(otherType(credential))])
        }
    }

    static func item(_ item: ASImportableItem) -> JSONValue {
        var out: [String: JSONValue] = [
            "id": b64(item.id),
            "title": .string(item.title),
            "favorite": .bool(item.favorite),
            "tags": .array(item.tags.map { .string($0) }),
            "credentials": .array(item.credentials.map(credential)),
        ]
        if let created = item.created { out["creationAt"] = .int(Int64(created.timeIntervalSince1970)) }
        if let modified = item.lastModified { out["modifiedAt"] = .int(Int64(modified.timeIntervalSince1970)) }
        if let scope = item.scope {
            out["scope"] = .object(["urls": .array(scope.urls.map { .string($0.absoluteString) })])
        }
        return .object(out)
    }

    /// Apple's transfer as the CXF JSON text `CredentialExchange.read` takes.
    public static func json(from data: ASExportedCredentialData) throws -> String {
        let accounts: [JSONValue] = data.accounts.map { account in
            .object([
                "id": b64(account.id),
                "username": .string(account.userName),
                "email": .string(account.email),
                "items": .array(account.items.map(item)),
            ])
        }
        let header: JSONValue = .object([
            "version": .object(["major": .int(CredentialExchange.formatMajor), "minor": .int(CredentialExchange.formatMinor)]),
            "exporterRpId": .string(data.exporterRelyingPartyIdentifier),
            "exporterDisplayName": .string(data.exporterDisplayName),
            "timestamp": .int(Int64(data.timestamp.timeIntervalSince1970)),
            "accounts": .array(accounts),
        ])
        guard let text = String(data: try header.encoded(), encoding: .utf8) else { throw CredentialExchange.unreadable() }
        return text
    }

    // MARK: Export

    static func data(_ value: JSONValue?) throws -> Data {
        Data(try CredentialExchange.fromB64url(value?.stringValue ?? ""))
    }

    static func editable(_ value: JSONValue?, _ type: ASImportableEditableField.FieldType) -> ASImportableEditableField? {
        guard let text = value?.objectValue?["value"]?.stringValue else { return nil }
        return ASImportableEditableField(id: nil, fieldType: type, value: text)
    }

    static func exportCredential(_ raw: [String: JSONValue]) throws -> ASImportableCredential? {
        switch raw["type"]?.stringValue {
        case "basic-auth":
            return .basicAuthentication(.init(
                userName: editable(raw["username"], .string), password: editable(raw["password"], .concealedString)))
        case "totp":
            let secret = try Totp.parse(raw["secret"]?.stringValue ?? "").secret
            let algorithm = ASImportableCredential.TOTP.Algorithm(rawValue: raw["algorithm"]?.stringValue ?? "sha1") ?? .sha1
            return .totp(.init(
                secret: Data(secret),
                period: UInt16(clamping: raw["period"]?.intValue ?? 30),
                digits: UInt16(clamping: raw["digits"]?.intValue ?? 6),
                userName: nil,
                algorithm: algorithm))
        case "note":
            guard let content = editable(raw["content"], .string) else { return nil }
            return .note(.init(content: content))
        case "passkey":
            return .passkey(.init(
                credentialID: try data(raw["credentialId"]),
                relyingPartyIdentifier: raw["rpId"]?.stringValue ?? "",
                userName: raw["username"]?.stringValue ?? "",
                userDisplayName: raw["userDisplayName"]?.stringValue ?? "",
                // Empty for a passkey saved without one, as in the JSON.
                userHandle: raw["userHandle"]?.stringValue == "" ? Data() : try data(raw["userHandle"]),
                key: try data(raw["key"])))
        default:
            return nil
        }
    }

    static func exportItem(_ raw: [String: JSONValue], now: Date) throws -> ASImportableItem {
        let credentials = try (raw["credentials"]?.arrayValue ?? []).compactMap { value -> ASImportableCredential? in
            guard let object = value.objectValue else { return nil }
            return try exportCredential(object)
        }
        let urls = (raw["scope"]?.objectValue?["urls"]?.arrayValue ?? []).compactMap { $0.stringValue.flatMap(URL.init(string:)) }
        let created = raw["creationAt"]?.intValue.map { Date(timeIntervalSince1970: TimeInterval($0)) } ?? now
        let modified = raw["modifiedAt"]?.intValue.map { Date(timeIntervalSince1970: TimeInterval($0)) } ?? created
        return ASImportableItem(
            id: try data(raw["id"]),
            created: created,
            lastModified: modified,
            title: raw["title"]?.stringValue ?? "",
            favorite: raw["favorite"] == .bool(true),
            scope: urls.isEmpty ? nil : ASImportableCredentialScope(urls: urls),
            credentials: credentials,
            tags: (raw["tags"]?.arrayValue ?? []).compactMap { $0.stringValue })
    }

    /// The vault as Apple's transfer type, built from the same CXF header every platform exports.
    public static func exported(_ items: [SavedPassword], accountId: [UInt8], now: Date = Date()) throws -> ASExportedCredentialData {
        try exported(header: CredentialExchange.exportHeader(items, accountId: accountId, now: Edits.utcNow(now)), now: now)
    }

    /// A CXF header as Apple's transfer type. The Mac app writes its header in Python
    /// (credential_exchange.py, export_header) and hands it over here.
    public static func exported(header: JSONValue, now: Date = Date()) throws -> ASExportedCredentialData {
        guard let account = header.objectValue?["accounts"]?.arrayValue?.first?.objectValue else {
            throw CredentialExchange.unreadable()
        }
        let items = try (account["items"]?.arrayValue ?? []).compactMap { $0.objectValue }.map { try exportItem($0, now: now) }
        return ASExportedCredentialData(
            accounts: [ASImportableAccount(
                id: try data(account["id"]), userName: "", email: "", collections: [], items: items)],
            formatVersion: .v1,
            exporterRelyingPartyIdentifier: CredentialExchange.exporterRpId,
            exporterDisplayName: CredentialExchange.exporterName,
            timestamp: now)
    }
}
#endif
