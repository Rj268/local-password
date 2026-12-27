package app.localpassword

import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.text.Normalizer
import java.util.Base64
import java.util.Locale

/** What a scanned QR code, tapped link or typed key holds. */
sealed interface CodeScan

/** One code to save: the stored key or link, and whose it is. */
data class CodeSetup(val stored: String, val issuer: String = "", val account: String = "") : CodeScan {
    val title: String get() = issuer.ifEmpty { account }
}

/** One of the QR codes Google Authenticator shows; a big export is split over several. */
data class CodeExport(val setups: List<CodeSetup>, val skipped: Int = 0, val batchId: Long = 0, val index: Int = 0, val size: Int = 1) :
    CodeScan

/** Where one brought-in code goes: into a saved login, into a new one, or nowhere because it is there already. */
data class CodePlacement(val setup: CodeSetup, val name: String, val isNew: Boolean = false, val already: Boolean = false)

/** The parts of a split export scanned so far. */
data class ExportProgress(val parts: Map<Int, CodeExport> = emptyMap()) {
    private val first get() = parts.values.firstOrNull()
    val size: Int get() = first?.size ?: 0
    val complete: Boolean get() = parts.isNotEmpty() && parts.size >= size
    val missing: Int get() = (size - parts.size).coerceAtLeast(0)
    val setups: List<CodeSetup> get() = parts.toSortedMap().values.flatMap { it.setups }
    val skipped: Int get() = parts.values.sumOf { it.skipped }

    /** With one more part; one from another export starts again with that export. */
    fun plus(part: CodeExport): ExportProgress {
        val same = first?.let { it.batchId == part.batchId && it.size == part.size } ?: true
        return ExportProgress(if (same) parts + (part.index to part) else mapOf(part.index to part))
    }
}

/**
 * Setting up website codes (two-factor sign-in) from a QR code or link. No I/O. Matches
 * website_codes.py on the computer; code_vectors.json pins the cases. docs/WEBSITE_CODES.md
 * describes the QR codes Google Authenticator shows to move its codes.
 */
object WebsiteCodes {
    private const val LINK_PREFIX = "otpauth://"
    private const val EXPORT_PREFIX = "otpauth-migration://"
    private val LINK_START = Regex("$LINK_PREFIX|$EXPORT_PREFIX", RegexOption.IGNORE_CASE)
    private const val MAX_SCAN_LENGTH = 8000
    private const val MAX_EXPORT_CODES = 200
    private const val MAX_NAME_LENGTH = 80
    private const val MAX_USERNAME_LENGTH = 200
    private val ALGORITHMS = mapOf(0L to "SHA1", 1L to "SHA1", 2L to "SHA256", 3L to "SHA512")
    private val DIGITS = mapOf(0L to 6, 1L to 6, 2L to 8)
    private const val BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"

    /** Parts of a host name that say nothing about whose site it is. */
    private val PLAIN_LABELS = setOf("www", "accounts", "account", "login", "auth", "signin", "app", "my", "id", "co", "com", "org", "net")

    /** True for a link this app offers to open from other apps. */
    fun isSetupLink(text: String): Boolean = text.trim().lowercase(Locale.ROOT).let {
        it.startsWith(LINK_PREFIX) || it.startsWith(EXPORT_PREFIX)
    }

    /**
     * The set-up link in text shared from another app, such as a QR scanner, or null. Text that
     * is only a link is taken as scanned, spaces and all; among other words it ends at a space.
     */
    fun linkIn(text: String): String? {
        if (text.length > MAX_SCAN_LENGTH) return null
        val start = LINK_START.find(text)?.range?.first ?: return null
        val link = text.substring(start).lineSequence().first().trim()
        return if (text.substring(0, start).isBlank()) link else link.split(Regex("\\s")).first()
    }

    private fun notACode() = VaultException(
        VaultText.text("That QR code is not for two-factor sign-in. Scan the one the site shows when you turn it on.")
    )

    private fun damagedExport() = VaultException(
        VaultText.text("That Google Authenticator QR code could not be read. Show it again there and scan it once more.")
    )

