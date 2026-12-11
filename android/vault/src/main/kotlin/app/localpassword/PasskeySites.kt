package app.localpassword

/**
 * Which website may use which passkey: the WebAuthn rp_id check. The same rules as
 * passkey_sites.py on the computer, checked against the same cases in
 * passkey_site_vectors.json (see docs/PASSKEYS.md).
 *
 * A page may use a passkey only when its rp_id is the page's own host, or a parent domain
 * of it that is not a public suffix: accounts.example.co.uk may use example.co.uk but never
 * co.uk, and one GitHub Pages site can never use another's. These are the HTML standard's
 * "is a registrable domain suffix of or is equal to" rules, with the Public Suffix List in
 * public_suffixes.txt. Hosts are compared as lower-case ASCII, so internationalised names
 * must already be in their xn-- form, as browsers report them.
 */
object PasskeySites {
    private val LABEL = Regex("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
    private val PORT = Regex("[0-9]{1,5}")
    private const val MAX_HOST_LENGTH = 253
    private const val MAX_PORT = 65535

    /** The Public Suffix List as three sets of rules. */
    class SuffixRules(val plain: Set<String>, val wildcard: Set<String>, val exception: Set<String>)

    data class Origin(val scheme: String, val host: String, val port: Int?)

    /** Rules from public_suffixes.txt: one per line, # comments, *. wildcards, ! exceptions. */
    fun parseRules(text: String): SuffixRules {
        val plain = HashSet<String>()
        val wildcard = HashSet<String>()
        val exception = HashSet<String>()
        for (line in text.lineSequence()) {
            val rule = line.trim().lowercase()
            when {
                rule.isEmpty() || rule.startsWith("#") -> continue
                rule.startsWith("!") -> exception.add(rule.substring(1))
                rule.startsWith("*.") -> wildcard.add(rule.substring(2))
                else -> plain.add(rule)
            }
        }
        return SuffixRules(plain, wildcard, exception)
    }

    /** A lower-case ASCII domain name, not an IP address. */
    fun isDomain(host: String): Boolean {
        if (host.isEmpty() || host.length > MAX_HOST_LENGTH || host.endsWith(".")) return false
        val labels = host.split(".")
        if (!labels.all { LABEL.matches(it) }) return false
        return !labels.last().all { it in '0'..'9' }
    }

    /** The public suffix of a domain: an exception rule wins, then the longest rule, then the last label. */
    fun publicSuffix(host: String, rules: SuffixRules): String {
        val labels = host.split(".")
        for (start in labels.indices) {
            if (labels.subList(start, labels.size).joinToString(".") in rules.exception) {
                return labels.subList(start + 1, labels.size).joinToString(".")
            }
        }
        for (start in labels.indices) {
            val candidate = labels.subList(start, labels.size).joinToString(".")
            val parent = labels.subList(start + 1, labels.size).joinToString(".")
            if (candidate in rules.plain || (start + 1 < labels.size && parent in rules.wildcard)) return candidate
        }
        return labels.last()
    }

    /** scheme://host[:port] with nothing after it; null for anything else. */
    fun parseOrigin(origin: String): Origin? {
        val separator = origin.indexOf("://")
        if (separator < 0) return null
        val scheme = origin.substring(0, separator)
        if (scheme != "https" && scheme != "http") return null
        val rest = origin.substring(separator + 3)
        val colon = rest.indexOf(':')
        val host = if (colon < 0) rest else rest.substring(0, colon)
        var port: Int? = null
        if (colon >= 0) {
            val text = rest.substring(colon + 1)
            if (!PORT.matches(text)) return null
            port = text.toInt()
            if (port !in 1..MAX_PORT) return null
        }
        if (!isDomain(host)) return null
        return Origin(scheme, host, port)
    }

    /** https, or http on localhost for testing, as browsers allow. */
    fun isSecure(origin: Origin): Boolean = origin.scheme == "https" || origin.host == "localhost"

    /** True when a page at origin may create or use passkeys for rpId. */
    fun rpIdAllowed(rpId: String, origin: String, rules: SuffixRules): Boolean {
        val parsed = parseOrigin(origin) ?: return false
        if (!isSecure(parsed) || !isDomain(rpId)) return false
        val host = parsed.host
        if (rpId == host) return true
        if (!host.endsWith(".$rpId")) return false
        if (publicSuffix(rpId, rules) == rpId) return false
        val hostSuffix = publicSuffix(host, rules)
        return !(hostSuffix == rpId || hostSuffix.endsWith(".$rpId"))
    }

    /** The rp_id a site gets when it names none: its own host. */
    fun defaultRpId(origin: String): String? {
        val parsed = parseOrigin(origin) ?: return null
        return if (isSecure(parsed)) parsed.host else null
    }
}
