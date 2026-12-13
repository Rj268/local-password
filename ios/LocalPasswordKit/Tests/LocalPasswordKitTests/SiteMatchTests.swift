import LocalPasswordKit
import XCTest

/// The same cases as SiteMatchTest.kt.
final class SiteMatchTests: XCTestCase {
    func testSameHostMatchesWithOrWithoutAScheme() {
        for saved in ["example.com", "https://example.com/login", "http://example.com", "EXAMPLE.com.",
                      " example.com/path?q=1 ", "https://user:secret@example.com:8443/x"] {
            XCTAssertTrue(SiteMatch.sameSite(saved, "example.com"), saved)
        }
    }

    func testWwwAndBareDomainAreOneSite() {
        XCTAssertTrue(SiteMatch.sameSite("https://www.example.com/login", "example.com"))
        XCTAssertTrue(SiteMatch.sameSite("example.com", "www.example.com"))
        XCTAssertTrue(SiteMatch.sameSite("www.example.com", "WWW.EXAMPLE.COM"))
    }

    func testOtherHostsDoNotMatch() {
        let cases = [
            ("https://login.example.com", "example.com"),
            ("https://www.example.com", "login.example.com"),
            ("https://example.com.attacker.test", "example.com"),
            ("https://www.example.com.attacker.test", "example.com"),
            ("https://wwwexample.com", "example.com"),
            ("https://www.com", "com"),
            ("", "example.com"),
            ("   ", "example.com"),
            ("https://", "example.com"),
            ("https://exa mple.com", "exa"),
            ("example.com", ""),
        ]
        for (saved, requested) in cases {
            XCTAssertFalse(SiteMatch.sameSite(saved, requested), "\(saved) vs \(requested)")
        }
    }

    func testInternationalNamesCompareAsPunycode() {
        XCTAssertEqual(SiteMatch.host("https://bücher.example/login"), "xn--bcher-kva.example")
        XCTAssertEqual(SiteMatch.host("München.example"), "xn--mnchen-3ya.example")
        XCTAssertTrue(SiteMatch.sameSite("bücher.example", "xn--bcher-kva.example"))
    }

    func testBracketedAddressesKeepTheirBrackets() {
        XCTAssertEqual(SiteMatch.host("https://[::1]:8443/"), "[::1]")
        XCTAssertNil(SiteMatch.host("https://[::1"))
    }
}