    private fun cut(text: String, limit: Int): String =
        if (text.codePointCount(0, text.length) <= limit) text else text.substring(0, text.offsetByCodePoints(0, limit))

    /** Text from a QR code made safe to show and save: one line, no control characters, cut to fit. */
    private fun oneLine(text: String, limit: Int): String {
        val kept = StringBuilder()
        text.codePoints().forEach { point ->
            when (Character.getType(point).toByte()) {
                Character.CONTROL, Character.FORMAT, Character.LINE_SEPARATOR, Character.PARAGRAPH_SEPARATOR,
                Character.SPACE_SEPARATOR -> kept.append(' ')

                else -> kept.appendCodePoint(point)
            }
        }
        return cut(kept.split(' ').filter { it.isNotEmpty() }.joinToString(" "), limit).trimEnd()
    }

    /**
     * Percent escapes only: a plus sign stays, a broken escape is kept as written, and
     * bytes that are not UTF-8 become the replacement character.
     */
    internal fun unescaped(text: String): String {
        if ('%' !in text) return text
        val out = ByteArrayOutputStream()
        var at = 0
        while (at < text.length) {
            val value = if (text[at] == '%' && at + 2 < text.length) text.substring(at + 1, at + 3).toIntOrNull(16) else null
            if (value != null && text[at + 1] != '+' && text[at + 1] != '-') {
                out.write(value)
                at += 3
            } else {
                val point = text.codePointAt(at)
                out.write(String(Character.toChars(point)).toByteArray(Charsets.UTF_8))
                at += Character.charCount(point)
            }
        }
        return out.toByteArray().toString(Charsets.UTF_8)
    }

    private fun escaped(text: String, safe: String = ""): String = buildString {
        for (byte in text.toByteArray(Charsets.UTF_8)) {
            val character = (byte.toInt() and 0xff).toChar()
            if (character in 'a'..'z' || character in 'A'..'Z' || character in '0'..'9' || character in "_.-~$safe") {
                append(character)
            } else {
                append('%').append("%02X".format(Locale.ROOT, byte.toInt() and 0xff))
            }
        }
    }

    /** What a scanned QR code, tapped link or typed key sets up. Throws VaultException with words for the user. */
    fun read(text: String): CodeScan {
        val value = text.trim()
        val lowered = value.lowercase(Locale.ROOT)
        if (value.isEmpty() || value.length > MAX_SCAN_LENGTH) throw notACode()
        if (lowered.startsWith(EXPORT_PREFIX)) return readExport(value)
        if (!lowered.startsWith(LINK_PREFIX)) {
            if (':' in value) throw notACode()
            return CodeSetup(Totp.clean(value))
        }
        if (lowered.startsWith(LINK_PREFIX + "hotp")) {
            throw VaultException(VaultText.text("This site uses counter-based codes, which Local Password does not support."))
        }
        return labelled(Totp.clean(value))
    }

    /**
     * The code to add among the texts of a picture's QR codes. A picture may hold other codes,
     * but only a link says what it is for. Throws VaultException when none is for two-factor sign-in.
     */
    fun pick(texts: List<String>): CodeScan {
        var problem: VaultException? = null
        for (text in texts.filter { "://" in it }) {
            try {
                return read(text)
            } catch (exc: VaultException) {
                problem = problem ?: exc
            }
        }
        throw problem ?: notACode()
    }

    /** The names in an otpauth link that [Totp.clean] has accepted. */
    private fun labelled(link: String): CodeSetup {
        val rest = link.substring(LINK_PREFIX.length).substringBefore('#')
        val label = unescaped(rest.substringBefore('?').substringAfter('/', ""))
        val named = if (':' in label) label.substringBefore(':') else ""
        val account = if (':' in label) label.substringAfter(':') else label
        var issuer = ""
        for (pair in rest.substringAfter('?', "").split('&')) {
            val value = pair.substringAfter('=', "")
            if (pair.substringBefore('=').lowercase(Locale.ROOT) == "issuer" && value.isNotEmpty()) {
                issuer = unescaped(value.replace('+', ' '))
            }
        }
        return CodeSetup(link, oneLine(issuer.ifBlank { named }, MAX_NAME_LENGTH), oneLine(account, MAX_USERNAME_LENGTH))
    }

