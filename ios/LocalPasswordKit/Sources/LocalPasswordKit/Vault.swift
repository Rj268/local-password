import CryptoKit
import Foundation
import Security

/// An unlocked vault: its logins and what is needed to save it again with the same keys.
/// An LPV1 vault has no recovery wrap and opens read only.
public struct OpenVault {
    public var items: [SavedPassword]
    public let dataKey: [UInt8]
    public let n: Int
    public let r: Int
    public let p: Int
    public let passphraseSalt: [UInt8]
    public let recoverySalt: [UInt8]
    public let passphraseWrap: [UInt8]
    public let recoveryWrap: [UInt8]

    public var isReadOnly: Bool { recoveryWrap.isEmpty }
}

/// The vault file format in docs/VAULT_FORMAT.md: LPV2 (written) and LPV1 (read only).
/// The same rules as vault_store.py and Vault.kt, checked against format_vectors.json.
public enum Vault {
    public static let minPassphraseLength = 8
    public static let recoveryWordCount = 8
    /// scrypt cost for new keys (128 MiB), and the most a reader accepts (256 MiB).
    public static let scryptN = 1 << 17
    public static let minReadScryptN = 1 << 14
    public static let maxReadScryptN = 1 << 18
    public static let scryptR = 8
    public static let scryptP = 1
    static let wrapLength = 60
    static let magicV1: [UInt8] = Array("LPV1".utf8)
    static let magicV2: [UInt8] = Array("LPV2".utf8)

    // MARK: Secrets

    /// The forms of a passphrase to try: composed (NFC), decomposed (NFD), then as typed.
    public static func passphraseForms(_ secret: String) -> [String] {
        var forms: [String] = []
        for form in [secret.precomposedStringWithCanonicalMapping, secret.decomposedStringWithCanonicalMapping, secret]
        where !forms.contains(where: { $0.unicodeScalars.elementsEqual(form.unicodeScalars) }) {
            forms.append(form)
        }
        return forms
    }

    /// Lower-cased words joined by single spaces, so a key written in capitals still works.
    public static func normalizeRecoveryKey(_ key: String) -> String {
        Entries.words(key).map { $0.lowercased() }.joined(separator: " ")
    }

    // MARK: Creating and saving

    /// A new vault with new keys at scrypt cost n.
    public static func create(passphrase: String, recoveryKey: String, items: [SavedPassword],
                              n: Int = scryptN) throws -> (file: [UInt8], vault: OpenVault) {
        guard passphrase.unicodeScalars.count >= minPassphraseLength else { throw VaultError.passphraseTooShort }
        let recovery = normalizeRecoveryKey(recoveryKey)
        guard recovery.split(separator: " ").count == recoveryWordCount else { throw VaultError.recoveryKeyIncomplete }
        try validate(n: n, r: scryptR, p: scryptP)
        let passphraseSalt = randomBytes(16)
        let recoverySalt = randomBytes(16)
        let header = headerV2(n: n, passphraseSalt: passphraseSalt, recoverySalt: recoverySalt)
        let dataKey = randomBytes(32)
        let passphraseKey = derive(passphrase.precomposedStringWithCanonicalMapping, salt: passphraseSalt, n: n)
        let recoveryKeyBytes = derive(recovery, salt: recoverySalt, n: n)
        let opened = OpenVault(
            items: items, dataKey: dataKey, n: n, r: scryptR, p: scryptP,
            passphraseSalt: passphraseSalt, recoverySalt: recoverySalt,
            passphraseWrap: try seal(key: passphraseKey, plaintext: dataKey, aad: header),
            recoveryWrap: try seal(key: recoveryKeyBytes, plaintext: dataKey, aad: header)
        )
        return (try save(opened, items: items), opened)
    }

    /// The vault file for these items, with the same keys and scrypt cost as before.
    public static func save(_ opened: OpenVault, items: [SavedPassword]) throws -> [UInt8] {
        try sealBytes(opened, plaintext: Array(try Entries.encode(items)))
    }

    /// Plaintext sealed in the same LPV2 envelope, with the same key, as the vault.
    public static func sealBytes(_ opened: OpenVault, plaintext: [UInt8]) throws -> [UInt8] {
        guard !opened.isReadOnly else { throw VaultError.readOnly }
        let prefix = sealedPrefix(opened)
        return prefix + (try seal(key: opened.dataKey, plaintext: plaintext, aad: prefix))
    }

