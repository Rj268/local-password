package app.localpassword

import java.security.MessageDigest
import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject

/**
 * Who is asking Autofill for a login. Any app can label its fields with any web
 * domain, so [webDomain] is only believed when [trustedBrowser] is true: the app is
 * a browser on the allowlist and signed with that browser's certificate.
 *
 * [signers] are the SHA-256 fingerprints of the certificates the app is signed with, or proves it was signed with
 * before. They are empty when Android does not say.
 */
data class AutofillOrigin(
    val packageName: String,
    val webDomain: String?,
    val trustedBrowser: Boolean,
    val signers: List<String> = emptyList()
) {
    /** The site to match saved URLs against, or null when only the app can be identified. */
    val site: String? get() = webDomain?.takeIf { trustedBrowser }

    /** A web domain the app reported that could not be checked. */
    val unverifiedDomain: String? get() = webDomain?.takeIf { !trustedBrowser }
}

/** What a login knows about the app that asks for it. */
enum class AppLink {
    NONE,

    /** It was used in this app before. */
    SAME,

    /** It was used in an app with this package name that someone else signed. */
    OTHER_SIGNER
}

object AutofillTrust {
    /**
     * Extra holding the Android apps a login was filled into or saved from: each package name, and
     * "package@fingerprint" for its signers. 1.39.0 and earlier know only the names.
     */
    const val APPS_KEY = "android_apps"
    private const val SIGNED_BY = "@"
    private const val MAX_ENTRIES = 60
    private const val MAX_SIGNERS = 5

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

    /** The package names of the apps [item] was used in. */
    fun linkedApps(item: SavedPassword): List<String> = appEntries(item).filter { SIGNED_BY !in it }

    private fun appEntries(item: SavedPassword): List<String> = when (val value = item.extras[APPS_KEY]) {
        is JSONArray -> (0 until value.length()).mapNotNull { value.optString(it).takeIf(String::isNotBlank) }
        is Iterable<*> -> value.mapNotNull { (it as? String)?.takeIf(String::isNotBlank) }
        is String -> listOf(value).filter { it.isNotBlank() }
        else -> emptyList()
    }

    /** [item] remembering the app in [origin] and who signed it. */
    fun withLinkedApp(item: SavedPassword, origin: AutofillOrigin): SavedPassword {
        if (origin.packageName.isBlank()) return item
        val known = appEntries(item)
        val entries = listOf(origin.packageName) + origin.signers.take(MAX_SIGNERS).map { origin.packageName + SIGNED_BY + it }
        val added = entries.filter { it !in known }
        if (added.isEmpty()) return item
        return item.copy(extras = item.extras + (APPS_KEY to (known + added).takeLast(MAX_ENTRIES)))
    }

    /** A link made before signers were remembered, or an app whose signers Android does not say, goes by the name alone. */
    fun appLink(item: SavedPassword, origin: AutofillOrigin): AppLink {
        val known = appEntries(item)
        if (origin.packageName !in known) return AppLink.NONE
        val signers = known.filter { it.startsWith(origin.packageName + SIGNED_BY) }.map { it.substringAfter(SIGNED_BY) }
        val same = signers.isEmpty() || origin.signers.isEmpty() || origin.signers.any { it in signers }
        return if (same) AppLink.SAME else AppLink.OTHER_SIGNER
    }

    fun matches(item: SavedPassword, origin: AutofillOrigin): Boolean {
        val site = origin.site
        return if (site != null) SiteMatch.sameSite(item.url, site) else appLink(item, origin) == AppLink.SAME
    }

    /** A login already saved for this site or app under [username], ignoring case. */
    fun existing(items: List<SavedPassword>, origin: AutofillOrigin, username: String): SavedPassword? =
        items.firstOrNull { !it.archived && matches(it, origin) && it.username.equals(username.trim(), ignoreCase = true) }

    /** [base], or [base] with " 2", " 3"… so it does not clash with a saved name. */
    fun freeName(items: List<SavedPassword>, base: String): String {
        val label = base.trim().takeCharacters(70)
        val taken = items.map { Vault.nameKey(it.name) }.toSet()
        if (label.isEmpty() || Vault.nameKey(label) !in taken) return label
        return (2..999).map { "$label $it" }.first { Vault.nameKey(it) !in taken }
    }

    /** Items with a new login from Autofill. A trusted site becomes its URL; otherwise it is linked to the app. */
    fun addLogin(
        items: List<SavedPassword>,
        origin: AutofillOrigin,
        name: String,
        username: String,
        password: String
    ): List<SavedPassword> {
        val now = Vault.utcNow()
        val site = origin.site?.let { SiteMatch.host(it) }
        val entry = SavedPassword(
            name = Vault.cleanName(name),
            password = password,
            username = username.trim(),
            url = site?.let { "https://$it" }.orEmpty(),
            created = now,
            modified = now
        )
        return Vault.addEntry(items, if (site == null) withLinkedApp(entry, origin) else entry)
    }

    /** Items with [name]'s password changed; the old one moves to its history. */
    fun updatePassword(items: List<SavedPassword>, name: String, password: String): List<SavedPassword> {
        val current = items.firstOrNull { it.name == name }
            ?: throw VaultException(VaultText.text("That login is gone."))
        val changed = Vault.withChangedPassword(current, password)
        return items.map { if (it.name == name) changed else it }
    }
}
