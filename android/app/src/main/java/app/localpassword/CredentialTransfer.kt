package app.localpassword

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import androidx.credentials.providerevents.ProviderEventsManager
import androidx.credentials.providerevents.transfer.CredentialTypes
import androidx.credentials.providerevents.transfer.ExportEntry
import androidx.credentials.providerevents.transfer.ImportCredentialsRequest
import androidx.credentials.providerevents.transfer.RegisterExportRequest
import java.security.MessageDigest
import java.security.SecureRandom
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/**
 * Moving logins and passkeys to and from other password managers on this phone, through
 * Android's credential transfer (androidx.credentials.providerevents).
 *
 * The data goes from one app to the other through a temporary file on the phone. Google
 * Play services only shows the list of apps to choose from: it never sees the logins, and
 * nothing goes online. [CredentialExchange] (in the vault module) turns the vault into the
 * FIDO Credential Exchange Format and back; docs/CREDENTIAL_EXCHANGE.md has the rules.
 */
object CredentialTransfer {
    /** What Local Password keeps; other types (cards, addresses...) are counted, not kept. */
    val TYPES = setOf(
        CredentialTypes.CREDENTIAL_TYPE_BASIC_AUTH,
        CredentialTypes.CREDENTIAL_TYPE_PUBLIC_KEY,
        CredentialTypes.CREDENTIAL_TYPE_TOTP,
        CredentialTypes.CREDENTIAL_TYPE_NOTE
    )
    private const val PREF_ID = "credential_transfer_id"

    @Volatile
    private var registered = false

    private fun prefs(context: Context) = context.getSharedPreferences("local-password", Context.MODE_PRIVATE)

    /**
     * The random name of Local Password's entry in Android's list. Only Android's own list
     * knows it, so a request that carries it came from that list, after the user picked
     * Local Password there.
     */
    @Synchronized
    fun exportId(context: Context): String {
        prefs(context).getString(PREF_ID, null)?.takeIf { it.length >= 43 }?.let { return it }
        val bytes = ByteArray(32).also { SecureRandom().nextBytes(it) }
        val id = CredentialExchange.b64url(bytes)
        prefs(context).edit().putString(PREF_ID, id).apply()
        return id
    }

    fun isOurEntry(context: Context, credId: String?): Boolean {
        val ours = prefs(context).getString(PREF_ID, null) ?: return false
        return credId != null && MessageDigest.isEqual(ours.toByteArray(), credId.toByteArray())
    }

    /**
     * Puts Local Password in the list other apps show when they import. Once per app start,
     * after the vault is unlocked. Phones without Google Play services can't list it; that
     * is not an error the user needs to see.
     */
    suspend fun register(context: Context) {
        if (registered) return
        val app = context.applicationContext
        try {
            withContext(Dispatchers.IO) {
                val request = RegisterExportRequest.create(
                    app,
                    listOf(ExportEntry(exportId(app), null, app.getString(R.string.app_name), icon(app), TYPES))
                )
                ProviderEventsManager.create(app).registerExport(request)
            }
            registered = true
        } catch (exc: CancellationException) {
            throw exc
        } catch (_: Exception) {
        }
    }

    private fun icon(context: Context): Bitmap {
        val drawable = context.packageManager.getApplicationIcon(context.packageName)
        val bitmap = Bitmap.createBitmap(48, 48, Bitmap.Config.ARGB_8888)
        drawable.setBounds(0, 0, 48, 48)
        drawable.draw(Canvas(bitmap))
        return bitmap
    }

    /** Asks Android to let the user pick another password manager; returns what it sent. */
    suspend fun importFromApp(activity: Context): String = ProviderEventsManager.create(activity)
        .importCredentials(activity, ImportCredentialsRequest(TYPES, emptySet()))
        .response.responseJson

    /** Keeps only the credential types the importing app asked for, dropping items left empty. */
    fun onlyTypes(header: JSONObject, wanted: Set<String>): JSONObject {
        val accounts = header.getJSONArray("accounts")
        for (a in 0 until accounts.length()) {
            val account = accounts.getJSONObject(a)
            val items = account.getJSONArray("items")
            val kept = JSONArray()
            for (i in 0 until items.length()) {
                val item = items.getJSONObject(i)
                val credentials = item.getJSONArray("credentials")
                val left = JSONArray()
                for (c in 0 until credentials.length()) {
                    val credential = credentials.getJSONObject(c)
                    if (credential.optString("type") in wanted) left.put(credential)
                }
                if (left.length() > 0) kept.put(item.put("credentials", left))
            }
            account.put("items", kept)
        }
        return header
    }
}