    /// Plaintext of an envelope sealed with this vault's key, such as a sync file; nil when
    /// another key sealed it. Throws when the envelope is this key's but does not verify, as
    /// with a file a sync app has not finished copying.
    public static func sameKeyBytes(_ blob: [UInt8], _ opened: OpenVault) throws -> [UInt8]? {
        guard !opened.isReadOnly, blob.starts(with: magicV2) else { return nil }
        let prefix = sealedPrefix(opened)
        guard blob.starts(with: prefix) else { return nil }
        guard blob.count >= prefix.count + 12 + 16 else { throw VaultError.damaged }
        guard let plaintext = try? open(key: opened.dataKey, sealed: Array(blob[prefix.count...]), aad: prefix) else {
            throw VaultError.damaged
        }
        return plaintext
    }

    /// Unlocks an LPV2 envelope; the vault comes back with no items, the plaintext second.
    public static func openSealed(secret: String, blob: [UInt8]) throws -> (vault: OpenVault, plaintext: [UInt8]) {
        guard secret.unicodeScalars.count >= minPassphraseLength, blob.starts(with: magicV2) else {
            throw VaultError.wrongSecret
        }
        return try openV2(secret: secret, file: blob)
    }

    // MARK: Opening

    /// Opens a vault with its passphrase or recovery key.
    public static func open(secret: String, file: [UInt8]) throws -> OpenVault {
        let (opened, plaintext) = try openRaw(secret: secret, file: file)
        var result = opened
        result.items = try Entries.parse(Data(plaintext))
        return result
    }

    /// Opens an LPV2 vault with its data key, which Face ID unlock keeps in the Keychain so
    /// unlocking needs no scrypt run. A key from before a passphrase change no longer fits.
    public static func open(dataKey: [UInt8], file: [UInt8]) throws -> OpenVault {
        guard file.starts(with: magicV2) else { throw VaultError.wrongSecret }
        let fixed = 48 + wrapLength * 2 + 12
        guard file.count >= fixed + 16, dataKey.count == 32 else { throw VaultError.damaged }
        let n = readInt(file, 4), r = readInt(file, 8), p = readInt(file, 12)
        try validate(n: n, r: r, p: p)
        let prefix = Array(file[0..<(48 + 2 * wrapLength)])
        guard let plaintext = try? open(key: dataKey, sealed: Array(file[(48 + 2 * wrapLength)...]), aad: prefix) else {
            throw VaultError.wrongSecret
        }
        var opened = OpenVault(items: [], dataKey: dataKey, n: n, r: r, p: p,
                               passphraseSalt: Array(file[16..<32]), recoverySalt: Array(file[32..<48]),
                               passphraseWrap: Array(file[48..<(48 + wrapLength)]),
                               recoveryWrap: Array(file[(48 + wrapLength)..<(48 + 2 * wrapLength)]))
        opened.items = try Entries.parse(Data(plaintext))
        return opened
    }

    /// The vault keys and the decrypted plaintext, before the entries are read.
    public static func openRaw(secret: String, file: [UInt8]) throws -> (vault: OpenVault, plaintext: [UInt8]) {
        guard secret.unicodeScalars.count >= minPassphraseLength else { throw VaultError.wrongSecret }
        if file.starts(with: magicV2) { return try openV2(secret: secret, file: file) }
        if file.starts(with: magicV1) { return try openV1(passphrase: secret, file: file) }
        throw VaultError.damaged
    }

    static func openV2(secret: String, file: [UInt8]) throws -> (vault: OpenVault, plaintext: [UInt8]) {
        let fixed = 48 + wrapLength * 2 + 12
        guard file.count >= fixed + 16 else { throw VaultError.damaged }
        let n = readInt(file, 4), r = readInt(file, 8), p = readInt(file, 12)
        try validate(n: n, r: r, p: p)
        let header = Array(file[0..<48])
        let passphraseSalt = Array(file[16..<32])
        let recoverySalt = Array(file[32..<48])
        let passphraseWrap = Array(file[48..<(48 + wrapLength)])
        let recoveryWrap = Array(file[(48 + wrapLength)..<(48 + 2 * wrapLength)])
        let prefix = Array(file[0..<(48 + 2 * wrapLength)])
        let body = Array(file[(48 + 2 * wrapLength)...])
        var dataKey: [UInt8]?
        for form in passphraseForms(secret) where dataKey == nil {
            dataKey = unwrap(derive(form, salt: passphraseSalt, n: n), wrapped: passphraseWrap, header: header)
        }
        if dataKey == nil {
            dataKey = unwrap(derive(normalizeRecoveryKey(secret), salt: recoverySalt, n: n),
                             wrapped: recoveryWrap, header: header)
        }
        guard let key = dataKey else { throw VaultError.wrongSecret }
        guard let plaintext = try? open(key: key, sealed: body, aad: prefix) else { throw VaultError.damaged }
        let opened = OpenVault(items: [], dataKey: key, n: n, r: r, p: p, passphraseSalt: passphraseSalt,
                               recoverySalt: recoverySalt, passphraseWrap: passphraseWrap, recoveryWrap: recoveryWrap)
        return (opened, plaintext)
    }