    private fun base32(secret: ByteArray): String = buildString {
        var buffer = 0
        var bits = 0
        for (byte in secret) {
            buffer = (buffer shl 8) or (byte.toInt() and 0xff)
            bits += 8
            while (bits >= 5) {
                bits -= 5
                append(BASE32[(buffer shr bits) and 31])
            }
            buffer = buffer and ((1 shl bits) - 1)
        }
        if (bits > 0) append(BASE32[(buffer shl (5 - bits)) and 31])
    }

    /** An otpauth link for a key, shortened to fit by leaving out names. */
    fun makeLink(secret: ByteArray, issuer: String, account: String, algorithm: String = "SHA1", digits: Int = 6): String {
        var options = "secret=${base32(secret)}"
        if (algorithm != "SHA1") options += "&algorithm=$algorithm"
        if (digits != 6) options += "&digits=$digits"
        var label = escaped(account, safe = "@")
        var full = options
        if (issuer.isNotEmpty()) {
            label = "${escaped(issuer)}:$label"
            full += "&issuer=${escaped(issuer)}"
        }
        val link = "otpauth://totp/$label?$full"
        return if (link.length <= Totp.MAX_LENGTH) link else "otpauth://totp/?$options"
    }

    // Google Authenticator's export: protobuf messages in base64.

    private class Malformed : Exception()

