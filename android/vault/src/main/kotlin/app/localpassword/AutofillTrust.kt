package app.localpassword

import java.security.MessageDigest
import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject

/**
 * Who is asking Autofill for a login. Any app can label its fields with any web
 * domain, so [webDomain] is only believed when [trustedBrowser] is true: the app is
 * a browser on the allowlist and signed with that browser's certificate.
 */
data class AutofillOrigin(
    val packageName: String,
    val webDomain: String?,
    val trustedBrowser: Boolean,
) {
    /** The site to match saved URLs against, or null when only the app can be identified. */
    val site: String? get() = webDomain?.takeIf { trustedBrowser }

    /** A web domain the app reported that could not be checked. */
    val unverifiedDomain: String? get() = webDomain?.takeIf { !trustedBrowser }
}

object AutofillTrust {
    /** Extra holding the Android package names a login was filled into or saved from. */
    const val APPS_KEY = "android_apps"
    private const val MAX_APPS = 20

    /** Package name to SHA-256 certificate fingerprints, from the bundled allowlist. */
    fun parseBrowsers(json: String): Map<String, Set<String>> {
        val browsers = JSONObject(json).getJSONObject("browsers")
        return browsers.keys().asSequence().associateWith { name ->
            val prints = browsers.getJSONArray(name)
            (0 until prints.length()).map { normalizeFingerprint(prints.getString(it)) }.toSet()
        }
    }

    fun normalizeFingerprint(text: String): String =
        text.filter { it.isLetterOrDigit() }.uppercase(Locale.ROOT).chunked(2).joinToString(":")

    fun fingerprint(certificate: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(certificate).joinToString(":") { "%02X".format(it) }

    /** True when every signer of [packageName] is a known certificate for that browser. */
    fun isTrustedBrowser(browsers: Map<String, Set<String>>, packageName: String, signers: Collection<String>): Boolean {
        val known = browsers[packageName] ?: return false
        return signers.isNotEmpty() && signers.all { normalizeFingerprint(it) in known }
    }

    fun linkedApps(item: SavedPassword): List<String> = when (val value = item.extras[APPS_KEY]) {
        is JSONArray -> (0 until value.length()).mapNotNull { value.optString(it).takeIf(String::isNotBlank) }
        is Iterable<*> -> value.mapNotNull { (it as? String)?.takeIf(String::isNotBlank) }
        is String -> listOf(value).filter { it.isNotBlank() }
        else -> emptyList()
    }

    fun withLinkedApp(item: SavedPassword, packageName: String): SavedPassword {
        val apps = linkedApps(item)
        if (packageName.isBlank() || packageName in apps) return item
        return item.copy(extras = item.extras + (APPS_KEY to (apps + packageName).takeLast(MAX_APPS)))
    }

    fun matches(item: SavedPassword, origin: AutofillOrigin): Boolean {
        val site = origin.site
        return if (site != null) SiteMatch.sameSite(item.url, site) else origin.packageName in linkedApps(item)
    }

    /** A login already saved for this site or app under [username], ignoring case. */
    fun existing(items: List<SavedPassword>, origin: AutofillOrigin, username: String): SavedPassword? =
        items.firstOrNull { !it.archived && matches(it, origin) && it.username.equals(username.trim(), ignoreCase = true) }

    /** [base], or [base] with " 2", " 3"… so it does not clash with a saved name. */
    fun freeName(items: List<SavedPassword>, base: String): String {
        val label = base.trim().take(70)
        val taken = items.map { it.name.lowercase(Locale.ROOT) }.toSet()
        if (label.isEmpty() || label.lowercase(Locale.ROOT) !in taken) return label
        return (2..999).map { "$label $it" }.first { it.lowercase(Locale.ROOT) !in taken }
    }

    /** Items with a new login from Autofill. A trusted site becomes its URL; otherwise it is linked to the app. */
    fun addLogin(
        items: List<SavedPassword>,
        origin: AutofillOrigin,
        name: String,
        username: String,
        password: String,
    ): List<SavedPassword> {
        val now = Vault.utcNow()
        val site = origin.site?.let { SiteMatch.host(it) }
        val entry = SavedPassword(
            name = Vault.cleanName(name),
            password = password,
            username = username.trim(),
            url = site?.let { "https://$it" }.orEmpty(),
            created = now,
            modified = now,
        )
        return Vault.addEntry(items, if (site == null) withLinkedApp(entry, origin.packageName) else entry)
    }

    /** Items with [name]'s password changed; the old one moves to its history. */
    fun updatePassword(items: List<SavedPassword>, name: String, password: String): List<SavedPassword> {
        val current = items.firstOrNull { it.name == name }
            ?: throw VaultException(VaultText.text("That saved password is gone."))
        val changed = Vault.withChangedPassword(current, password)
        return items.map { if (it.name == name) changed else it }
    }
}
