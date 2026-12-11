package app.localpassword

import org.json.JSONArray
import org.json.JSONObject

/**
 * Passkeys saved with a login: how they are stored, checked and merged. These are the
 * same rules as passkeys.py on the computer, checked against the same cases in
 * passkey_format_vectors.json (see docs/PASSKEYS.md).
 *
 * A login keeps its passkeys in a "passkeys" list and the ones the user deleted in
 * "passkeys_deleted", so a deletion made on one device wins over a copy that still has
 * the passkey on another. Older versions keep both lists untouched as extras. A login may
 * have an empty password when it has at least one passkey; a vault or sync file with such
 * a login is written with a higher version number, so older versions ask to update
 * instead of reading it as damaged.
 */
object Passkeys {
    const val PASSKEYS_KEY = "passkeys"
    const val DELETED_KEY = "passkeys_deleted"
    const val ES256 = -7
    const val MAX_PASSKEYS = 50
    const val MAX_DELETED = 100
    private const val MAX_TEXT_LENGTH = 200
    private const val MAX_RP_ID_LENGTH = 253
    private const val MAX_ID_LENGTH = 1366
    private const val MAX_KEY_LENGTH = 4096
    private val BASE64URL = Regex("[A-Za-z0-9_-]+")
    private val TEXT_FIELDS = listOf("rp_name", "user_name", "user_display_name", "created", "last_used")

    private fun isBase64Url(value: Any?, limit: Int): Boolean =
        value is String && value.isNotEmpty() && value.length <= limit && BASE64URL.matches(value)

    private fun asObject(value: Any?): JSONObject? = when (value) {
        is JSONObject -> value
        is Map<*, *> -> JSONObject.wrap(value) as? JSONObject
        else -> null
    }

    private fun asArray(value: Any?): JSONArray? = when (value) {
        is JSONArray -> value
        is Collection<*> -> JSONObject.wrap(value) as? JSONArray
        else -> null
    }

    /** True for a passkey this version can list; a malformed one is ignored, not an error. */
    fun isValid(value: Any?): Boolean {
        val passkey = asObject(value) ?: return false
        if (!isBase64Url(passkey.opt("credential_id"), MAX_ID_LENGTH)) return false
        if (!isBase64Url(passkey.opt("private_key"), MAX_KEY_LENGTH)) return false
        val rpId = passkey.opt("rp_id") as? String ?: return false
        if (rpId.isEmpty() || rpId.length > MAX_RP_ID_LENGTH || rpId != rpId.lowercase()) return false
        if (rpId.any { it.isWhitespace() || it == '/' || it == ':' }) return false
        if (passkey.opt("algorithm") !is Int && passkey.opt("algorithm") !is Long) return false
        if (passkey.has("user_handle")) {
            val handle = passkey.opt("user_handle")
            if (handle != "" && !isBase64Url(handle, MAX_ID_LENGTH)) return false
        }
        for (key in TEXT_FIELDS) {
            if (!passkey.has(key)) continue
            val text = passkey.opt(key) as? String ?: return false
            if (text.codePointCount(0, text.length) > MAX_TEXT_LENGTH || '\n' in text || '\r' in text) return false
        }
        return true
    }

    /** The valid passkeys in an entry's extras, first one per credential_id. */
    fun passkeysOf(extras: Map<String, Any?>): List<JSONObject> {
        val list = asArray(extras[PASSKEYS_KEY]) ?: return emptyList()
        val found = mutableListOf<JSONObject>()
        val seen = mutableSetOf<String>()
        for (index in 0 until list.length()) {
            val passkey = asObject(list.opt(index)) ?: continue
            if (!isValid(passkey)) continue
            if (seen.add(passkey.getString("credential_id"))) found.add(passkey)
        }
        return found
    }

    fun hasPasskeys(extras: Map<String, Any?>): Boolean = passkeysOf(extras).isNotEmpty()

    /** A login with no password, only passkeys. */
    fun isPasskeyOnly(item: SavedPassword): Boolean = item.password.isEmpty() && hasPasskeys(item.extras)

    /** isPasskeyOnly for an entry as stored. */
    fun entryIsPasskeyOnly(entry: JSONObject): Boolean = entry.opt("password") == "" && hasPasskeys(extrasOf(entry))