    private class Field(val number: Long, val value: Long, val bytes: ByteArray?) {
        fun small(): Long = if (bytes == null) value else throw Malformed()
        fun raw(): ByteArray = bytes ?: throw Malformed()
        fun text(): String = try {
            Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(raw())).toString()
        } catch (_: CharacterCodingException) {
            throw Malformed()
        }
    }

    /** The whole numbers and byte strings of one message. */
    private fun fields(data: ByteArray): List<Field> {
        val found = mutableListOf<Field>()
        var at = 0
        fun varint(): Long {
            var value = 0L
            var shift = 0
            while (true) {
                if (at >= data.size || shift > 63) throw Malformed()
                val byte = data[at++].toInt()
                value = value or ((byte and 0x7f).toLong() shl shift)
                if (byte and 0x80 == 0) return value
                shift += 7
            }
        }
        while (at < data.size) {
            val tag = varint()
            val kind = (tag and 7).toInt()
            if (kind == 0) {
                found.add(Field(tag ushr 3, varint(), null))
                continue
            }
            val length = when (kind) {
                1 -> 8L
                2 -> varint()
                5 -> 4L
                else -> throw Malformed()
            }
            if (length < 0 || length > data.size - at) throw Malformed()
            if (kind == 2) found.add(Field(tag ushr 3, 0, data.copyOfRange(at, at + length.toInt())))
            at += length.toInt()
        }
        return found
    }

    /** One code, or null for a kind Local Password cannot show (counter-based, or MD5). */
    private fun exported(row: ByteArray): CodeSetup? {
        var secret = ByteArray(0)
        var name = ""
        var issuer = ""
        var algorithm = 0L
        var digits = 0L
        var kind = 0L
        for (field in fields(row)) {
            when (field.number) {
                1L -> secret = field.raw()
                2L -> name = field.text()
                3L -> issuer = field.text()
                4L -> algorithm = field.small()
                5L -> digits = field.small()
                6L -> kind = field.small()
            }
        }
        val algorithmName = ALGORITHMS[algorithm]
        val digitCount = DIGITS[digits]
        if ((kind != 0L && kind != 2L) || algorithmName == null || digitCount == null) return null
        if (':' in name) {
            val named = name.substringBefore(':')
            if (issuer.isEmpty() || named.trim().equals(issuer.trim(), ignoreCase = true)) {
                name = name.substringAfter(':')
                issuer = issuer.ifEmpty { named }
            }
        }
        issuer = oneLine(issuer, MAX_NAME_LENGTH)
        name = oneLine(name, MAX_USERNAME_LENGTH)
        val link = makeLink(secret, issuer, name, algorithmName, digitCount)
        return try {
            Totp.parse(link)
            CodeSetup(link, issuer, name)
        } catch (_: VaultException) {
            null
        }
    }

    /** The codes in one Google Authenticator export QR code. */
    private fun readExport(link: String): CodeExport {
        val query = link.substringBefore('#').substringAfter('?', "")
        val data = query.split('&').lastOrNull { it.substringBefore('=').lowercase(Locale.ROOT) == "data" }
            ?.substringAfter('=', "").orEmpty()
        // Some readers leave the base64 as it is, with + for itself rather than for a space.
        val text = unescaped(data).replace(' ', '+').replace('-', '+').replace('_', '/').trimEnd('=')
        val setups = mutableListOf<CodeSetup>()
        var skipped = 0
        var batchId = 0L
        var index = 0L
        var size = 1L
        try {
            if (text.isEmpty()) throw Malformed()
            for (field in fields(Base64.getDecoder().decode(text))) {
                when (field.number) {
                    1L -> exported(field.raw())?.let(setups::add) ?: run { skipped += 1 }
                    3L -> size = field.small()
                    4L -> index = field.small()
                    5L -> batchId = field.small()
                }
            }
        } catch (_: Malformed) {
            throw damagedExport()
        } catch (_: IllegalArgumentException) {
            throw damagedExport()
        }
        size = size.coerceAtLeast(1)
        if ((setups.isEmpty() && skipped == 0) || setups.size > MAX_EXPORT_CODES || size > 100 || index !in 0 until size) {
            throw damagedExport()
        }
        return CodeExport(setups, skipped, batchId, index.toInt(), size.toInt())
    }

    // Which login a code belongs to.

    /** Letters and digits only, in lower case: "Git Hub" and "github" are one name. */
    private fun squeezed(text: String): String = buildString {
        Normalizer.normalize(text, Normalizer.Form.NFKC).lowercase(Locale.ROOT).codePoints().forEach {
            if (Character.isLetterOrDigit(it)) appendCodePoint(it)
        }
    }

    /** The telling parts of a web address: {"example"} for www.example.com/login. */
    private fun hostLabels(text: String): Set<String> {
        val value = text.trim().lowercase(Locale.ROOT)
        if (value.isEmpty() || value.any { it.isWhitespace() }) return emptySet()
        val host = value.substringAfter("://").takeWhile { it != '/' && it != '?' && it != '#' }
            .substringAfterLast('@').substringBefore(':').trim('.')
        val labels = host.split('.')
        if (labels.size < 2 || (labels.last().isNotEmpty() && labels.last().all { it.isDigit() })) return emptySet()
        return labels.dropLast(1).map(::squeezed).toSet() - PLAIN_LABELS - ""
    }

    /** How surely this login is for the code's site: 2 the same, 1 a longer name that starts with it, 0 no. */
    private fun siteStrength(item: SavedPassword, setup: CodeSetup): Int {
        val issuer = squeezed(setup.issuer)
        if (issuer.isEmpty()) return 0
        val wanted = hostLabels(setup.issuer) + issuer
        if (squeezed(item.name) in wanted || hostLabels(item.url).any { it in wanted } || hostLabels(item.name).any { it in wanted }) {
            return 2
        }
        val words = item.name.split(Regex("\\s+")).filter { it.isNotEmpty() }
        return if ((1 until words.size).any { squeezed(words.take(it).joinToString(" ")) == issuer }) 1 else 0
    }

    private fun sameAccount(item: SavedPassword, setup: CodeSetup): Boolean =
        setup.account.isNotBlank() && item.username.trim().equals(setup.account.trim(), ignoreCase = true)

    private fun canHold(item: SavedPassword): Boolean = !item.archived && !RecoveryWords.isRecoveryWords(item)

    /** Every login a code can go into, the likeliest first and the rest by name. */
    fun loginsFor(items: List<SavedPassword>, setup: CodeSetup): List<SavedPassword> = items.filter(::canHold).sortedWith(
        compareByDescending<SavedPassword> { siteStrength(it, setup) }
            .thenBy { siteStrength(it, setup) == 0 || !sameAccount(it, setup) }
            .thenBy { Vault.nameKey(it.name) }
    )

    /** The one login this code is most likely for, or null when there is none or it is a toss-up. */
    fun suggested(items: List<SavedPassword>, setup: CodeSetup): SavedPassword? {
        val ranked = items.filter(::canHold).mapNotNull { item ->
            val strength = siteStrength(item, setup)
            if (strength == 0) null else (if (sameAccount(item, setup)) 10 + strength else strength) to item
        }
        val best = ranked.maxOfOrNull { it.first } ?: return null
        return ranked.filter { it.first == best }.singleOrNull()?.second
    }

    fun newLoginName(items: List<SavedPassword>, setup: CodeSetup): String {
        val base = Vault.cleanName(cut(setup.title.ifEmpty { VaultText.text("Website code") }, MAX_NAME_LENGTH))
        val keys = items.map { Vault.nameKey(it.name) }.toSet()
        return if (Vault.nameKey(base) !in keys) base else Vault.numberedName(base, keys)
    }

    /**
     * Items with the code saved in the login called [name], or in a new login; and that login's name.
     * The changed or new login comes first, as edits do.
     */
    fun withCode(items: List<SavedPassword>, setup: CodeSetup, name: String?, now: String): Pair<List<SavedPassword>, String> {
        val stored = Totp.clean(setup.stored)
        if (name == null) {
            val entry = SavedPassword(
                newLoginName(items, setup),
                "",
                username = setup.account,
                created = now,
                modified = now,
                extras = mapOf(Totp.KEY to stored)
            )
            return listOf(entry) + items to entry.name
        }
        val existing = items.firstOrNull { it.name == name } ?: throw VaultException(VaultText.text("That login is gone."))
        val changed = existing.copy(extras = existing.extras + (Totp.KEY to stored), modified = now)
        return listOf(changed) + items.filter { it !== existing } to existing.name
    }

    private fun sameConfig(left: TotpConfig, right: TotpConfig): Boolean = left.secret.contentEquals(right.secret) &&
        left.algorithm == right.algorithm && left.digits == right.digits && left.period == right.period

    /**
     * Where each brought-in code goes, without asking about each one. A code joins a login only
     * when it is clearly the one: the same site, the same or no user name, and no code yet.
     * Anything less sure becomes a new login, so no saved code is ever replaced.
     */
    fun placeAll(items: List<SavedPassword>, setups: List<CodeSetup>): List<CodePlacement> {
        val placed = mutableListOf<CodePlacement>()
        val names = items.toMutableList()
        val filled = mutableSetOf<String>()
        val seen = mutableListOf<TotpConfig>()
        for (setup in setups) {
            val config = Totp.parse(setup.stored)
            val saved = items.firstOrNull { item -> Totp.of(item)?.let { sameConfig(it, config) } == true }
            if (saved != null) {
                placed.add(CodePlacement(setup, saved.name, already = true))
                continue
            }
            if (seen.any { sameConfig(it, config) }) continue
            seen.add(config)
            val free = items.filter {
                it.name !in filled && it.extras[Totp.KEY] !is String &&
                    (it.username.isBlank() || setup.account.isEmpty() || sameAccount(it, setup))
            }
            val match = suggested(free, setup)
            if (match != null) {
                filled.add(match.name)
                placed.add(CodePlacement(setup, match.name))
                continue
            }
            val name = newLoginName(names, setup)
            names.add(SavedPassword(name, ""))
            placed.add(CodePlacement(setup, name, isNew = true))
        }
        return placed
    }

    /** Items with every code from [placeAll] saved. */
    fun withPlaced(items: List<SavedPassword>, placed: List<CodePlacement>, now: String): List<SavedPassword> =
        placed.filterNot { it.already }.fold(items) { result, place ->
            withCode(result, place.setup, if (place.isNew) null else place.name, now).first
        }

    /** The logins the Codes view lists: not archived, with a code this version can show, by name. */
    fun codeLogins(items: List<SavedPassword>): List<SavedPassword> =
        items.filter { !it.archived && Totp.of(it) != null }.sortedWith(compareBy({ Vault.nameKey(it.name) }, { it.name }))
}
