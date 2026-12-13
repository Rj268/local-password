import CryptoKit
import Foundation

/// A login's one-time code settings.
public struct TotpConfig: Equatable {
    public var secret: [UInt8]
    public var algorithm: String
    public var digits: Int
    public var period: Int

    public init(secret: [UInt8], algorithm: String = "SHA1", digits: Int = 6, period: Int = 30) {
        self.secret = secret
        self.algorithm = algorithm
        self.digits = digits
        self.period = period
    }
}

/// Time-based one-time codes (RFC 6238). The setup key lives in the entry's "totp" extra as a
/// base32 key or an otpauth:// link. A port of Totp.kt, checked against totp_vectors.json.
public enum Totp {
    public static let key = "totp"
    public static let maxLength = 500

    /// 80 bits, the shortest key in common use.
    private static let minSecretBytes = 10
    private static let algorithms: Set<String> = ["SHA1", "SHA256", "SHA512"]
    private static let base32 = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")

    private static func invalid() -> VaultError {
        .invalid("That two-factor key was not recognized. Paste the setup key or the otpauth:// link the site shows.")
    }

    private static func compact(_ text: String) -> String {
        var value = String(text.filter { !$0.isWhitespace && $0 != "-" }).uppercased()
        while value.hasSuffix("=") { value.removeLast() }
        return value
    }

    private static func decodeSecret(_ text: String) throws -> [UInt8] {
        let cleaned = compact(text)
        if cleaned.isEmpty || [1, 3, 6].contains(cleaned.count % 8) { throw invalid() }
        var out: [UInt8] = []
        var buffer = 0
        var bits = 0
        for character in cleaned {
            guard let value = base32.firstIndex(of: character) else { throw invalid() }
            buffer = (buffer << 5) | value
            bits += 5
            if bits >= 8 {
                bits -= 8
                out.append(UInt8((buffer >> bits) & 0xff))
                buffer &= (1 << bits) - 1
            }
        }
        if out.count < minSecretBytes { throw invalid() }
        return out
    }

    /// Decodes a query value as Java's URLDecoder does: "+" is a space, then %XX escapes.
    private static func formDecoded(_ raw: String) throws -> String {
        guard let decoded = raw.replacingOccurrences(of: "+", with: " ").removingPercentEncoding else { throw invalid() }
        return decoded
    }

    public static func parse(_ text: String) throws -> TotpConfig {
        let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if value.isEmpty || value.count > maxLength { throw invalid() }
        let lower = value.lowercased()
        if !lower.hasPrefix("otpauth:") { return TotpConfig(secret: try decodeSecret(value)) }
        if !lower.hasPrefix("otpauth://") { throw invalid() }
        var rest = String(value.dropFirst("otpauth://".count))
        if let hash = rest.firstIndex(of: "#") { rest = String(rest[..<hash]) }
        let kind = rest.prefix { $0 != "/" && $0 != "?" }
        if kind.lowercased() != "totp" { throw invalid() }
        var query: [String: String] = [:]
        if let mark = rest.firstIndex(of: "?") {
            for pair in rest[rest.index(after: mark)...].split(separator: "&", omittingEmptySubsequences: false) {
                let name: String
                let raw: String
                if let equals = pair.firstIndex(of: "=") {
                    name = String(pair[..<equals]).lowercased()
                    raw = String(pair[pair.index(after: equals)...])
                } else {
                    name = String(pair).lowercased()
                    raw = ""
                }
                if raw.isEmpty { continue }
                query[name] = try formDecoded(raw)
            }
        }
        let algorithm = (query["algorithm"] ?? "SHA1").uppercased()
        guard algorithms.contains(algorithm) else { throw invalid() }
        guard let digits = Int(query["digits"] ?? "6"), let period = Int(query["period"] ?? "30") else { throw invalid() }
        if !(6...8).contains(digits) || !(1...300).contains(period) { throw invalid() }
        return TotpConfig(secret: try decodeSecret(query["secret"] ?? ""), algorithm: algorithm, digits: digits, period: period)
    }

    /// The stored form: empty, a validated otpauth link, or the key in uppercase base32.
    public static func clean(_ text: String) throws -> String {
        let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if value.isEmpty { return "" }
        _ = try parse(value)
        return value.lowercased().hasPrefix("otpauth:") ? value : compact(value)
    }

    /// The code for this moment and the whole seconds until it changes.
    public static func code(_ config: TotpConfig, at epochSeconds: Int64 = Int64(Date().timeIntervalSince1970))
        -> (code: String, secondsLeft: Int) {
        let period = Int64(config.period)
        let counter = epochSeconds / period
        let elapsed = Int(epochSeconds % period)
        let message = Data((0..<8).reversed().map { UInt8(truncatingIfNeeded: counter >> (8 * $0)) })
        let key = SymmetricKey(data: config.secret)
        let digest: [UInt8]
        switch config.algorithm {
        case "SHA256": digest = Array(HMAC<SHA256>.authenticationCode(for: message, using: key))
        case "SHA512": digest = Array(HMAC<SHA512>.authenticationCode(for: message, using: key))
        default: digest = Array(HMAC<Insecure.SHA1>.authenticationCode(for: message, using: key))
        }
        let offset = Int(digest[digest.count - 1] & 0x0f)
        let number = (UInt32(digest[offset]) << 24 | UInt32(digest[offset + 1]) << 16
            | UInt32(digest[offset + 2]) << 8 | UInt32(digest[offset + 3])) & 0x7fff_ffff
        var modulus: UInt32 = 1
        for _ in 0..<config.digits { modulus *= 10 }
        var text = String(number % modulus)
        while text.count < config.digits { text = "0" + text }
        return (text, config.period - elapsed)
    }

    public static func text(_ item: SavedPassword) -> String {
        item.extras[key]?.stringValue ?? ""
    }

    /// The entry's one-time code settings, or nil when it has none or the stored value is unusable.
    public static func of(_ item: SavedPassword) -> TotpConfig? {
        let value = text(item)
        if value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return nil }
        return try? parse(value)
    }

    /// "123 456", easier to read across.
    public static func grouped(_ code: String) -> String {
        let half = code.count / 2
        return String(code.prefix(half)) + " " + String(code.dropFirst(half))
    }

    public static func withKey(_ item: SavedPassword, setupKey: String) throws -> SavedPassword {
        let stored = try clean(setupKey)
        var copy = item
        if stored.isEmpty { copy.extras.removeValue(forKey: key) } else { copy.extras[key] = .string(stored) }
        return copy
    }
}
