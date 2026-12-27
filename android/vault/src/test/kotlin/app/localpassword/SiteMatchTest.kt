package app.localpassword

import org.json.JSONObject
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
            "https://user:secret@example.com:8443/x"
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
            "example.com" to ""
        ).forEach { (saved, requested) -> assertEquals(false, SiteMatch.sameSite(saved, requested), "$saved vs $requested") }
    }

    @Test
    fun internationalNamesCompareAsPunycode() {
        assertEquals("xn--bcher-kva.example", SiteMatch.host("https://bücher.example/login"))
        assertEquals(true, SiteMatch.sameSite("bücher.example", "xn--bcher-kva.example"))
    }

    /** The same cases as test_browser_native.py and SiteMatchTests.swift, checked against a browser's own parser in Node. */
    @Test
    fun internationalNamesFollowTheBrowsersRules() {
        val cases = JSONObject(javaClass.getResource("/site_host_vectors.json")!!.readText()).getJSONArray("hosts")
        for (index in 0 until cases.length()) {
            val typed = cases.getJSONArray(index).getString(0)
            assertEquals(cases.getJSONArray(index).getString(1), SiteMatch.host("https://$typed/login"), typed)
        }
        assertEquals(false, SiteMatch.sameSite("https://straße.example", "strasse.example"))
        assertEquals(true, SiteMatch.sameSite("https://straße.example", "xn--strae-oqa.example"))
        assertEquals(null, SiteMatch.host("ü".repeat(64) + ".example"))
        assertEquals(null, SiteMatch.host("example..com"))
    }

    @Test
    fun bracketedAddressesKeepTheirBrackets() {
        assertEquals("[::1]", SiteMatch.host("https://[::1]:8443/"))
        assertEquals(null, SiteMatch.host("https://[::1"))
    }
}
