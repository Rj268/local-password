import CryptoKit
import Foundation

/// Wi-Fi transfer version 2: CPace on X25519 with SHA-512 (draft-irtf-cfrg-cpace, the
/// CPACE-X25519-SHA512 suite). Both devices turn the pairing code into a shared key without
/// sending it, and the vault travels encrypted with that key. Matches vault_sync.py and
/// TransferPake.kt; transfer_vectors.json holds the shared test cases.
public enum TransferPake {
    public static let sidBytes = 16
    public static let pointBytes = 32
    public static let tagBytes = 32
    public static let nonceBytes = 12
    public static let sealOverhead = nonceBytes + 16
    public static let magicV2 = Array("LPS2".utf8)
    public static let transferCI = Array("LocalPassword vault transfer".utf8)
    private static let dsi = Array("CPace255".utf8)
    private static let senderConfirms = Array("LPS2 sender confirms".utf8)
    private static let receiverConfirms = Array("LPS2 receiver confirms".utf8)
    private static let vaultKey = Array("LPS2 vault key".utf8)

    private static func leb128(_ value: Int) -> [UInt8] {
        var out: [UInt8] = []
        var rest = value
        repeat {
            let byte = UInt8(rest & 0x7f)
            rest >>= 7
            out.append(rest != 0 ? byte | 0x80 : byte)
        } while rest != 0
        return out
    }

    private static func prependLength(_ data: [UInt8]) -> [UInt8] { leb128(data.count) + data }

    private static func lvCat(_ parts: [UInt8]...) -> [UInt8] { parts.flatMap(prependLength) }

    public static func generatorString(prs: [UInt8], ci: [UInt8], sid: [UInt8], sInBytes: Int = 128) -> [UInt8] {
        let padding = max(0, sInBytes - 1 - prependLength(prs).count - prependLength(dsi).count)
        return lvCat(dsi, prs, [UInt8](repeating: 0, count: padding), ci, sid)
    }

    /// RFC 9380 map_to_curve_elligator2 for curve25519 (Z = 2): 32 little-endian bytes,
    /// read modulo p, to the point's u-coordinate as 32 little-endian bytes.
    public static func elligator2(_ fieldElement: [UInt8]) -> [UInt8] {
        let u = Field25519(littleEndian: fieldElement)
        let a = Field25519(small: 486_662)
        var tv1 = Field25519(small: 2) * u * u
        if tv1 == -Field25519.one { tv1 = .zero }
        let x1 = -a * (Field25519.one + tv1).inverse
        let gx1 = x1 * x1 * x1 + a * x1 * x1 + x1
        return (gx1.isSquare ? x1 : -x1 - a).littleEndian
    }

    public static func generator(prs: [UInt8], sid: [UInt8], ci: [UInt8] = transferCI) -> [UInt8] {
        var digest = Array(SHA512.hash(data: generatorString(prs: prs, ci: ci, sid: sid)).prefix(32))
        digest[31] &= 0x7f
        return elligator2(digest)
    }

    public static func generator(code: String, sid: [UInt8], ci: [UInt8] = transferCI) -> [UInt8] {
        generator(prs: Array(code.utf8), sid: sid, ci: ci)
    }

    /// scalar_mult_vfy: the shared u-coordinate, or all zeros for a low-order point.
    public static func x25519(_ scalar: [UInt8], _ point: [UInt8]) -> [UInt8] {
        let zeros = [UInt8](repeating: 0, count: pointBytes)
        guard scalar.count == 32, point.count == pointBytes else { return zeros }
        var masked = point
        masked[31] &= 0x7f
        guard let key = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: scalar),
              let other = try? Curve25519.KeyAgreement.PublicKey(rawRepresentation: masked),
              let secret = try? key.sharedSecretFromKeyAgreement(with: other) else { return zeros }
        return secret.withUnsafeBytes { Array($0) }
    }

    /// CPace ISK, initiator-responder transcript; the receiver starts. The transfer sends no associated data.
    public static func sessionKey(sid: [UInt8], shared: [UInt8], receiverPoint: [UInt8], senderPoint: [UInt8],
                                  receiverData: [UInt8] = [], senderData: [UInt8] = []) -> [UInt8] {
        let transcript = lvCat(receiverPoint, receiverData) + lvCat(senderPoint, senderData)
        return Array(SHA512.hash(data: lvCat(dsi + Array("_ISK".utf8), sid, shared) + transcript))
    }

    private static func tag(_ key: [UInt8], _ label: [UInt8]) -> [UInt8] {
        Array(HMAC<SHA256>.authenticationCode(for: label, using: SymmetricKey(data: key)))
    }

    public static func senderTag(_ key: [UInt8]) -> [UInt8] { tag(key, senderConfirms) }

    public static func receiverTag(_ key: [UInt8]) -> [UInt8] { tag(key, receiverConfirms) }

    /// Encrypts the vault for the transfer. `nonce` is for the shared test vectors; leave it out.
    public static func seal(key: [UInt8], sid: [UInt8], payload: [UInt8], nonce: [UInt8]? = nil) throws -> [UInt8] {
        let nonce = nonce ?? Vault.randomBytes(nonceBytes)
        let box = try AES.GCM.seal(payload, using: SymmetricKey(data: tag(key, vaultKey)),
                                   nonce: try AES.GCM.Nonce(data: nonce), authenticating: magicV2 + sid)
        return nonce + Array(box.ciphertext) + Array(box.tag)
    }

    public static func unseal(key: [UInt8], sid: [UInt8], sealed: [UInt8]) throws -> [UInt8] {
        let damaged = VaultError.invalid("The vault file is damaged.")
        guard sealed.count >= sealOverhead else { throw damaged }
        do {
            let box = try AES.GCM.SealedBox(combined: sealed)
            return Array(try AES.GCM.open(box, using: SymmetricKey(data: tag(key, vaultKey)),
                                          authenticating: magicV2 + sid))
        } catch {
            throw damaged
        }
    }
}

