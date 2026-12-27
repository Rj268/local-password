package app.localpassword

import java.security.KeyFactory
import java.security.MessageDigest
import java.security.interfaces.ECPrivateKey
import java.security.spec.PKCS8EncodedKeySpec
import java.time.Instant
import java.util.Base64
import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener

/**
 * Logins and passkeys in the FIDO Credential Exchange Format (CXF), version 1.
 *
 * Android hands this JSON from one password manager to another on the phone. The
 * reference is credential_exchange.py; the rules are in docs/CREDENTIAL_EXCHANGE.md and
 * credential_exchange_vectors.json holds the cases all three apps check.
 */
object CredentialExchange {
    const val FORMAT_MAJOR = 1
    const val FORMAT_MINOR = 0
    const val EXPORTER_RP_ID = "localpassword.org"
    const val EXPORTER_NAME = "Local Password"
    const val MAX_ITEMS = 5000
    const val MAX_JSON_BYTES = 32 * 1024 * 1024
    private const val MAX_DEPTH = 64
    private const val FUTURE_SLACK_SECONDS = 24L * 60 * 60

    const val SKIP_NO_PASSWORD = "no_password"
    const val SKIP_MULTILINE_PASSWORD = "multiline_password"
    const val SKIP_INVALID_FIELD = "invalid_field"
    const val SKIP_NOTHING_TO_KEEP = "nothing_to_keep"

    data class SkippedItem(val title: String, val reason: String, val detail: String = "")

    data class Import(
        val items: List<SavedPassword>,
        val skipped: List<SkippedItem> = emptyList(),
        val renamed: List<Pair<String, String>> = emptyList(),
        /** Credential type (such as "credit-card") to how many were not kept, sorted by type. */
        val notKept: Map<String, Int> = emptyMap()
    )

    /** Why a transfer can't be read at all: [kind] is "version", "too_many", "too_large" or "unreadable". */
    class ExchangeException(val kind: String, message: String) : Exception(message)

