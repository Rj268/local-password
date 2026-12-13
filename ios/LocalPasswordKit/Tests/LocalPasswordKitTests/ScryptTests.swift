import LocalPasswordKit
import XCTest

/// RFC 7914 section 12 test vectors.
final class ScryptTests: XCTestCase {
    func testRfcVectorPasswordNaCl() {
        let key = Scrypt.derive(password: Array("password".utf8), salt: Array("NaCl".utf8), n: 1024, r: 8, p: 16, length: 64)
        XCTAssertEqual(SharedFixtures.hexString(key),
                       "fdbabe1c9d3472007856e7190d01e9fe7c6ad7cbc8237830e77376634b3731622eaf30d92e22a3886ff109279d9830dac727afb94a83ee6d8360cbdfa2cc0640")
    }

    func testRfcVectorPleaseLetMeIn() {
        let key = Scrypt.derive(password: Array("pleaseletmein".utf8), salt: Array("SodiumChloride".utf8),
                                n: 16384, r: 8, p: 1, length: 64)
        XCTAssertEqual(SharedFixtures.hexString(key),
                       "7023bdcb3afd7348461c06cd81fd38ebfda8fbba904f8e3ea9b543f6545da1f2d5432955613f0fcf62d49705242a9af9e61e85dc0d651e40dfcf017b45575887")
    }
}
