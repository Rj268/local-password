package app.localpassword

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class SiteMatchTest {
    @Test
    fun sameHostMatchesWithOrWithoutAScheme() {
        listOf(
            "example.com",
            "https://example.com/login",
            "http://example.com",
            "EXAMPLE.com.",
            " example.com/path?q=1 ",
            "https://user:secret@example.com:8443/x",
        ).forEach { saved -> assertEquals(true, SiteMatch.sameSite(saved, "example.com"), saved) }
    }

    @Test
    fun wwwAndBareDomainAreOneSite() {
        assertEquals(true, SiteMatch.sameSite("https://www.example.com/login", "example.com"))
        assertEquals(true, SiteMatch.sameSite("example.com", "www.example.com"))
        assertEquals(true, SiteMatch.sameSite("www.example.com", "WWW.EXAMPLE.COM"))
    }

    @Test
    fun otherHostsDoNotMatch() {
        listOf(
            "https://login.example.com" to "example.com",
            "https://www.example.com" to "login.example.com",
            "https://example.com.attacker.test" to "example.com",
            "https://www.example.com.attacker.test" to "example.com",
            "https://wwwexample.com" to "example.com",
            "https://www.com" to "com",
            "" to "example.com",
            "   " to "example.com",
            "https://" to "example.com",
            "https://exa mple.com" to "exa",
            "example.com" to "",
        ).forEach { (saved, requested) -> assertEquals(false, SiteMatch.sameSite(saved, requested), "$saved vs $requested") }
    }

    @Test
    fun internationalNamesCompareAsPunycode() {
        assertEquals("xn--bcher-kva.example", SiteMatch.host("https://bücher.example/login"))
        assertEquals(true, SiteMatch.sameSite("bücher.example", "xn--bcher-kva.example"))
    }

    @Test
    fun bracketedAddressesKeepTheirBrackets() {
        assertEquals("[::1]", SiteMatch.host("https://[::1]:8443/"))
        assertEquals(null, SiteMatch.host("https://[::1"))
    }
}