    fun b64url(data: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(data)

    private val B64URL = Regex("^[A-Za-z0-9_-]+=*$")

    private fun fromB64url(text: String): ByteArray {
        if (text.isEmpty() || !B64URL.matches(text)) throw IllegalArgumentException("not base64url")
        return Base64.getUrlDecoder().decode(text.trimEnd('='))
    }

    private fun iso(seconds: Long): String = Instant.ofEpochSecond(seconds).toString()

    private fun seconds(stamp: String): Long? = try {
        val text = stamp.trim()
        if (!Regex("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$").matches(text)) null else Instant.parse(text).epochSecond
    } catch (_: Exception) {
        null
    }

    private fun itemTime(value: Any?, now: String): String {
        val limit = seconds(now) ?: return now
        val number = when (value) {
            is Int -> value.toLong()
            is Long -> value
            else -> return now
        }
        if (number < 0 || number > limit + FUTURE_SLACK_SECONDS) return now
        return iso(number)
    }

    // ------------------------------------------------------------ export

    private fun field(value: String, type: String) = JSONObject().put("fieldType", type).put("value", value)

    private fun exportItem(item: SavedPassword): JSONObject {
        val credentials = JSONArray()
        if (item.username.isNotEmpty() || item.password.isNotEmpty()) {
            val basic = JSONObject().put("type", "basic-auth")
            if (item.username.isNotEmpty()) basic.put("username", field(item.username, "string"))
            if (item.password.isNotEmpty()) basic.put("password", field(item.password, "concealed-string"))
            credentials.put(basic)
        }
        val code = try {
            Totp.text(item).takeIf { it.isNotBlank() }?.let { Totp.parse(it) }
        } catch (_: Exception) {
            null
        }
        if (code != null) {
            credentials.put(
                JSONObject()
                    .put("type", "totp")
                    .put("secret", base32(code.secret))
                    .put("period", code.period)
                    .put("digits", code.digits)
                    .put("algorithm", code.algorithm.lowercase(Locale.ROOT))
            )
        }
        if (item.notes.isNotEmpty()) credentials.put(JSONObject().put("type", "note").put("content", field(item.notes, "string")))
        for (passkey in Passkeys.passkeysOf(item.extras)) {
            credentials.put(
                JSONObject()
                    .put("type", "passkey")
                    .put("credentialId", passkey.getString("credential_id"))
                    .put("rpId", passkey.getString("rp_id"))
                    .put("username", passkey.optString("user_name", ""))
                    .put("userDisplayName", passkey.optString("user_display_name", ""))
                    .put("userHandle", passkey.optString("user_handle", ""))
                    .put("key", passkey.getString("private_key"))
            )
        }
        val digest = MessageDigest.getInstance("SHA-256").digest(item.name.toByteArray(Charsets.UTF_8))
        val out = JSONObject()
            .put("id", b64url(digest.copyOf(16)))
            .put("title", item.name)
            .put("credentials", credentials)
        seconds(item.created)?.let { out.put("creationAt", it) }
        seconds(item.modified)?.let { out.put("modifiedAt", it) }
        if (item.favorite) out.put("favorite", true)
        if (item.url.isNotEmpty()) out.put("scope", JSONObject().put("urls", JSONArray().put(item.url)).put("androidApps", JSONArray()))
        if (item.category.isNotEmpty()) out.put("tags", JSONArray().put(item.category))
        return out
    }

    /** Every entry, archived ones too, as one CXF account. Password history is not part of CXF. */
    fun exportHeader(items: List<SavedPassword>, accountId: ByteArray, now: String = Vault.utcNow()): JSONObject {
        val account = JSONObject()
            .put("id", b64url(accountId))
            .put("username", "")
            .put("email", "")
            .put("collections", JSONArray())
            .put("items", JSONArray(items.map { exportItem(it) }))
        return JSONObject()
            .put("version", JSONObject().put("major", FORMAT_MAJOR).put("minor", FORMAT_MINOR))
            .put("exporterRpId", EXPORTER_RP_ID)
            .put("exporterDisplayName", EXPORTER_NAME)
            .put("timestamp", seconds(now) ?: 0L)
            .put("accounts", JSONArray().put(account))
    }

    private fun base32(data: ByteArray): String {
        val alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
        val out = StringBuilder()
        var buffer = 0
        var bits = 0
        for (byte in data) {
            buffer = (buffer shl 8) or (byte.toInt() and 0xff)
            bits += 8
            while (bits >= 5) {
                bits -= 5
                out.append(alphabet[(buffer shr bits) and 31])
            }
            buffer = buffer and ((1 shl bits) - 1)
        }
        if (bits > 0) out.append(alphabet[(buffer shl (5 - bits)) and 31])
        return out.toString()
    }

    // ------------------------------------------------------------ import

    private fun unreadable() = ExchangeException("unreadable", VaultText.text("Those logins could not be read. Try the transfer again."))

    private fun text(value: Any?): String = value as? String ?: ""

    private fun words(value: String): String = value.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")

    private fun objects(value: Any?): List<JSONObject> =
        (value as? JSONArray)?.let { array -> (0 until array.length()).mapNotNull { array.opt(it) as? JSONObject } } ?: emptyList()

    private fun strings(value: Any?): List<String> =
        (value as? JSONArray)?.let { array -> (0 until array.length()).mapNotNull { array.opt(it) as? String } } ?: emptyList()

    private fun fieldValue(credential: JSONObject, key: String): String = text((credential.opt(key) as? JSONObject)?.opt("value"))

    private fun storedTotp(credential: JSONObject): String {
        val secret = text(credential.opt("secret")).trim().uppercase(Locale.ROOT).trimEnd('=')
        val algorithm = text(credential.opt("algorithm")).uppercase(Locale.ROOT).ifEmpty { "SHA1" }
        val digits = if (credential.has("digits")) credential.opt("digits") as? Int ?: return "" else 6
        val period = if (credential.has("period")) credential.opt("period") as? Int ?: return "" else 30
        val value = if (algorithm == "SHA1" && digits == 6 && period == 30) {
            secret
        } else {
            "otpauth://totp/?secret=$secret&algorithm=$algorithm&digits=$digits&period=$period"
        }
        return try {
            Totp.clean(value)
        } catch (_: Exception) {
            ""
        }
    }

    private fun isP256(key: String): Boolean = try {
        val parsed = KeyFactory.getInstance("EC").generatePrivate(PKCS8EncodedKeySpec(fromB64url(key))) as ECPrivateKey
        parsed.params.curve.field.fieldSize == 256 && parsed.params.order == P256_ORDER
    } catch (_: Exception) {
        false
    }

    private val P256_ORDER = java.math.BigInteger("FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551", 16)

    private fun storedPasskey(credential: JSONObject, created: String): JSONObject? {
        val credentialId: String
        val userHandle: String
        val key: String
        try {
            credentialId = b64url(fromB64url(text(credential.opt("credentialId"))))
            userHandle = b64url(fromB64url(text(credential.opt("userHandle"))))
            key = b64url(fromB64url(text(credential.opt("key"))))
        } catch (_: Exception) {
            return null
        }
        val rpId = text(credential.opt("rpId")).trim().lowercase(Locale.ROOT)
        val passkey = JSONObject()
            .put("credential_id", credentialId)
            .put("rp_id", rpId)
            .put("rp_name", rpId)
            .put("user_handle", userHandle)
            .put("user_name", words(text(credential.opt("username"))))
            .put("user_display_name", words(text(credential.opt("userDisplayName"))))
            .put("algorithm", Passkeys.ES256)
            .put("private_key", key)
            .put("created", created)
            .put("last_used", "")
        if (!Passkeys.isValid(passkey) || !isP256(key)) return null
        return passkey
    }

    private fun unique(label: String, used: Set<String>, renamed: MutableList<Pair<String, String>>): String {
        if (Vault.nameKey(label) !in used) return label
        var number = 2
        while (true) {
            val suffix = " ($number)"
            val fresh = Vault.cleanName(label.takeCharacters(80 - suffix.length).trimEnd() + suffix)
            if (Vault.nameKey(fresh) !in used) {
                renamed += label to fresh
                return fresh
            }
            number++
        }
    }

    /** True when [text] nests arrays and objects deeper than any real transfer does. */
    private fun tooDeep(text: String): Boolean {
        var depth = 0
        var inString = false
        var escaped = false
        for (c in text) {
            if (inString) {
                when {
                    escaped -> escaped = false
                    c == '\\' -> escaped = true
                    c == '"' -> inString = false
                }
            } else {
                when (c) {
                    '"' -> inString = true
                    '[', '{' -> if (++depth > MAX_DEPTH) return true
                    ']', '}' -> depth--
                }
            }
        }
        return false
    }

    /** Reads a CXF header (the JSON one password manager hands another) into vault entries. */
    fun read(json: String, now: String = Vault.utcNow()): Import {
        if (json.toByteArray(Charsets.UTF_8).size > MAX_JSON_BYTES) {
            throw ExchangeException("too_large", VaultText.text("That transfer is too large to import."))
        }
        if (tooDeep(json)) throw unreadable()
        val header = try {
            JSONTokener(json).nextValue() as? JSONObject ?: throw unreadable()
        } catch (exc: ExchangeException) {
            throw exc
        } catch (_: Exception) {
            throw unreadable()
        }
        val version = header.opt("version") as? JSONObject
        if (version == null || version.opt("major") != FORMAT_MAJOR) {
            throw ExchangeException(
                "version",
                VaultText.text("These logins use a newer transfer format. Update Local Password and try again.")
            )
        }
        val accounts = header.opt("accounts") as? JSONArray ?: throw unreadable()
        val rawItems = (0 until accounts.length()).flatMap { objects((accounts.opt(it) as? JSONObject)?.opt("items")) }
        if (rawItems.size > MAX_ITEMS) {
            throw ExchangeException("too_many", VaultText.text("That transfer has more than %1\$s items.", MAX_ITEMS))
        }
        val items = mutableListOf<SavedPassword>()
        val skipped = mutableListOf<SkippedItem>()
        val renamed = mutableListOf<Pair<String, String>>()
        val notKept = sortedMapOf<String, Int>()
        val used = mutableSetOf<String>()
        var unnamed = 0
        fun count(kind: String, by: Int = 1) {
            notKept[kind] = (notKept[kind] ?: 0) + by
        }
        for (raw in rawItems) {
            val title = words(text(raw.opt("title")))
            val credentials = objects(raw.opt("credentials"))
            val basics = credentials.filter { it.opt("type") == "basic-auth" }
            val codes = credentials.filter { it.opt("type") == "totp" }
            val notes = credentials.filter { it.opt("type") == "note" }
            val keys = credentials.filter { it.opt("type") == "passkey" }
            for (credential in credentials) {
                val kind = text(credential.opt("type")).ifEmpty { "unknown" }
                if (kind !in setOf("basic-auth", "totp", "note", "passkey")) count(kind)
            }
            if (basics.size > 1) count("basic-auth", basics.size - 1)
            if (codes.size > 1) count("totp", codes.size - 1)
            val created = itemTime(raw.opt("creationAt"), now)
            val modified = itemTime(raw.opt("modifiedAt"), now)
            val savedKeys = mutableListOf<JSONObject>()
            for (credential in keys) {
                val passkey = storedPasskey(credential, created)
                if (passkey == null || savedKeys.size >= Passkeys.MAX_PASSKEYS) {
                    count("passkey")
                } else if (savedKeys.none { it.getString("credential_id") == passkey.getString("credential_id") }) {
                    savedKeys += passkey
                }
            }
            val password = basics.firstOrNull()?.let { fieldValue(it, "password") }.orEmpty()
            if (password.isEmpty() && savedKeys.isEmpty() && codes.take(1).all { storedTotp(it).isEmpty() }) {
                val reason = if (basics.isNotEmpty() || keys.isNotEmpty()) SKIP_NO_PASSWORD else SKIP_NOTHING_TO_KEEP
                skipped += SkippedItem(title, reason)
                continue
            }
            if ('\n' in password || '\r' in password) {
                skipped += SkippedItem(title, SKIP_MULTILINE_PASSWORD)
                continue
            }
            val urls = strings((raw.opt("scope") as? JSONObject)?.opt("urls")).filter { it.isNotBlank() }
            val url = urls.firstOrNull() ?: savedKeys.firstOrNull()?.let { "https://" + it.getString("rp_id") }.orEmpty()
            var username = basics.firstOrNull()?.let { fieldValue(it, "username") }.orEmpty()
            if (username.isEmpty() && savedKeys.isNotEmpty()) username = savedKeys[0].getString("user_name")
            val tags = strings(raw.opt("tags")).filter { it.isNotBlank() }
            val extras = linkedMapOf<String, Any?>()
            if (codes.isNotEmpty()) {
                val code = storedTotp(codes[0])
                if (code.isNotEmpty()) extras[Totp.KEY] = code else count("totp")
            }
            if (savedKeys.isNotEmpty()) extras[Passkeys.PASSKEYS_KEY] = JSONArray(savedKeys)
            val label = try {
                Vault.cleanName(title)
            } catch (_: VaultException) {
                val fromUrl = try {
                    if (url.isNotEmpty()) Vault.cleanName(url) else ""
                } catch (_: VaultException) {
                    ""
                }
                fromUrl.ifEmpty {
                    unnamed++
                    Vault.cleanName(VaultText.text("Imported %1\$s", unnamed))
                }
            }
            val entry = try {
                SavedPassword(
                    name = label,
                    password = password,
                    username = Vault.cleanUsername(username),
                    url = Vault.cleanUrl(url),
                    notes = Vault.cleanNotes(notes.map { fieldValue(it, "content") }.filter { it.isNotBlank() }.joinToString("\n\n")),
                    category = tags.firstOrNull()?.let { Vault.cleanCategory(it) }.orEmpty(),
                    favorite = raw.opt("favorite") == true,
                    created = created,
                    modified = modified,
                    extras = extras
                )
            } catch (exc: VaultException) {
                skipped += SkippedItem(title, SKIP_INVALID_FIELD, exc.message.orEmpty())
                continue
            }
            val named = entry.copy(name = unique(entry.name, used, renamed))
            used += Vault.nameKey(named.name)
            items += named
        }
        return Import(items, skipped, renamed, notKept)
    }
}
