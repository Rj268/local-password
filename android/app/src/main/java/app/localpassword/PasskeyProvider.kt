package app.localpassword

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.credentials.provider.CallingAppInfo
import java.util.concurrent.atomic.AtomicInteger

/**
 * What the passkey service and screen share: the browsers allowed to report a website's
 * origin (Google's published list, shipped in the app) and the public suffix list. Both
 * are read from the app's own files; nothing is downloaded.
 */
internal object PasskeyProvider {
    @Volatile private var allowlist: String? = null

    @Volatile private var rules: PasskeySites.SuffixRules? = null
    private val requestCodes = AtomicInteger(1)

    private fun asset(context: Context, name: String): String = context.assets.open(name).bufferedReader().use { it.readText() }

    fun allowlist(context: Context): String = allowlist ?: synchronized(this) {
        allowlist ?: PasskeyRequests.privilegedAllowlist(AutofillTrust.parseBrowsers(asset(context, "trusted_browsers.json")))
            .also { allowlist = it }
    }

    fun rules(context: Context): PasskeySites.SuffixRules = rules ?: synchronized(this) {
        rules ?: PasskeySites.parseRules(asset(context, "public_suffixes.txt")).also { rules = it }
    }

    /**
     * The website a trusted browser says it is asking for, or null for any other app: only
     * browsers on the list, signed with their known certificate, can speak for a website.
     */
    fun origin(context: Context, info: CallingAppInfo?): String? = try {
        info?.getOrigin(allowlist(context))?.let(PasskeyRequests::cleanOrigin)?.takeIf { it.isNotEmpty() }
    } catch (_: Exception) {
        null
    }

    /** The asking app's name and package, for the screen. */
    fun appName(context: Context, info: CallingAppInfo?): String {
        val name = info?.packageName.orEmpty()
        if (name.isEmpty()) return context.getString(R.string.the_requesting_app)
        val label = try {
            context.packageManager.getApplicationLabel(context.packageManager.getApplicationInfo(name, 0)).toString()
        } catch (_: PackageManager.NameNotFoundException) {
            ""
        }
        return if (label.isEmpty()) name else "$label ($name)"
    }

    /** A PendingIntent for the passkey screen; Credential Manager adds the request to it. */
    fun pendingIntent(context: Context, intent: Intent): PendingIntent = PendingIntent.getActivity(
        context,
        requestCodes.getAndIncrement(),
        intent,
        PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
    )
}
