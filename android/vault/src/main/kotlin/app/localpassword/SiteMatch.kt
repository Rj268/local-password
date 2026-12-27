package app.localpassword

import java.text.Normalizer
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
        return if (raw.startsWith("[")) raw.lowercase(Locale.ROOT) else asciiHost(raw)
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

    /** Characters a host name loses: soft hyphen, zero-width space, word joiner, variation selectors. */
    private val leftOut = Regex("[\\u00AD\\u034F\\u180B-\\u180D\\u200B\\u2060\\u2064\\uFE00-\\uFE0F\\uFEFF]")

    /**
     * The ASCII form of a host name as browsers make it (UTS #46): "straße" and "strasse" are two
     * sites. java.net.IDN follows older rules that make them one. Letters are lowercased one by
     * one, because a whole word that ends in "Σ" would get another last letter ("ς").
     */
    private fun asciiHost(name: String): String? {
        var host = name
        if (name.any { it.code >= 128 }) {
            val text = Normalizer.normalize(leftOut.replace(name, ""), Normalizer.Form.NFKC).replace('\u3002', '.').replace('ẞ', 'ß')
            val lower = StringBuilder()
            text.codePoints().forEach { lower.append(String(Character.toChars(it)).lowercase(Locale.ROOT)) }
            host = Normalizer.normalize(lower, Normalizer.Form.NFC).split('.')
                .joinToString(".") { label -> if (label.all { it.code < 128 }) label else "xn--" + punycode(label) }
        }
        host = host.lowercase(Locale.ROOT).removeSuffix(".")
        return host.takeIf { it.split('.').all { label -> label.length in 1..63 } }
    }

    /** RFC 3492 Punycode encoding of one label. */
    private fun punycode(label: String): String {
        val points = label.codePoints().toArray()
        val output = StringBuilder()
        points.filter { it < 128 }.forEach { output.append(it.toChar()) }
        val basic = output.length
        if (basic > 0) output.append('-')
        var handled = basic
        var next = 128
        var delta = 0L
        var bias = 72
        while (handled < points.size) {
            val lowest = points.filter { it >= next }.min()
            delta += (lowest - next).toLong() * (handled + 1)
            next = lowest
            for (point in points) {
                if (point < next) delta += 1
                if (point != next) continue
                var rest = delta
                var k = 36
                while (true) {
                    val limit = (k - bias).coerceIn(1, 26)
                    if (rest < limit) break
                    output.append(digit(limit + ((rest - limit) % (36 - limit)).toInt()))
                    rest = (rest - limit) / (36 - limit)
                    k += 36
                }
                output.append(digit(rest.toInt()))
                bias = adapted(if (handled == basic) delta / 700 else delta / 2, handled + 1)
                delta = 0
                handled += 1
            }
            delta += 1
            next += 1
        }
        return output.toString()
    }

    private fun digit(value: Int): Char = if (value < 26) 'a' + value else '0' + (value - 26)

    private fun adapted(damped: Long, count: Int): Int {
        var delta = damped + damped / count
        var k = 0
        while (delta > 35 * 26 / 2) {
            delta /= 35
            k += 36
        }
        return k + (36 * delta / (delta + 38)).toInt()
    }
}