    /** An entry's keys as a map, for the functions here. */
    fun extrasOf(entry: JSONObject): Map<String, Any?> = entry.keys().asSequence().associateWith { entry.opt(it) }

    /** credential_id to when it was deleted, from the entry's deletion records. */
    fun deletionsOf(extras: Map<String, Any?>): Map<String, String> {
        val list = asArray(extras[DELETED_KEY]) ?: return emptyMap()
        val found = linkedMapOf<String, String>()
        for (index in 0 until list.length()) {
            val row = asObject(list.opt(index)) ?: continue
            val credential = row.opt("credential_id")
            val whenDeleted = if (row.has("deleted_at")) row.opt("deleted_at") else ""
            if (isBase64Url(credential, MAX_ID_LENGTH) && whenDeleted is String) {
                credential as String
                found[credential] = maxOf(found[credential].orEmpty(), whenDeleted)
            }
        }
        return found
    }

    private fun deletionRows(deleted: Map<String, String>): JSONArray {
        val rows = JSONArray()
        deleted.entries
            .sortedWith(compareByDescending<Map.Entry<String, String>> { it.value }.thenByDescending { it.key })
            .take(MAX_DELETED)
            .forEach { rows.put(JSONObject().put("credential_id", it.key).put("deleted_at", it.value)) }
        return rows
    }

    /**
     * The passkey parts of one login merged from several versions, best version first:
     * "passkeys" and "passkeys_deleted", each present only when its list is not empty.
     * Passkeys are the union by credential_id, taken from the first version that has
     * them, with the latest last_used; a deleted credential_id is left out. The result
     * is ordered by created, then credential_id, so every device writes the same list.
     */
    fun mergeExtras(versions: List<Map<String, Any?>>): Map<String, Any?> {
        val deleted = linkedMapOf<String, String>()
        val chosen = linkedMapOf<String, JSONObject>()
        for (version in versions) {
            for ((credential, whenDeleted) in deletionsOf(version)) {
                deleted[credential] = maxOf(deleted[credential].orEmpty(), whenDeleted)
            }
            for (passkey in passkeysOf(version)) {
                val credential = passkey.getString("credential_id")
                val kept = chosen[credential]
                if (kept == null) {
                    chosen[credential] = JSONObject(passkey.toString())
                } else if (passkey.optString("last_used", "") > kept.optString("last_used", "")) {
                    kept.put("last_used", passkey.getString("last_used"))
                }
            }
        }
        val keys = chosen.filterKeys { it !in deleted }.values
            .sortedWith(compareBy<JSONObject>({ it.optString("created", "") }, { it.getString("credential_id") }))
            .take(MAX_PASSKEYS)
        val merged = linkedMapOf<String, Any?>()
        if (keys.isNotEmpty()) merged[PASSKEYS_KEY] = JSONArray(keys)
        if (deleted.isNotEmpty()) merged[DELETED_KEY] = deletionRows(deleted)
        return merged
    }

    /** extras with its passkey lists replaced by mergeExtras(versions). */
    fun withMerged(extras: Map<String, Any?>, versions: List<Map<String, Any?>>): Map<String, Any?> {
        if (versions.none { PASSKEYS_KEY in it || DELETED_KEY in it }) return extras
        return extras.filterKeys { it != PASSKEYS_KEY && it != DELETED_KEY } + mergeExtras(versions)
    }

    /** extras after the user deletes one passkey, recording the deletion. */
    fun withoutPasskey(extras: Map<String, Any?>, credentialId: String, now: String): Map<String, Any?> {
        val deleted = deletionsOf(extras).toMutableMap()
        deleted[credentialId] = maxOf(deleted[credentialId].orEmpty(), now)
        val remaining = passkeysOf(extras).filter { it.getString("credential_id") != credentialId }
        val result = LinkedHashMap(extras.filterKeys { it != PASSKEYS_KEY && it != DELETED_KEY })
        if (remaining.isNotEmpty()) result[PASSKEYS_KEY] = JSONArray(remaining)
        result[DELETED_KEY] = deletionRows(deleted)
        return result
    }
}