    /// LPV1 cannot tell a wrong passphrase from a damaged file, so both are a wrong passphrase.
    static func openV1(passphrase: String, file: [UInt8]) throws -> (vault: OpenVault, plaintext: [UInt8]) {
        guard file.count >= 44 + 16 else { throw VaultError.damaged }
        let n = readInt(file, 4), r = readInt(file, 8), p = readInt(file, 12)
        try validate(n: n, r: r, p: p)
        let header = Array(file[0..<32])
        let salt = Array(file[16..<32])
        let sealed = Array(file[32...])
        for form in passphraseForms(passphrase) {
            let key = derive(form, salt: salt, n: n)
            if let plaintext = try? open(key: key, sealed: sealed, aad: header) {
                let opened = OpenVault(items: [], dataKey: key, n: n, r: r, p: p, passphraseSalt: salt,
                                       recoverySalt: [], passphraseWrap: [], recoveryWrap: [])
                return (opened, plaintext)
            }
        }
        throw VaultError.wrongPassphrase
    }

    // MARK: Building blocks

    static func validate(n: Int, r: Int, p: Int) throws {
        if r != scryptR || p != scryptP || n < minReadScryptN || n > maxReadScryptN || n & (n - 1) != 0 {
            throw VaultError.damaged
        }
    }

    static func derive(_ secret: String, salt: [UInt8], n: Int) -> [UInt8] {
        Scrypt.derive(password: Array(secret.utf8), salt: salt, n: n, r: scryptR, p: scryptP, length: 32)
    }

    static func headerV2(n: Int, passphraseSalt: [UInt8], recoverySalt: [UInt8]) -> [UInt8] {
        magicV2 + intBytes(n) + intBytes(scryptR) + intBytes(scryptP) + passphraseSalt + recoverySalt
    }

    /// Whether `blob` starts as every file sealed with this vault's key does. Its contents are not checked.
    static func sealed(with opened: OpenVault, _ blob: [UInt8]) -> Bool {
        !opened.recoveryWrap.isEmpty && blob.starts(with: sealedPrefix(opened))
    }

    static func sealedPrefix(_ opened: OpenVault) -> [UInt8] {
        magicV2 + intBytes(opened.n) + intBytes(opened.r) + intBytes(opened.p) + opened.passphraseSalt
            + opened.recoverySalt + opened.passphraseWrap + opened.recoveryWrap
    }

    static func unwrap(_ key: [UInt8], wrapped: [UInt8], header: [UInt8]) -> [UInt8]? {
        guard wrapped.count == wrapLength else { return nil }
        return try? open(key: key, sealed: wrapped, aad: header)
    }

    /// AES-256-GCM: a fresh 12-byte nonce, then the ciphertext and 16-byte tag.
    static func seal(key: [UInt8], plaintext: [UInt8], aad: [UInt8]) throws -> [UInt8] {
        let nonce = randomBytes(12)
        let box = try AES.GCM.seal(plaintext, using: SymmetricKey(data: key), nonce: AES.GCM.Nonce(data: nonce),
                                   authenticating: aad)
        return nonce + Array(box.ciphertext) + Array(box.tag)
    }

    static func open(key: [UInt8], sealed: [UInt8], aad: [UInt8]) throws -> [UInt8] {
        guard sealed.count >= 12 + 16 else { throw VaultError.damaged }
        let box = try AES.GCM.SealedBox(
            nonce: AES.GCM.Nonce(data: sealed[0..<12]),
            ciphertext: sealed[12..<(sealed.count - 16)],
            tag: sealed[(sealed.count - 16)...]
        )
        return Array(try AES.GCM.open(box, using: SymmetricKey(data: key), authenticating: aad))
    }

    static func randomBytes(_ count: Int) -> [UInt8] {
        var bytes = [UInt8](repeating: 0, count: count)
        let status = SecRandomCopyBytes(kSecRandomDefault, count, &bytes)
        precondition(status == errSecSuccess, "the system random source failed")
        return bytes
    }

    static func readInt(_ bytes: [UInt8], _ offset: Int) -> Int {
        Int(bytes[offset]) << 24 | Int(bytes[offset + 1]) << 16 | Int(bytes[offset + 2]) << 8 | Int(bytes[offset + 3])
    }

    static func intBytes(_ value: Int) -> [UInt8] {
        [UInt8(truncatingIfNeeded: value >> 24), UInt8(truncatingIfNeeded: value >> 16),
         UInt8(truncatingIfNeeded: value >> 8), UInt8(truncatingIfNeeded: value)]
    }
}
