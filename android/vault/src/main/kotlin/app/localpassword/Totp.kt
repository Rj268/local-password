package app.localpassword

import java.nio.ByteBuffer
import java.util.Locale
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

data class TotpConfig(val secret: ByteArray, val algorithm: String = "SHA1", val digits: Int = 6, val period: Int = 30)

/**
 * Time-based one-time codes (RFC 6238). The setup key lives in the entry's "totp"
 * extra as a base32 key or an otpauth:// link. Matches totp.py on the computer.
 */
object Totp {
    const val KEY = "totp"
    const val MAX_LENGTH = 500

    // 80 bits, the shortest key in common use.
    private const val MIN_SECRET_BYTES = 10
    private val MACS = mapOf("SHA1" to "HmacSHA1", "SHA256" to "HmacSHA256", "SHA512" to "HmacSHA512")
    private const val BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"

    private fun invalid() = VaultException(
        VaultText.text("That two-factor key was not recognized. Paste the setup key or the otpauth:// link the site shows.")
    )

    private fun compact(text: String): String = text.filterNot { it.isWhitespace() || it == '-' }.uppercase(Locale.ROOT).trimEnd('=')

    private fun decodeSecret(text: String): ByteArray {
        val cleaned = compact(text)
        if (cleaned.isEmpty() || cleaned.length % 8 in setOf(1, 3, 6)) throw invalid()
        val out = java.io.ByteArrayOutputStream()
        var buffer = 0
        var bits = 0
        for (character in cleaned) {
            val value = BASE32.indexOf(character)
            if (value < 0) throw invalid()
            buffer = (buffer shl 5) or value
            bits += 5
            if (bits >= 8) {
                bits -= 8
                out.write((buffer shr bits) and 0xff)
                buffer = buffer and ((1 shl bits) - 1)
            }
        }
        val secret = out.toByteArray()
        if (secret.size < MIN_SECRET_BYTES) throw invalid()
        return secret
    }

    fun parse(text: String): TotpConfig {
        val value = text.trim()
        if (value.isEmpty() || value.characters > MAX_LENGTH) throw invalid()
        if (!value.lowercase(Locale.ROOT).startsWith("otpauth:")) return TotpConfig(decodeSecret(value))
        if (!value.lowercase(Locale.ROOT).startsWith("otpauth://")) throw invalid()
        val rest = value.substring("otpauth://".length).substringBefore('#')
        if (!rest.takeWhile { it != '/' && it != '?' }.equals("totp", ignoreCase = true)) throw invalid()
        val query = rest.substringAfter('?', "").split('&').mapNotNull { pair ->
            val key = pair.substringBefore('=').lowercase(Locale.ROOT)
            val raw = pair.substringAfter('=', "")
            if (raw.isEmpty()) null else key to WebsiteCodes.unescaped(raw.replace('+', ' '))
        }.toMap()
        val algorithm = query["algorithm"]?.uppercase(Locale.ROOT) ?: "SHA1"
        if (algorithm !in MACS) throw invalid()
        val digits = (query["digits"] ?: "6").toIntOrNull() ?: throw invalid()
        val period = (query["period"] ?: "30").toIntOrNull() ?: throw invalid()
        if (digits !in 6..8 || period !in 1..300) throw invalid()
        return TotpConfig(decodeSecret(query["secret"].orEmpty()), algorithm, digits, period)
    }

    /** The stored form: empty, a validated otpauth link, or the key in uppercase base32. */
    fun clean(text: String): String {
        val value = text.trim()
        if (value.isEmpty()) return ""
        parse(value)
        return if (value.lowercase(Locale.ROOT).startsWith("otpauth:")) value else compact(value)
    }

    /** The code for this moment and the whole seconds until it changes. */
    fun code(config: TotpConfig, epochSeconds: Long = System.currentTimeMillis() / 1000): Pair<String, Int> {
        val counter = epochSeconds / config.period
        val elapsed = (epochSeconds % config.period).toInt()
        val mac = Mac.getInstance(MACS.getValue(config.algorithm))
        mac.init(SecretKeySpec(config.secret, MACS.getValue(config.algorithm)))
        val digest = mac.doFinal(ByteBuffer.allocate(8).putLong(counter).array())
        val offset = digest.last().toInt() and 0x0f
        val number = ByteBuffer.wrap(digest, offset, 4).int and 0x7fffffff
        var modulus = 1
        repeat(config.digits) { modulus *= 10 }
        return (number % modulus).toString().padStart(config.digits, '0') to (config.period - elapsed)
    }

    fun text(item: SavedPassword): String = item.extras[KEY] as? String ?: ""

    /** The entry's one-time code settings, or null when it has none or the stored value is unusable. */
    fun of(item: SavedPassword): TotpConfig? = of(item.extras)

    fun isUsable(extras: Map<String, Any?>): Boolean = of(extras) != null

    private fun of(extras: Map<String, Any?>): TotpConfig? {
        val value = extras[KEY] as? String ?: ""
        if (value.isBlank()) return null
        return try {
            parse(value)
        } catch (_: VaultException) {
            null
        }
    }

    fun grouped(code: String): String = code.substring(0, code.length / 2) + " " + code.substring(code.length / 2)

    fun withKey(item: SavedPassword, setupKey: String): SavedPassword {
        val stored = clean(setupKey)
        val extras = item.extras.toMutableMap()
        if (stored.isEmpty()) extras.remove(KEY) else extras[KEY] = stored
        return item.copy(extras = extras)
    }

    /** Keep an imported two-factor key. One that cannot be read is kept as written, for fixing in Edit. */
    fun imported(text: String): Map<String, Any?> {
        if (text.isEmpty()) return emptyMap()
        return try {
            mapOf(KEY to clean(text))
        } catch (_: VaultException) {
            mapOf(KEY to text.takeCharacters(MAX_LENGTH))
        }
    }
}
