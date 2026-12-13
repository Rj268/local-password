import CryptoKit
import Foundation

/// scrypt (RFC 7914), written here because Apple's frameworks do not include it.
/// PBKDF2 runs with one iteration, as scrypt specifies, so HMAC-SHA256 from CryptoKit
/// is all it needs. Checked against the RFC's test vectors.
public enum Scrypt {
    public static func derive(password: [UInt8], salt: [UInt8], n: Int, r: Int, p: Int, length: Int) -> [UInt8] {
        precondition(n > 1 && n & (n - 1) == 0, "scrypt N must be a power of two above 1")
        precondition(r > 0 && p > 0 && length > 0)
        let blockBytes = 128 * r
        let words = 32 * r
        var b = pbkdf2SHA256(password: password, salt: salt, length: p * blockBytes)
        let x = UnsafeMutablePointer<UInt32>.allocate(capacity: words)
        let y = UnsafeMutablePointer<UInt32>.allocate(capacity: words)
        let v = UnsafeMutablePointer<UInt32>.allocate(capacity: words * n)
        let t = UnsafeMutablePointer<UInt32>.allocate(capacity: 16)
        defer {
            // The work area held key material: clear it before giving it back.
            x.update(repeating: 0, count: words)
            y.update(repeating: 0, count: words)
            v.update(repeating: 0, count: words * n)
            t.update(repeating: 0, count: 16)
            x.deallocate()
            y.deallocate()
            v.deallocate()
            t.deallocate()
        }
        for block in 0..<p {
            let offset = block * blockBytes
            for k in 0..<words {
                let at = offset + 4 * k
                x[k] = UInt32(b[at]) | UInt32(b[at + 1]) << 8 | UInt32(b[at + 2]) << 16 | UInt32(b[at + 3]) << 24
            }
            for i in 0..<n {
                (v + i * words).update(from: x, count: words)
                blockMix(x, y, t, r)
            }
            for _ in 0..<n {
                let j = Int(x[(2 * r - 1) * 16] & UInt32(truncatingIfNeeded: n - 1))
                let row = v + j * words
                for k in 0..<words { x[k] ^= row[k] }
                blockMix(x, y, t, r)
            }
            for k in 0..<words {
                let at = offset + 4 * k
                let word = x[k]
                b[at] = UInt8(truncatingIfNeeded: word)
                b[at + 1] = UInt8(truncatingIfNeeded: word >> 8)
                b[at + 2] = UInt8(truncatingIfNeeded: word >> 16)
                b[at + 3] = UInt8(truncatingIfNeeded: word >> 24)
            }
        }
        let key = pbkdf2SHA256(password: password, salt: b, length: length)
        for index in b.indices { b[index] = 0 }
        return key
    }

    /// PBKDF2-HMAC-SHA256 with one iteration: block i is HMAC(password, salt || i).
    static func pbkdf2SHA256(password: [UInt8], salt: [UInt8], length: Int) -> [UInt8] {
        let key = SymmetricKey(data: password)
        var out = [UInt8]()
        out.reserveCapacity(length + 32)
        var counter: UInt32 = 1
        while out.count < length {
            var mac = HMAC<SHA256>(key: key)
            mac.update(data: salt)
            mac.update(data: withUnsafeBytes(of: counter.bigEndian) { Array($0) })
            out.append(contentsOf: mac.finalize())
            counter += 1
        }
        return Array(out.prefix(length))
    }

    /// BlockMix with Salsa20/8 on the 2r 64-byte blocks in b; y is scratch space.
    private static func blockMix(_ b: UnsafeMutablePointer<UInt32>, _ y: UnsafeMutablePointer<UInt32>,
                                 _ t: UnsafeMutablePointer<UInt32>, _ r: Int) {
        t.update(from: b + (2 * r - 1) * 16, count: 16)
        for i in 0..<(2 * r) {
            let block = b + i * 16
            for k in 0..<16 { t[k] ^= block[k] }
            salsa8(t)
            (y + i * 16).update(from: t, count: 16)
        }
        for i in 0..<r {
            (b + i * 16).update(from: y + 2 * i * 16, count: 16)
            (b + (i + r) * 16).update(from: y + (2 * i + 1) * 16, count: 16)
        }
    }

    @inline(__always)
    private static func rotl(_ value: UInt32, _ count: UInt32) -> UInt32 {
        (value << count) | (value >> (32 - count))
    }

    private static func salsa8(_ b: UnsafeMutablePointer<UInt32>) {
        var x0 = b[0], x1 = b[1], x2 = b[2], x3 = b[3]
        var x4 = b[4], x5 = b[5], x6 = b[6], x7 = b[7]
        var x8 = b[8], x9 = b[9], x10 = b[10], x11 = b[11]
        var x12 = b[12], x13 = b[13], x14 = b[14], x15 = b[15]
        for _ in 0..<4 {
            x4 ^= rotl(x0 &+ x12, 7); x8 ^= rotl(x4 &+ x0, 9)
            x12 ^= rotl(x8 &+ x4, 13); x0 ^= rotl(x12 &+ x8, 18)
            x9 ^= rotl(x5 &+ x1, 7); x13 ^= rotl(x9 &+ x5, 9)
            x1 ^= rotl(x13 &+ x9, 13); x5 ^= rotl(x1 &+ x13, 18)
            x14 ^= rotl(x10 &+ x6, 7); x2 ^= rotl(x14 &+ x10, 9)
            x6 ^= rotl(x2 &+ x14, 13); x10 ^= rotl(x6 &+ x2, 18)
            x3 ^= rotl(x15 &+ x11, 7); x7 ^= rotl(x3 &+ x15, 9)
            x11 ^= rotl(x7 &+ x3, 13); x15 ^= rotl(x11 &+ x7, 18)
            x1 ^= rotl(x0 &+ x3, 7); x2 ^= rotl(x1 &+ x0, 9)
            x3 ^= rotl(x2 &+ x1, 13); x0 ^= rotl(x3 &+ x2, 18)
            x6 ^= rotl(x5 &+ x4, 7); x7 ^= rotl(x6 &+ x5, 9)
            x4 ^= rotl(x7 &+ x6, 13); x5 ^= rotl(x4 &+ x7, 18)
            x11 ^= rotl(x10 &+ x9, 7); x8 ^= rotl(x11 &+ x10, 9)
            x9 ^= rotl(x8 &+ x11, 13); x10 ^= rotl(x9 &+ x8, 18)
            x12 ^= rotl(x15 &+ x14, 7); x13 ^= rotl(x12 &+ x15, 9)
            x14 ^= rotl(x13 &+ x12, 13); x15 ^= rotl(x14 &+ x13, 18)
        }
        b[0] &+= x0; b[1] &+= x1; b[2] &+= x2; b[3] &+= x3
        b[4] &+= x4; b[5] &+= x5; b[6] &+= x6; b[7] &+= x7
        b[8] &+= x8; b[9] &+= x9; b[10] &+= x10; b[11] &+= x11
        b[12] &+= x12; b[13] &+= x13; b[14] &+= x14; b[15] &+= x15
    }
}
