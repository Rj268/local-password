package app.localpassword

import java.net.IDN
import java.util.Locale

/** Which saved logins Autofill offers for a requested web domain. */
object SiteMatch {
    /** Lowercase ASCII host of a saved URL or a bare domain; one without a scheme is taken as https. */
    fun host(value: String): String? {
        val trimmed = value.trim()
        if (trimmed.isEmpty() || trimmed.any { it.code <= 32 }) return null
        val rest = if (trimmed.contains("://")) trimmed.substringAfter("://") else trimmed
        val authority = rest.takeWhile { it != '/' && it != '?' && it != '#' }.substringAfterLast('@')
        val raw = if (authority.startsWith("[")) {
            authority.substringBefore(']', missingDelimiterValue = "").takeIf { it.isNotEmpty() }?.plus("]")
        } else {
            authority.substringBefore(':')
        } ?: return null
        val ascii = if (raw.startsWith("[")) {
            raw
        } else {
            try {
                IDN.toASCII(raw, IDN.ALLOW_UNASSIGNED)
            } catch (_: IllegalArgumentException) {
                return null
            }
        }
        return ascii.lowercase(Locale.ROOT).trimEnd('.').ifEmpty { null }
    }

    /**
     * Treats www.example.com and example.com as one site. Other subdomains stay separate:
     * telling a shared suffix (co.uk) from a site needs the Public Suffix List.
     */
    fun siteHost(value: String): String? {
        val found = host(value) ?: return null
        val apex = found.removePrefix("www.")
        return if (found.startsWith("www.") && apex.contains('.')) apex else found
    }

    fun sameSite(savedUrl: String, requestedDomain: String): Boolean {
        val saved = siteHost(savedUrl) ?: return false
        return saved == siteHost(requestedDomain)
    }
}