/// Arithmetic modulo p = 2^255 - 19, enough for Elligator 2: eight 32-bit limbs, least
/// significant first, always reduced below p. Like the BigInteger code on the other apps,
/// it is not constant time; it runs once per transfer on a hash of the code and session ID.
struct Field25519: Equatable {
    private(set) var limbs: [UInt32]

    static let p = Field25519(unchecked: [0xffff_ffed, 0xffff_ffff, 0xffff_ffff, 0xffff_ffff,
                                          0xffff_ffff, 0xffff_ffff, 0xffff_ffff, 0x7fff_ffff])
    static let zero = Field25519(small: 0)
    static let one = Field25519(small: 1)
    /// p - 2, for inverses, and (p - 1) / 2, for the square test.
    private static let pMinusTwo: [UInt32] = [0xffff_ffeb, 0xffff_ffff, 0xffff_ffff, 0xffff_ffff,
                                              0xffff_ffff, 0xffff_ffff, 0xffff_ffff, 0x7fff_ffff]
    private static let halfOfPMinusOne: [UInt32] = [0xffff_fff6, 0xffff_ffff, 0xffff_ffff, 0xffff_ffff,
                                                    0xffff_ffff, 0xffff_ffff, 0xffff_ffff, 0x3fff_ffff]

    private init(unchecked limbs: [UInt32]) {
        self.limbs = limbs
    }

    init(small value: UInt32) {
        var limbs = [UInt32](repeating: 0, count: 8)
        limbs[0] = value
        self.limbs = limbs
    }

    /// 32 little-endian bytes, reduced modulo p.
    init(littleEndian bytes: [UInt8]) {
        var limbs = [UInt32](repeating: 0, count: 8)
        for index in 0..<min(bytes.count, 32) {
            limbs[index / 4] |= UInt32(bytes[index]) << (8 * UInt32(index % 4))
        }
        self = Field25519.reduce(limbs, top: 0)
    }

    var littleEndian: [UInt8] {
        limbs.flatMap { limb in (0..<4).map { UInt8(truncatingIfNeeded: limb >> (8 * UInt32($0))) } }
    }

    /// `limbs` plus `top` times 2^256, below p. 2^256 is 38 modulo p.
    private static func reduce(_ input: [UInt32], top: UInt64) -> Field25519 {
        var limbs = input
        var carry = top
        while carry > 0 {
            var add = carry * 38
            for index in 0..<8 where add > 0 {
                let sum = UInt64(limbs[index]) + add
                limbs[index] = UInt32(truncatingIfNeeded: sum)
                add = sum >> 32
            }
            carry = add
        }
        var value = Field25519(unchecked: limbs)
        while !value.isBelow(p) { value = value.minus(p) }
        return value
    }

    private func isBelow(_ other: Field25519) -> Bool {
        for index in stride(from: 7, through: 0, by: -1) where limbs[index] != other.limbs[index] {
            return limbs[index] < other.limbs[index]
        }
        return false
    }

    /// self - other, for self >= other.
    private func minus(_ other: Field25519) -> Field25519 {
        var out = limbs
        var borrow: Int64 = 0
        for index in 0..<8 {
            var difference = Int64(limbs[index]) - Int64(other.limbs[index]) - borrow
            borrow = 0
            if difference < 0 {
                difference += 1 << 32
                borrow = 1
            }
            out[index] = UInt32(difference)
        }
        return Field25519(unchecked: out)
    }

    static func + (left: Field25519, right: Field25519) -> Field25519 {
        var out = [UInt32](repeating: 0, count: 8)
        var carry: UInt64 = 0
        for index in 0..<8 {
            let sum = UInt64(left.limbs[index]) + UInt64(right.limbs[index]) + carry
            out[index] = UInt32(truncatingIfNeeded: sum)
            carry = sum >> 32
        }
        return reduce(out, top: carry)
    }

    static prefix func - (value: Field25519) -> Field25519 {
        value == zero ? zero : p.minus(value)
    }

    static func - (left: Field25519, right: Field25519) -> Field25519 {
        left + -right
    }

    static func * (left: Field25519, right: Field25519) -> Field25519 {
        var wide = [UInt32](repeating: 0, count: 16)
        for row in 0..<8 {
            var carry: UInt64 = 0
            for column in 0..<8 {
                let current = UInt64(left.limbs[row]) * UInt64(right.limbs[column]) + UInt64(wide[row + column]) + carry
                wide[row + column] = UInt32(truncatingIfNeeded: current)
                carry = current >> 32
            }
            wide[row + 8] = UInt32(truncatingIfNeeded: carry)
        }
        var out = [UInt32](repeating: 0, count: 8)
        var carry: UInt64 = 0
        for index in 0..<8 {
            let current = UInt64(wide[index]) + 38 * UInt64(wide[index + 8]) + carry
            out[index] = UInt32(truncatingIfNeeded: current)
            carry = current >> 32
        }
        return reduce(out, top: carry)
    }

    private func power(_ exponent: [UInt32]) -> Field25519 {
        var result = Field25519.one
        for limb in exponent.reversed() {
            for bit in stride(from: 31, through: 0, by: -1) {
                result = result * result
                if (limb >> UInt32(bit)) & 1 == 1 { result = result * self }
            }
        }
        return result
    }

    var inverse: Field25519 { power(Field25519.pMinusTwo) }

    var isSquare: Bool {
        let legendre = power(Field25519.halfOfPMinusOne)
        return legendre == .zero || legendre == .one
    }
}
