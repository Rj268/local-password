package app.localpassword

import java.nio.ByteBuffer
import java.security.GeneralSecurityException
import java.security.SecureRandom
import java.text.Normalizer
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.temporal.ChronoUnit
import java.util.Locale
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import kotlin.math.roundToInt
import org.bouncycastle.crypto.generators.SCrypt
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener

/**
 * The same saved.vault file the computer app writes.
 * LPV2 is AES-GCM with a scrypt-wrapped key. The passphrase is not stored.
 */
class VaultException(message: String) : Exception(message)

data class PasswordRevision(val password: String, val replacedAt: String = "")

data class SavedPassword(
    val name: String,
    val password: String,
    val username: String = "",
    val url: String = "",
    val notes: String = "",
    val category: String = "",
    val favorite: Boolean = false,
    val archived: Boolean = false,
    val created: String = "",
    val modified: String = "",
    val lastUsed: String = "",
    val history: List<PasswordRevision> = emptyList(),
    val extras: Map<String, Any?> = emptyMap()
)

data class OpenVault(
    val items: List<SavedPassword>,
    val dek: ByteArray,
    val n: Int,
    val r: Int,
    val p: Int,
    val passphraseSalt: ByteArray,
    val recoverySalt: ByteArray,
    val passphraseWrap: ByteArray,
    val recoveryWrap: ByteArray
)

data class PasswordHealth(val weakCount: Int, val reuseCount: Int, val staleCount: Int, val attentionCount: Int, val breachedCount: Int = 0)

/** How a merge went: entries [added] (renamed ones included), [matched] by name and password, and [renamed] old to new. */
data class MergeReport(val added: Int = 0, val matched: Int = 0, val renamed: List<Pair<String, String>> = emptyList())

/** A CSV row left out of an import: its [row] number (the header is row 1), a SKIP_ [reason] and any [detail]. */
data class SkippedRow(val row: Int, val reason: String, val detail: String = "")

/** A parsed CSV file: the [items] to import, the [skipped] rows and names [renamed] because the file repeats them. */
data class CsvImport(
    val items: List<SavedPassword>,
    val skipped: List<SkippedRow> = emptyList(),
    val renamed: List<Pair<String, String>> = emptyList()
)

const val SKIP_NO_PASSWORD = "no_password"
const val SKIP_MULTILINE_PASSWORD = "multiline_password"
const val SKIP_INVALID_FIELD = "invalid_field"

object Vault {
    const val MIN_PASSPHRASE_LENGTH = 8
    const val RECOVERY_WORD_COUNT = 8
    const val MAX_PASSWORD_HISTORY = 5
    const val STALE_PASSWORD_DAYS = 180
    const val SAVED_SORT_NAME = "name"
    const val SAVED_SORT_RECENT = "recent"
    const val SAVED_SORT_CHANGED = "changed"

    /**
     * scrypt cost for new keys: 2^17, 128 MiB, from 1.37.0 (2^15 before). A vault keeps
     * its N until both its secrets are chosen again, because the recovery key is never
     * stored and both wraps share the header's N.
     */
    const val SCRYPT_N = 1 shl 17

    /** What [create] writes when this phone cannot spare [SCRYPT_N]'s memory: the N of releases before 1.37.0. */
    const val FALLBACK_SCRYPT_N = 1 shl 15

    /** Readers accept up to 2^18 (256 MiB), as every release since 1.36.0 does. */
    const val MAX_READ_SCRYPT_N = 1 shl 18

    /** Plaintext layout version written in the {"version": ...} wrapper from 1.37.0. The bare list is still read. */
    const val PLAINTEXT_VERSION = 2

    /** Written instead of 2 only when a login has a passkey and no password (docs/PASSKEYS.md). */
    const val PASSKEY_PLAINTEXT_VERSION = 3

    /** Written when a login has only a website code (docs/WEBSITE_CODES.md). */
    const val CODE_PLAINTEXT_VERSION = 4
    const val SCRYPT_R = 8
    const val SCRYPT_P = 1
    private const val WRAP_LEN = 60
    private val MAGIC_V1 = "LPV1".toByteArray(Charsets.US_ASCII)
    private val MAGIC_V2 = "LPV2".toByteArray(Charsets.US_ASCII)
    private val random = SecureRandom()

    fun requirePassphrase(passphrase: String): String {
        if (passphrase.characters < MIN_PASSPHRASE_LENGTH) {
            throw VaultException(VaultText.text("Use at least %1\$s characters for the passphrase.", MIN_PASSPHRASE_LENGTH))
        }
        return passphrase
    }

    fun normalizeRecoveryKey(recoveryKey: String): String = recoveryKey.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
        .joinToString(" ") { it.lowercase(Locale.ROOT) }

    /**
     * The byte forms of a passphrase to try at unlock, in order. Accented text can
     * arrive composed (NFC) or decomposed (NFD) depending on the keyboard. New keys
     * use NFC; older vaults used the text as typed, so both forms and the exact input
     * are tried. Matches passphrase_forms() on the computer.
     */
    fun passphraseForms(secret: String): List<String> = listOf(
        Normalizer.normalize(secret, Normalizer.Form.NFC),
        Normalizer.normalize(secret, Normalizer.Form.NFD),
        secret
    ).distinct()

    /**
     * A new vault, or new secrets for one, with scrypt cost [n]. A phone that cannot
     * spare the memory for [n] gets [FALLBACK_SCRYPT_N] instead, rather than being
     * unable to create a vault or change its passphrase at all.
     */
    fun create(passphrase: String, recoveryKey: String, items: List<SavedPassword>, n: Int = SCRYPT_N): Pair<ByteArray, OpenVault> {
        requirePassphrase(passphrase)
        val composed = Normalizer.normalize(passphrase, Normalizer.Form.NFC)
        val normalized = requireRecoveryKey(recoveryKey)
        return try {
            createWith(composed, normalized, items, n)
        } catch (_: OutOfMemoryError) {
            if (n <= FALLBACK_SCRYPT_N) throw VaultException(NOT_ENOUGH_MEMORY)
            try {
                createWith(composed, normalized, items, FALLBACK_SCRYPT_N)
            } catch (_: OutOfMemoryError) {
                throw VaultException(NOT_ENOUGH_MEMORY)
            }
        }
    }

    private fun createWith(composed: String, normalized: String, items: List<SavedPassword>, n: Int): Pair<ByteArray, OpenVault> {
        val salt = randomBytes(16)
        val recoverySalt = randomBytes(16)
        val header = headerV2(n, SCRYPT_R, SCRYPT_P, salt, recoverySalt)
        val dek = randomBytes(32)
        // scryptKey, not derive: an OutOfMemoryError reaches create, which retries at a lower N.
        val passphraseWrap = wrap(scryptKey(composed, salt, n, SCRYPT_R, SCRYPT_P), dek, header)
        val recoveryWrap = wrap(scryptKey(normalized, recoverySalt, n, SCRYPT_R, SCRYPT_P), dek, header)
        val opened = OpenVault(items, dek, n, SCRYPT_R, SCRYPT_P, salt, recoverySalt, passphraseWrap, recoveryWrap)
        return seal(opened, items) to opened.copy(items = items)
    }

    fun open(secret: String, blob: ByteArray): OpenVault {
        if (secret.length < MIN_PASSPHRASE_LENGTH) {
            throw VaultException(VaultText.text("That passphrase or recovery key did not unlock the vault."))
        }
        if (blob.startsWith(MAGIC_V2)) {
            return openV2(secret, blob)
        }
        if (blob.startsWith(MAGIC_V1)) {
            return openV1(secret, blob)
        }
        throw VaultException(VaultText.text("The vault file is damaged."))
    }

    fun itemsFromSameVault(blob: ByteArray, opened: OpenVault): List<SavedPassword>? = try {
        sameKeyBytes(blob, opened)?.let { decodeSaved(it) }
    } catch (_: VaultException) {
        null
    }

    /** Seal plaintext in the same LPV2 envelope, with the same key, as saved.vault. */
    fun sealBytes(opened: OpenVault, raw: ByteArray): ByteArray {
        if (opened.recoveryWrap.isEmpty()) {
            throw VaultException(VaultText.text("The vault is locked. Unlock it and try again."))
        }
        val prefix = sealedPrefix(opened)
        val (nonce, ciphertext) = encrypt(opened.dek, raw, prefix)
        return prefix + nonce + ciphertext
    }

    /**
     * Plaintext of an envelope sealed with this key; null when another key sealed it.
     * Throws when the envelope is this key's but does not verify, as with a file a
     * sync app has not finished copying.
     */
    fun sameKeyBytes(blob: ByteArray, opened: OpenVault): ByteArray? {
        if (opened.recoveryWrap.isEmpty() || !blob.startsWith(MAGIC_V2)) return null
        val prefix = sealedPrefix(opened)
        if (!blob.startsWith(prefix)) return null
        if (blob.size < prefix.size + 12 + 16) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
        val nonce = blob.copyOfRange(prefix.size, prefix.size + 12)
        return try {
            decrypt(opened.dek, nonce, blob.copyOfRange(prefix.size + 12, blob.size), prefix)
        } catch (_: VaultException) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
    }

    /** Unlock an LPV2 envelope; the returned vault has no items, the plaintext comes second. */
    fun openSealed(secret: String, blob: ByteArray): Pair<OpenVault, ByteArray> {
        if (secret.length < MIN_PASSPHRASE_LENGTH || !blob.startsWith(MAGIC_V2)) {
            throw VaultException(VaultText.text("That passphrase or recovery key did not unlock the vault."))
        }
        return openV2Raw(secret, blob)
    }

    /** Whether [blob] starts as every file sealed with this vault's key does. Its contents are not checked. */
    internal fun sealedWith(opened: OpenVault, blob: ByteArray): Boolean =
        opened.recoveryWrap.isNotEmpty() && blob.startsWith(sealedPrefix(opened))

    internal fun sealedPrefix(opened: OpenVault): ByteArray =
        headerV2(opened.n, opened.r, opened.p, opened.passphraseSalt, opened.recoverySalt) +
            opened.passphraseWrap + opened.recoveryWrap

    internal fun entryJson(item: SavedPassword): JSONObject = entryToJson(normalizeEntry(item, anyLength = true))

    internal fun entryOf(obj: JSONObject): SavedPassword = entryFromJson(obj)

    /**
     * Two entry names are the same name when their keys match: letter case is ignored, and so
     * is whether accents are typed composed or decomposed. The composed (NFC) name upper-cased,
     * then lower-cased, as the desktop computes it, so Gmail and gmail, or STRASSE and straße,
     * are one name on both.
     */
    fun nameKey(name: String): String = Normalizer.normalize(name, Normalizer.Form.NFC).uppercase(Locale.ROOT).lowercase(Locale.ROOT)

    /** name (2), name (3), ... the first whose key is not in [keys]; cut to fit 80 characters. */
    fun numberedName(name: String, keys: Set<String>): String {
        var number = 2
        while (true) {
            val suffix = " ($number)"
            val candidate = name.takeCharacters(80 - suffix.length).trimEnd() + suffix
            if (nameKey(candidate) !in keys) return candidate
            number += 1
        }
    }

    /**
     * Renames entries whose names are the same apart from letter case. In each group the name
     * that sorts first by code point stays and the others become "name (2)" and so on, so every
     * device picks the same renames whatever order it holds them in. Order and stamps are kept.
     */
    fun distinctNames(items: List<SavedPassword>): List<SavedPassword> {
        val groups = linkedMapOf<String, MutableList<Int>>()
        items.forEachIndexed { index, item -> groups.getOrPut(nameKey(item.name)) { mutableListOf() }.add(index) }
        if (groups.values.all { it.size == 1 }) return items.toList()
        val keys = groups.keys.toMutableSet()
        val result = items.toMutableList()
        for (key in groups.keys.sortedWith(::compareCodePoints)) {
            val members = groups.getValue(key).sortedWith { left, right -> compareCodePoints(items[left].name, items[right].name) }
            for (index in members.drop(1)) {
                val fresh = numberedName(items[index].name, keys)
                keys.add(nameKey(fresh))
                result[index] = items[index].copy(name = fresh)
            }
        }
        return result
    }

    /** Orders by Unicode code point, as Python compares strings; UTF-16 order differs above U+FFFF. */
    internal fun compareCodePoints(left: String, right: String): Int {
        val a = left.codePoints().toArray()
        val b = right.codePoints().toArray()
        for (index in 0 until minOf(a.size, b.size)) {
            if (a[index] != b[index]) return a[index].compareTo(b[index])
        }
        return a.size.compareTo(b.size)
    }

    fun mergeSaved(local: List<SavedPassword>, incoming: List<SavedPassword>): Pair<List<SavedPassword>, Int> =
        mergeEntries(local, incoming, conflictSuffix = " (other device)")

    /** [mergeSaved], with the report [mergeWithReport] gives. */
    fun mergeSavedWithReport(local: List<SavedPassword>, incoming: List<SavedPassword>): Pair<List<SavedPassword>, MergeReport> =
        mergeWithReport(local, incoming, conflictSuffix = " (other device)")

    fun mergeEntries(
        local: List<SavedPassword>,
        incoming: List<SavedPassword>,
        conflictSuffix: String = " (imported)"
    ): Pair<List<SavedPassword>, Int> {
        val (merged, report) = mergeWithReport(local, incoming, conflictSuffix)
        return merged to report.renamed.size
    }

    /** [mergeEntries], also saying how many entries were added or matched and which were renamed to what. */
    fun mergeWithReport(
        local: List<SavedPassword>,
        incoming: List<SavedPassword>,
        conflictSuffix: String = " (imported)"
    ): Pair<List<SavedPassword>, MergeReport> {
        val merged = mutableListOf<SavedPassword>()
        val taken = mutableMapOf<String, Int>()
        var added = 0
        var matched = 0
        val renamed = mutableListOf<Pair<String, String>>()
        for (item in local) {
            taken[nameKey(item.name)] = merged.size
            merged.add(item)
        }
        for (item in incoming) {
            // The name, then "name (imported)", "name (imported 2)"...: the first that is free or
            // already holds this account, so importing a file again adds nothing twice.
            val name = (sequenceOf(item.name) + namesWithSuffix(item.name, conflictSuffix)).first { name ->
                val slot = taken[nameKey(name)]
                slot == null || sameAccount(merged[slot], item)
            }
            val slot = taken[nameKey(name)]
            if (slot != null) {
                merged[slot] = mergeMatching(merged[slot], item)
                matched += 1
                continue
            }
            taken[nameKey(name)] = merged.size
            merged.add(item.copy(name = name))
            added += 1
            if (name != item.name) renamed.add(item.name to name)
        }
        return merged to MergeReport(added, matched, renamed)
    }

    /** Whether two logins with one name are one account: the same password, and no two different usernames. */
    private fun sameAccount(local: SavedPassword, incoming: SavedPassword): Boolean {
        if (local.password != incoming.password || SignIn.codesClash(local, incoming)) return false
        val usernames = listOf(local, incoming).map { nameKey(it.username.trim()) }.filter { it.isNotEmpty() }
        return usernames.distinct().size < 2
    }

    private fun mergeMatching(local: SavedPassword, incoming: SavedPassword): SavedPassword {
        val filled = local.extras.toMutableMap()
        for ((key, value) in incoming.extras) {
            filled.putIfAbsent(key, value)
        }
        val extras = Passkeys.withMerged(filled, listOf(local.extras, incoming.extras))
        val modified = when {
            local.modified.isNotEmpty() && incoming.modified.isNotEmpty() ->
                maxOf(local.modified, incoming.modified)

            else -> local.modified.ifEmpty { incoming.modified }
        }
        return local.copy(
            username = local.username.ifBlank { incoming.username },
            url = local.url.ifBlank { incoming.url },
            notes = local.notes.ifBlank { incoming.notes },
            category = local.category.ifBlank { incoming.category },
            favorite = local.favorite || incoming.favorite,
            archived = local.archived && incoming.archived,
            created = local.created.ifEmpty { incoming.created },
            modified = modified,
            lastUsed = when {
                local.lastUsed.isNotEmpty() && incoming.lastUsed.isNotEmpty() ->
                    maxOf(local.lastUsed, incoming.lastUsed)

                else -> local.lastUsed.ifEmpty { incoming.lastUsed }
            },
            history = mergeHistories(local.history, incoming.history, local.password),
            extras = extras
        )
    }

    fun sortedSavedEntries(items: List<SavedPassword>, mode: String): List<SavedPassword> = when (mode) {
        SAVED_SORT_RECENT -> {
            val used = items.filter { it.lastUsed.isNotEmpty() }
                .sortedWith(compareByDescending<SavedPassword> { it.lastUsed }.thenBy { it.name.lowercase(Locale.ROOT) })
            val unused = items.filter { it.lastUsed.isEmpty() }
                .sortedBy { it.name.lowercase(Locale.ROOT) }
            used + unused
        }

        SAVED_SORT_CHANGED -> {
            val stamped = items.filter { it.modified.isNotEmpty() }
                .sortedWith(compareByDescending<SavedPassword> { it.modified }.thenBy { it.name.lowercase(Locale.ROOT) })
            val plain = items.filter { it.modified.isEmpty() }
                .sortedBy { it.name.lowercase(Locale.ROOT) }
            stamped + plain
        }

        // Name order is plain A to Z. The Needs attention filter finds logins to review.
        else -> items.sortedWith(compareBy({ it.name.lowercase(Locale.ROOT) }, { it.name }))
    }

    fun touchLastUsed(items: List<SavedPassword>, item: SavedPassword, whenStamp: String = utcNow()): List<SavedPassword> =
        items.map { entry ->
            if (entry.name == item.name) entry.copy(lastUsed = whenStamp) else entry
        }

    fun stampDate(stamp: String): String {
        val text = stamp.trim()
        return if (text.length < 10) "" else text.take(10)
    }

    fun lastUsedLabel(item: SavedPassword): String {
        val day = stampDate(item.lastUsed)
        return if (day.isNotEmpty()) VaultText.text("Last used %1\$s", day) else VaultText.text("Not used yet")
    }

    fun entryDatesLabel(item: SavedPassword): String {
        val bits = mutableListOf<String>()
        val created = stampDate(item.created)
        val changed = stampDate(item.modified)
        if (created.isNotEmpty()) bits.add(VaultText.text("Created %1\$s", created))
        if (changed.isNotEmpty()) bits.add(VaultText.text("Changed %1\$s", changed))
        return bits.joinToString(" · ")
    }

    fun activeSavedEntries(items: List<SavedPassword>): List<SavedPassword> = items.filter { !it.archived }

    fun recentlyUsedEntries(items: List<SavedPassword>, limit: Int = 5): List<SavedPassword> {
        if (limit <= 0) return emptyList()
        val active = activeSavedEntries(items)
        val used = active.filter { it.lastUsed.isNotEmpty() }
        if (used.isNotEmpty()) {
            return used
                .sortedWith(compareByDescending<SavedPassword> { it.lastUsed }.thenBy { it.name.lowercase(Locale.ROOT) })
                .take(limit)
        }
        val stamped = active.filter { it.modified.isNotEmpty() }
            .sortedWith(compareByDescending<SavedPassword> { it.modified }.thenBy { it.name.lowercase(Locale.ROOT) })
        val plain = active.filter { it.modified.isEmpty() }
            .sortedBy { it.name.lowercase(Locale.ROOT) }
        return (stamped + plain).take(limit)
    }

    fun setEntryFavorite(items: List<SavedPassword>, item: SavedPassword, favorite: Boolean): List<SavedPassword> = items.map { entry ->
        if (entry.name == item.name) entry.copy(favorite = favorite) else entry
    }

    fun toggleEntryFavorite(items: List<SavedPassword>, item: SavedPassword): List<SavedPassword> =
        setEntryFavorite(items, item, !item.favorite)

    fun setEntryArchived(items: List<SavedPassword>, item: SavedPassword, archived: Boolean): List<SavedPassword> = items.map { entry ->
        if (entry.name == item.name) entry.copy(archived = archived) else entry
    }

    fun toggleEntryArchived(items: List<SavedPassword>, item: SavedPassword): List<SavedPassword> =
        setEntryArchived(items, item, !item.archived)

    /** A copy under a new name. History, last-used and passkeys stay on the original: a passkey belongs to one account. */
    fun duplicateEntry(items: List<SavedPassword>, item: SavedPassword, whenStamp: String = utcNow()): List<SavedPassword> {
        if (items.none { it.name == item.name }) {
            throw VaultException(VaultText.text("That login is gone."))
        }
        if (Passkeys.isPasskeyOnly(item)) {
            throw VaultException(VaultText.text("This login has only a passkey, so there is no password to copy."))
        }
        val taken = items.mapIndexed { index, entry -> nameKey(entry.name) to index }.toMap()
        val label = uniqueEntryName(item.name, taken, " (copy)")
        val fresh = SavedPassword(
            name = label,
            password = item.password,
            username = item.username,
            url = item.url,
            notes = item.notes,
            category = item.category,
            favorite = item.favorite,
            archived = false,
            created = whenStamp,
            modified = whenStamp,
            lastUsed = "",
            history = emptyList(),
            extras = item.extras - Passkeys.PASSKEYS_KEY - Passkeys.DELETED_KEY
        )
        return listOf(fresh) + items
    }

    fun addEntry(items: List<SavedPassword>, item: SavedPassword): List<SavedPassword> {
        val fresh = normalizeEntry(item)
        if (items.any { nameKey(it.name) == nameKey(fresh.name) }) {
            throw VaultException(
                VaultText.text(
                    "A login already uses that name. Choose a different name, or use Edit in Vault to update it. Nothing was replaced."
                )
            )
        }
        return listOf(fresh) + items
    }

    fun renameEntry(items: List<SavedPassword>, item: SavedPassword, newName: String, whenStamp: String = utcNow()): List<SavedPassword> {
        if (items.none { it.name == item.name }) {
            throw VaultException(VaultText.text("That login is gone."))
        }
        val label = cleanName(newName)
        if (label == item.name) return items.toList()
        if (items.any { it.name != item.name && nameKey(it.name) == nameKey(label) }) {
            throw VaultException(VaultText.text("Another login already uses that name."))
        }
        val renamed = item.copy(name = label, modified = whenStamp)
        return listOf(renamed) + items.filter { it.name != item.name }
    }

    fun setEntryCategory(
        items: List<SavedPassword>,
        item: SavedPassword,
        category: String,
        whenStamp: String = utcNow()
    ): List<SavedPassword> {
        if (items.none { it.name == item.name }) {
            throw VaultException(VaultText.text("That login is gone."))
        }
        val label = cleanCategory(category)
        if (label == item.category) return items.toList()
        val updated = item.copy(category = label, modified = whenStamp)
        return items.map { entry -> if (entry.name == item.name) updated else entry }
    }

    fun setEntryUsername(
        items: List<SavedPassword>,
        item: SavedPassword,
        username: String,
        whenStamp: String = utcNow()
    ): List<SavedPassword> {
        if (items.none { it.name == item.name }) {
            throw VaultException(VaultText.text("That login is gone."))
        }
        val label = cleanUsername(username)
        if (label == item.username) return items.toList()
        val updated = item.copy(username = label, modified = whenStamp)
        return items.map { entry -> if (entry.name == item.name) updated else entry }
    }

    fun setEntryUrl(items: List<SavedPassword>, item: SavedPassword, url: String, whenStamp: String = utcNow()): List<SavedPassword> {
        if (items.none { it.name == item.name }) {
            throw VaultException(VaultText.text("That login is gone."))
        }
        val label = cleanUrl(url)
        if (label == item.url) return items.toList()
        val updated = item.copy(url = label, modified = whenStamp)
        return items.map { entry -> if (entry.name == item.name) updated else entry }
    }

    fun setEntryNotes(items: List<SavedPassword>, item: SavedPassword, notes: String, whenStamp: String = utcNow()): List<SavedPassword> {
        if (items.none { it.name == item.name }) {
            throw VaultException(VaultText.text("That login is gone."))
        }
        val label = cleanNotes(notes)
        if (label == item.notes) return items.toList()
        val updated = item.copy(notes = label, modified = whenStamp)
        return items.map { entry -> if (entry.name == item.name) updated else entry }
    }

    val DEFAULT_CATEGORIES: List<String> = listOf(
        "Personal",
        "Work",
        "Banking",
        "Social Media",
        "Shopping",
        "Entertainment",
        "Other"
    )

    fun categoryChoices(existing: List<SavedPassword> = emptyList()): List<String> {
        val labels = DEFAULT_CATEGORIES.toMutableList()
        for (item in existing) {
            if (item.category.isNotEmpty() && item.category !in labels) {
                labels.add(item.category)
            }
        }
        return labels
    }

    fun removeEntry(items: List<SavedPassword>, item: SavedPassword): List<SavedPassword> {
        if (items.none { it.name == item.name }) {
            throw VaultException(VaultText.text("That login is gone."))
        }
        return items.filter { it.name != item.name }
    }

    fun restoreRemovedEntry(items: List<SavedPassword>, item: SavedPassword): List<SavedPassword> {
        val taken = items.mapIndexed { index, entry -> nameKey(entry.name) to index }.toMap()
        val restored = if (nameKey(item.name) in taken) {
            item.copy(name = uniqueEntryName(item.name, taken, " (restored)"))
        } else {
            item
        }
        return listOf(restored) + items
    }

    private fun mergeHistories(
        left: List<PasswordRevision>,
        right: List<PasswordRevision>,
        currentPassword: String
    ): List<PasswordRevision> {
        val merged = mutableListOf<PasswordRevision>()
        for (revision in left + right) {
            val secret = try {
                passwordLine(revision.password)
            } catch (_: VaultException) {
                continue
            }
            if (secret == currentPassword) continue
            if (merged.any { it.password == secret }) continue
            merged.add(PasswordRevision(secret, revision.replacedAt))
            if (merged.size >= MAX_PASSWORD_HISTORY) break
        }
        return merged
    }

    /** "name (copy)", "name (copy 2)", "name (copy 3)"..., each cut to fit 80 characters. */
    private fun namesWithSuffix(name: String, suffix: String): Sequence<String> = generateSequence(1) { it + 1 }.map { number ->
        val numbered = when {
            number == 1 -> suffix
            suffix.endsWith(")") -> "${suffix.dropLast(1)} $number)"
            else -> "$suffix $number"
        }
        name.takeCharacters(80 - numbered.characters).trimEnd() + numbered
    }

    /** [name] + [suffix], numbered until its [nameKey] is not in [taken], which holds name keys. */
    private fun uniqueEntryName(name: String, taken: Map<String, Int>, suffix: String): String =
        namesWithSuffix(name, suffix).first { nameKey(it) !in taken }

    /** A CSV file's text. Guessing another encoding could change a password without anyone noticing. */
    fun csvText(bytes: ByteArray): String = try {
        Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString()
    } catch (_: CharacterCodingException) {
        throw VaultException(VaultText.text("That CSV file is not UTF-8 text. Export it again as UTF-8."))
    }

    fun parsePasswordCsv(text: String): List<SavedPassword> = readPasswordCsv(text).items

    /**
     * [parsePasswordCsv], also listing the rows it skipped and the names repeated in
     * the file. Rows count the header as row 1; rows with every cell empty are not
     * counted, as on the desktop.
     */
    fun readPasswordCsv(text: String): CsvImport {
        val raw = text.trimStart('\uFEFF')
        if (raw.isBlank()) throw VaultException(VaultText.text("That CSV file is empty."))
        val rows = readCsv(raw)
        if (rows.isEmpty()) throw VaultException(VaultText.text("That CSV file has no header row."))
        val headers = rows.first().map { it.trim().lowercase(Locale.ROOT) }
        if (headers.none { it in CSV_PASSWORD_KEYS }) {
            throw VaultException(VaultText.text("That CSV file needs a password column."))
        }
        val padded = rows.first().filter { it != it.trim() }.map { it.trim().lowercase(Locale.ROOT) }.toSet()
        val now = utcNow()
        val items = mutableListOf<SavedPassword>()
        val skipped = mutableListOf<SkippedRow>()
        val renamed = mutableListOf<Pair<String, String>>()
        val used = linkedMapOf<String, Int>()
        var unnamed = 0
        for ((offset, cells) in rows.drop(1).withIndex()) {
            val number = offset + 2
            val row = linkedMapOf<String, String>()
            for (index in headers.indices) {
                val key = headers[index]
                if (key.isEmpty()) continue
                row[key] = cells.getOrElse(index) { "" }
            }
            val password = csvCell(row, CSV_PASSWORD_KEYS, padded)
            val code = Totp.imported(csvCell(row, CSV_TOTP_KEYS))
            if (password.isEmpty() && !Totp.isUsable(code)) {
                skipped.add(SkippedRow(number, SKIP_NO_PASSWORD))
                continue
            }
            if ('\n' in password || '\r' in password) {
                skipped.add(SkippedRow(number, SKIP_MULTILINE_PASSWORD))
                continue
            }
            var name = csvCell(row, CSV_NAME_KEYS)
            if (name.isEmpty()) {
                val url = csvCell(row, CSV_URL_KEYS)
                unnamed += 1
                name = url.ifEmpty { "Imported $unnamed" }
            }
            val label = try {
                cleanName(name)
            } catch (_: VaultException) {
                unnamed += 1
                cleanName("Imported $unnamed")
            }
            var entry = try {
                normalizeEntry(
                    SavedPassword(
                        name = label,
                        password = password,
                        username = csvCell(row, CSV_USERNAME_KEYS),
                        url = csvCell(row, CSV_URL_KEYS),
                        notes = csvCell(row, CSV_NOTES_KEYS),
                        category = csvCell(row, CSV_CATEGORY_KEYS),
                        created = now,
                        modified = now,
                        extras = code
                    )
                )
            } catch (error: VaultException) {
                skipped.add(SkippedRow(number, SKIP_INVALID_FIELD, error.message.orEmpty()))
                continue
            }
            if (nameKey(entry.name) in used) {
                val fresh = uniqueEntryName(entry.name, used, " (imported)")
                renamed.add(entry.name to fresh)
                entry = entry.copy(name = fresh)
            }
            used[nameKey(entry.name)] = 0
            items.add(entry)
        }
        if (items.isEmpty()) throw VaultException(VaultText.text("No password rows were found in that CSV file."))
        return CsvImport(items, skipped, renamed)
    }

    /**
     * Writes entries as a plaintext CSV other managers can import. With
     * [spreadsheetSafe], cells a spreadsheet would run as formulas start with an
     * apostrophe; some managers keep it on import, so it is for files that will be
     * opened in a spreadsheet.
     */
    fun formatPasswordCsv(items: List<SavedPassword>, spreadsheetSafe: Boolean = false): String {
        if (items.isEmpty()) throw VaultException(VaultText.text("There are no logins to export."))
        val out = StringBuilder()
        out.append(csvRow(listOf("name", "username", "password", "url", "notes", "category", "totp")))
        for (item in items) {
            val cells = listOf(
                item.name,
                item.username,
                item.password,
                item.url,
                item.notes,
                item.category,
                Totp.text(item)
            )
            out.append(csvRow(if (spreadsheetSafe) cells.map(::spreadsheetSafeCell) else cells))
        }
        return out.toString()
    }

    // A cell starting with one of these runs as a formula in Excel or LibreOffice
    // (OWASP "CSV injection"), including the full-width forms.
    private val spreadsheetFormulaStarts = setOf('=', '+', '-', '@', '\t', '\r', '\uff1d', '\uff0b', '\uff0d', '\uff20')

    /** Prefixes a cell a spreadsheet would run as a formula with an apostrophe. */
    fun spreadsheetSafeCell(value: String): String = if (value.isNotEmpty() && value[0] in spreadsheetFormulaStarts) "'$value" else value

    private fun csvRow(fields: List<String>): String = fields.joinToString(",") { csvEscape(it) } + "\n"

    private fun csvEscape(value: String): String = if (value.any { it == ',' || it == '"' || it == '\n' || it == '\r' }) {
        "\"" + value.replace("\"", "\"\"") + "\""
    } else {
        value
    }

    /**
     * The first of these columns that has text. With [padded], the spaces at its ends are kept, since they
     * belong to a password, unless the column is one of those: its header has spaces around it too, as in a
     * file written by hand ("name, password").
     */
    private fun csvCell(row: Map<String, String>, keys: Set<String>, padded: Set<String>? = null): String {
        for (key in keys) {
            val value = row[key].orEmpty()
            if (value.isNotBlank()) return if (padded == null || key in padded) value.trim() else value.trim('\r', '\n')
        }
        return ""
    }

    private fun readCsv(text: String): List<List<String>> {
        val rows = mutableListOf<List<String>>()
        val field = StringBuilder()
        val row = mutableListOf<String>()
        var inQuotes = false
        var index = 0
        while (index < text.length) {
            val ch = text[index]
            when {
                inQuotes && ch == '"' -> {
                    if (index + 1 < text.length && text[index + 1] == '"') {
                        field.append('"')
                        index += 1
                    } else {
                        inQuotes = false
                    }
                }

                !inQuotes && ch == '"' -> inQuotes = true

                !inQuotes && ch == ',' -> {
                    row.add(field.toString())
                    field.clear()
                }

                !inQuotes && (ch == '\n' || ch == '\r') -> {
                    row.add(field.toString())
                    field.clear()
                    if (row.any { it.isNotEmpty() } || rows.isEmpty()) {
                        rows.add(row.toList())
                    }
                    row.clear()
                    if (ch == '\r' && index + 1 < text.length && text[index + 1] == '\n') {
                        index += 1
                    }
                }

                else -> field.append(ch)
            }
            index += 1
        }
        if (field.isNotEmpty() || row.isNotEmpty()) {
            row.add(field.toString())
            if (row.any { it.isNotEmpty() } || rows.isEmpty()) rows.add(row.toList())
        }
        return rows
    }

    private val CSV_NAME_KEYS = setOf("name", "title", "account", "entry")
    private val CSV_USERNAME_KEYS = setOf("username", "user", "login", "login_username", "email")
    private val CSV_PASSWORD_KEYS = setOf("password", "pass", "passwd", "login_password")
    private val CSV_URL_KEYS = setOf("url", "website", "web site", "login_uri", "uri", "href")
    private val CSV_NOTES_KEYS = setOf("notes", "note", "comments", "extra")
    private val CSV_CATEGORY_KEYS = setOf("category", "folder", "group", "grouping")

    // Bitwarden login_totp, 1Password OTPAuth, KeePassXC TOTP, LastPass totp.
    private val CSV_TOTP_KEYS = setOf("totp", "login_totp", "otpauth", "otp")

    /** Seals [items] as LPV2. A key opened from an LPV1 file has no recovery key and is refused: LPV1 is read only. */
    fun seal(opened: OpenVault, items: List<SavedPassword>): ByteArray {
        if (opened.recoveryWrap.isEmpty()) throw VaultException(LEGACY_READ_ONLY)
        val checked = items.map { normalizeEntry(it, anyLength = true) }
        val header = headerV2(opened.n, opened.r, opened.p, opened.passphraseSalt, opened.recoverySalt)
        val associated = header + opened.passphraseWrap + opened.recoveryWrap
        val (nonce, ciphertext) = encrypt(opened.dek, encodeSaved(checked), associated)
        return header + opened.passphraseWrap + opened.recoveryWrap + nonce + ciphertext
    }

    private val LEGACY_READ_ONLY: String
        get() = VaultText.text(
            "This vault was made by an older version and has no recovery key, so it can only be read. Change the passphrase in Settings to add a recovery key, then save your change."
        )

    fun utcNow(): String = Instant.now().truncatedTo(java.time.temporal.ChronoUnit.SECONDS).toString()

    fun reusedPasswordGroups(items: List<SavedPassword>): Map<String, List<String>> {
        val groups = linkedMapOf<String, MutableList<String>>()
        for (item in RecoveryWords.passwordEntries(items)) {
            groups.getOrPut(item.password) { mutableListOf() }.add(item.name)
        }
        return groups.filterValues { it.size > 1 }
    }

    fun reuseWarningFor(item: SavedPassword, items: List<SavedPassword>): String {
        val names = reusedPasswordGroups(items)[item.password] ?: return ""
        val others = names.filter { it != item.name }
        return when {
            others.isEmpty() -> ""

            others.size == 1 -> VaultText.text("Same password as %1\$s.", others[0])

            others.size == 2 -> VaultText.text("Same password as %1\$s and %2\$s.", others[0], others[1])

            else -> VaultText.plural(
                "Same password as %1\$s other saved entry.",
                "Same password as %1\$s other saved entries.",
                others.size,
                others.size
            )
        }
    }

    fun browseableUrl(url: String): String? {
        val text = url.trim()
        if (text.isEmpty()) return null
        val lowered = text.lowercase(Locale.ROOT)
        if (lowered.startsWith("https://") || lowered.startsWith("http://")) return text
        // Reject other schemes (javascript:, file:, data:). Allow host:port.
        if (Regex("^[a-z][a-z0-9+.-]*:(?!\\d)").containsMatchIn(lowered)) return null
        return "https://$text"
    }

    fun loginCopyText(item: SavedPassword): String {
        val user = item.username.trim()
        if (user.isEmpty()) return ""
        return "$user\t${item.password}"
    }

    fun optionalCopyFields(item: SavedPassword): List<Pair<String, String>> {
        val fields = mutableListOf<Pair<String, String>>()
        val url = item.url.trim()
        if (url.isNotEmpty()) fields.add("Copy URL" to url)
        val notes = item.notes.trim()
        if (notes.isNotEmpty()) fields.add("Copy notes" to item.notes)
        return fields
    }

    fun strengthWarningFor(item: SavedPassword, strength: StrengthCheck = StrengthCheck.DEFAULT): String {
        if (!RecoveryWords.holdsPassword(item)) return ""
        val (bits, patterned) = strength.of(item)
        if (bits >= Generator.STRONG_ENTROPY_BITS) return ""
        val tier = Generator.strengthTierLabel(bits)
        if (patterned) {
            return VaultText.text(
                "%1\$s password (about %2\$s bits): it follows a common password or pattern.",
                tier,
                bits.roundToInt()
            )
        }
        return VaultText.text("%1\$s password (about %2\$s bits).", tier, bits.roundToInt())
    }

    fun weakPasswordNames(items: List<SavedPassword>, strength: StrengthCheck = StrengthCheck.DEFAULT): List<String> =
        RecoveryWords.passwordEntries(items).filter { strength.isWeak(it) }.map { it.name }

    fun entryChangedDay(item: SavedPassword): LocalDate? {
        val day = stampDate(item.modified).ifEmpty { stampDate(item.created) }
        if (day.isEmpty()) return null
        return try {
            LocalDate.parse(day)
        } catch (_: Exception) {
            null
        }
    }

    fun entryIsStale(item: SavedPassword, days: Int = STALE_PASSWORD_DAYS, today: LocalDate? = null): Boolean {
        val changed = entryChangedDay(item) ?: return false
        val ref = today ?: LocalDate.now(ZoneOffset.UTC)
        return ChronoUnit.DAYS.between(changed, ref) >= days
    }

    fun staleWarningFor(item: SavedPassword, days: Int = STALE_PASSWORD_DAYS, today: LocalDate? = null): String {
        if (!RecoveryWords.holdsPassword(item) || !entryIsStale(item, days, today)) return ""
        val day = stampDate(item.modified).ifEmpty { stampDate(item.created) }
        return VaultText.text("Not changed since %1\$s.", day)
    }

    fun stalePasswordNames(items: List<SavedPassword>, days: Int = STALE_PASSWORD_DAYS, today: LocalDate? = null): List<String> =
        RecoveryWords.passwordEntries(items).filter { entryIsStale(it, days, today) }.map { it.name }

    fun entryNeedsAttention(
        item: SavedPassword,
        items: List<SavedPassword>,
        today: LocalDate? = null,
        strength: StrengthCheck = StrengthCheck.DEFAULT,
        breached: (SavedPassword) -> Boolean = { false }
    ): Boolean = RecoveryWords.holdsPassword(item) &&
        (
            strength.isWeak(item) ||
                reuseWarningFor(item, items).isNotEmpty() ||
                entryIsStale(item, today = today) ||
                breached(item)
            )

    fun passwordHealthSummary(
        items: List<SavedPassword>,
        today: LocalDate? = null,
        strength: StrengthCheck = StrengthCheck.DEFAULT,
        breached: (SavedPassword) -> Boolean = { false }
    ): PasswordHealth {
        val active = RecoveryWords.passwordEntries(activeSavedEntries(items))
        val weakCount = weakPasswordNames(active, strength).size
        val reuseCount = reusedPasswordGroups(active).size
        val staleCount = stalePasswordNames(active, today = today).size
        val attentionCount = active.count { entryNeedsAttention(it, active, today = today, strength = strength, breached = breached) }
        return PasswordHealth(weakCount, reuseCount, staleCount, attentionCount, active.count(breached))
    }

    fun historyAfterChange(oldPassword: String, history: List<PasswordRevision>, replacedAt: String = utcNow()): List<PasswordRevision> {
        val secret = passwordLine(oldPassword)
        val revisions = mutableListOf(PasswordRevision(secret, replacedAt))
        for (item in history) {
            val previous = try {
                passwordLine(item.password)
            } catch (_: VaultException) {
                continue
            }
            if (previous == secret) continue
            if (revisions.any { it.password == previous }) continue
            revisions.add(PasswordRevision(previous, item.replacedAt))
            if (revisions.size >= MAX_PASSWORD_HISTORY) break
        }
        return revisions.take(MAX_PASSWORD_HISTORY)
    }

    /**
     * Swaps the password and keeps the old one in history. The new password may be empty only when
     * the login has a passkey or a website code; an empty old password is not added to history.
     */
    fun withChangedPassword(item: SavedPassword, newPassword: String): SavedPassword {
        val secret = storedPassword(item.copy(password = newPassword))
        if (secret == item.password) return item
        return normalizeEntry(
            item.copy(
                password = secret,
                modified = utcNow(),
                history = if (item.password.isEmpty()) item.history else historyAfterChange(item.password, item.history)
            ),
            anyLength = true
        )
    }

    /**
     * Saves what the user changed in an edit form that showed [opened]. A sync, or a login saved from
     * Autofill, can change the login while the form is open, so only the changed fields are written, to
     * the login as it is now. Passkeys, history and anything else the form does not show stay as saved.
     */
    fun editEntry(items: List<SavedPassword>, opened: SavedPassword, edited: SavedPassword): List<SavedPassword> {
        val latest = items.firstOrNull { it.name == opened.name } ?: throw VaultException(VaultText.text("That login is gone."))
        fun pick(field: (SavedPassword) -> String, clean: (String) -> String): String =
            if (field(edited) != field(opened)) clean(field(edited)) else field(latest)

        fun pick(field: (SavedPassword) -> Boolean): Boolean = field(if (field(edited) != field(opened)) edited else latest)
        val now = utcNow()
        var changed = latest.copy(
            name = pick({ it.name }, ::cleanName),
            username = pick({ it.username }, ::cleanUsername),
            url = pick({ it.url }, ::cleanUrl),
            notes = pick({ it.notes }, ::cleanNotes),
            category = pick({ it.category }, ::cleanCategory),
            favorite = pick { it.favorite },
            archived = pick { it.archived },
            created = latest.created.ifEmpty { now },
            modified = now
        )
        if (Totp.text(edited) != Totp.text(opened)) changed = Totp.withKey(changed, Totp.text(edited))
        if (edited.password != opened.password) changed = withChangedPassword(changed, edited.password)
        val stamped = normalizeEntry(changed, anyLength = true)
        val others = items.filter { it.name != opened.name }
        if (others.any { nameKey(it.name) == nameKey(stamped.name) }) {
            throw VaultException(VaultText.text("Another login already uses that name."))
        }
        return listOf(stamped) + others
    }

    fun replaceEntryPassword(items: List<SavedPassword>, item: SavedPassword, newPassword: String): List<SavedPassword> {
        val stamped = withChangedPassword(item, newPassword)
        return listOf(stamped) + items.filter { it.name != item.name }
    }

    fun restoreEntryPassword(items: List<SavedPassword>, item: SavedPassword, index: Int): List<SavedPassword> {
        if (index !in item.history.indices) {
            throw VaultException(VaultText.text("That previous password is gone."))
        }
        val revision = item.history[index]
        val secret = passwordLine(revision.password)
        if (secret == item.password) {
            throw VaultException(VaultText.text("That is already the current password."))
        }
        val stamped = withChangedPassword(item, secret).let { next ->
            next.copy(history = next.history.filter { it.password != secret })
        }
        return listOf(normalizeEntry(stamped, anyLength = true)) + items.filter { it.name != item.name }
    }

    /**
     * The login with its fields cleaned as every device stores them. The length limits are for what
     * the user types and imports; a login read from a vault passes [anyLength], because one field
     * over a limit must not keep the whole vault closed.
     */
    fun normalizeEntry(item: SavedPassword, anyLength: Boolean = false): SavedPassword = item.copy(
        name = cleanName(item.name, anyLength),
        password = storedPassword(item),
        username = cleanUsername(item.username, anyLength),
        url = cleanUrl(item.url, anyLength),
        notes = cleanNotes(item.notes, anyLength),
        category = cleanCategory(item.category, anyLength),
        created = item.created.trim(),
        modified = item.modified.trim(),
        lastUsed = item.lastUsed.trim(),
        history = item.history.mapNotNull { revision ->
            try {
                PasswordRevision(passwordLine(revision.password), revision.replacedAt.trim())
            } catch (_: VaultException) {
                null
            }
        }.distinctBy { it.password }.take(MAX_PASSWORD_HISTORY),
        extras = item.extras.filterKeys { it !in KNOWN_ENTRY_KEYS }
    )

    fun cleanUsername(value: String, anyLength: Boolean = false): String {
        val text = value.trim()
        if (text.characters > 200 && !anyLength) throw VaultException(VaultText.text("The username must be 200 characters or fewer."))
        return text
    }

    fun cleanUrl(value: String, anyLength: Boolean = false): String {
        val text = value.trim()
        if (text.characters > 500 && !anyLength) throw VaultException(VaultText.text("The URL must be 500 characters or fewer."))
        return text
    }

    fun cleanNotes(value: String, anyLength: Boolean = false): String {
        val text = value.replace("\r\n", "\n").replace("\r", "\n").trim()
        if (text.characters > 2000 && !anyLength) throw VaultException(VaultText.text("Notes must be 2000 characters or fewer."))
        return text
    }

    fun cleanCategory(value: String, anyLength: Boolean = false): String {
        val text = value.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
        if (text.characters > 40 && !anyLength) throw VaultException(VaultText.text("The category must be 40 characters or fewer."))
        return text
    }

    private fun openV2(secret: String, blob: ByteArray): OpenVault {
        val (opened, raw) = openV2Raw(secret, blob)
        return opened.copy(items = decodeSaved(raw))
    }

    private fun openV2Raw(secret: String, blob: ByteArray): Pair<OpenVault, ByteArray> {
        val fixed = 48 + WRAP_LEN + WRAP_LEN + 12
        if (blob.size < fixed + 16) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
        val n = intBe(blob, 4)
        val r = intBe(blob, 8)
        val p = intBe(blob, 12)
        validateScryptParameters(n, r, p)
        val passphraseSalt = blob.copyOfRange(16, 32)
        val recoverySalt = blob.copyOfRange(32, 48)
        val passphraseWrap = blob.copyOfRange(48, 48 + WRAP_LEN)
        val recoveryWrap = blob.copyOfRange(48 + WRAP_LEN, 48 + WRAP_LEN + WRAP_LEN)
        val nonce = blob.copyOfRange(48 + WRAP_LEN * 2, 48 + WRAP_LEN * 2 + 12)
        val ciphertext = blob.copyOfRange(48 + WRAP_LEN * 2 + 12, blob.size)
        val header = blob.copyOfRange(0, 48)
        val associated = header + passphraseWrap + recoveryWrap
        val dek = passphraseForms(secret).firstNotNullOfOrNull { form ->
            unlockDek(form, passphraseSalt, passphraseWrap, n, r, p, header)
        }
            ?: unlockDek(normalizeRecoveryKey(secret), recoverySalt, recoveryWrap, n, r, p, header)
            ?: throw VaultException(VaultText.text("That passphrase or recovery key did not unlock the vault."))
        val raw = try {
            decrypt(dek, nonce, ciphertext, associated)
        } catch (exc: VaultException) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
        return OpenVault(
            emptyList(),
            dek,
            n,
            r,
            p,
            passphraseSalt,
            recoverySalt,
            passphraseWrap,
            recoveryWrap
        ) to raw
    }

    private fun openV1(passphrase: String, blob: ByteArray): OpenVault {
        if (blob.size < 44 + 16) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
        val n = intBe(blob, 4)
        val r = intBe(blob, 8)
        val p = intBe(blob, 12)
        validateScryptParameters(n, r, p)
        val salt = blob.copyOfRange(16, 32)
        val nonce = blob.copyOfRange(32, 44)
        val ciphertext = blob.copyOfRange(44, blob.size)
        val header = blob.copyOfRange(0, 32)
        val dek = passphraseForms(passphrase).firstNotNullOfOrNull { form ->
            // A phone short of memory is told so by derive, not told the passphrase is wrong.
            val key = derive(form, salt, n, r, p)
            try {
                key.also { decrypt(it, nonce, ciphertext, header) }
            } catch (_: VaultException) {
                null
            }
        } ?: throw VaultException(VaultText.text("That passphrase did not unlock the vault."))
        val raw = decrypt(dek, nonce, ciphertext, header)
        return OpenVault(decodeSaved(raw), dek, n, r, p, salt, ByteArray(0), ByteArray(0), ByteArray(0))
    }

    private fun unlockDek(secret: String, salt: ByteArray, wrapped: ByteArray, n: Int, r: Int, p: Int, header: ByteArray): ByteArray? {
        // Not inside the try: a phone short of memory must hear that, not "wrong passphrase".
        val kek = derive(secret, salt, n, r, p)
        return try {
            unwrap(kek, wrapped, header)
        } catch (_: VaultException) {
            null
        }
    }

    private fun derive(secret: String, salt: ByteArray, n: Int, r: Int, p: Int): ByteArray = try {
        scryptKey(secret, salt, n, r, p)
    } catch (_: OutOfMemoryError) {
        // 2^17 needs 128 MiB and 2^18 256 MiB, more than some phones give one app.
        throw VaultException(NOT_ENOUGH_MEMORY)
    }

    /** scrypt itself. Tests replace it to act as a phone short of memory. */
    internal var scrypt: (ByteArray, ByteArray, Int, Int, Int) -> ByteArray = { secret, salt, n, r, p ->
        SCrypt.generate(secret, salt, n, r, p, 32)
    }

    private fun scryptKey(secret: String, salt: ByteArray, n: Int, r: Int, p: Int): ByteArray {
        validateScryptParameters(n, r, p)
        return scrypt(secret.toByteArray(Charsets.UTF_8), salt, n, r, p)
    }

    private fun validateScryptParameters(n: Int, r: Int, p: Int) {
        if (r != SCRYPT_R || p != SCRYPT_P || n < (1 shl 14) || n > MAX_READ_SCRYPT_N || n and (n - 1) != 0) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
    }

    private fun wrap(kek: ByteArray, dek: ByteArray, header: ByteArray): ByteArray {
        val (nonce, ciphertext) = encrypt(kek, dek, header)
        return nonce + ciphertext
    }

    private fun unwrap(kek: ByteArray, wrapped: ByteArray, header: ByteArray): ByteArray {
        if (wrapped.size != WRAP_LEN) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
        return decrypt(kek, wrapped.copyOfRange(0, 12), wrapped.copyOfRange(12, wrapped.size), header)
    }

    private fun encrypt(key: ByteArray, plain: ByteArray, aad: ByteArray): Pair<ByteArray, ByteArray> {
        val nonce = randomBytes(12)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        cipher.updateAAD(aad)
        return nonce to cipher.doFinal(plain)
    }

    private fun decrypt(key: ByteArray, nonce: ByteArray, ciphertext: ByteArray, aad: ByteArray): ByteArray {
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
            cipher.updateAAD(aad)
            return cipher.doFinal(ciphertext)
        } catch (exc: GeneralSecurityException) {
            throw VaultException(VaultText.text("That passphrase or recovery key did not unlock the vault."))
        }
    }

    private fun headerV2(n: Int, r: Int, p: Int, passphraseSalt: ByteArray, recoverySalt: ByteArray): ByteArray =
        MAGIC_V2 + intBytes(n) + intBytes(r) + intBytes(p) + passphraseSalt + recoverySalt

    private fun randomBytes(size: Int): ByteArray = ByteArray(size).also { random.nextBytes(it) }

    private fun intBe(blob: ByteArray, offset: Int): Int = ((blob[offset].toInt() and 0xff) shl 24) or
        ((blob[offset + 1].toInt() and 0xff) shl 16) or
        ((blob[offset + 2].toInt() and 0xff) shl 8) or
        (blob[offset + 3].toInt() and 0xff)

    private fun intBytes(value: Int): ByteArray = byteArrayOf(
        (value ushr 24).toByte(),
        (value ushr 16).toByte(),
        (value ushr 8).toByte(),
        value.toByte()
    )

    private fun requireRecoveryKey(recoveryKey: String): String {
        val normalized = normalizeRecoveryKey(recoveryKey)
        if (normalized.split(" ").size != RECOVERY_WORD_COUNT) {
            throw VaultException(VaultText.text("The recovery key is not complete."))
        }
        return normalized
    }

    fun cleanName(name: String, anyLength: Boolean = false): String {
        if ('\n' in name || '\r' in name) {
            throw VaultException(VaultText.text("The name must be a single line."))
        }
        val cleaned = name.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
        if (cleaned.isEmpty()) {
            throw VaultException(VaultText.text("Name this password so you can recognize it later."))
        }
        if (cleaned.characters > 80 && !anyLength) {
            throw VaultException(VaultText.text("The name must be 80 characters or fewer."))
        }
        return cleaned
    }

    /** The password as saved: empty only for a login that has a passkey or a website code instead. */
    private fun storedPassword(item: SavedPassword): String =
        if (item.password.isEmpty() && SignIn.needsNoPassword(item.extras)) "" else passwordLine(item.password)

    private fun passwordLine(password: String): String {
        if (password.isEmpty() || '\n' in password || '\r' in password) {
            throw VaultException(VaultText.text("A password must be a single line."))
        }
        return password
    }

    /** {"version": 2, "entries": [...], "meta": {}}, from 1.37.0. "meta" is reserved for later releases. */
    internal fun encodedForTest(items: List<SavedPassword>): String = encodeSaved(items).toString(Charsets.UTF_8)

    private fun encodeSaved(items: List<SavedPassword>): ByteArray {
        val entries = items.map(::entryToJson)
        val version = when (SignIn.fileLevel(entries)) {
            SignIn.CODE_ONLY -> CODE_PLAINTEXT_VERSION
            SignIn.PASSKEY_ONLY -> PASSKEY_PLAINTEXT_VERSION
            else -> PLAINTEXT_VERSION
        }
        val wrapper = JSONObject()
        wrapper.put("version", version)
        wrapper.put("entries", JSONArray(entries))
        wrapper.put("meta", JSONObject())
        return wrapper.toString().toByteArray(Charsets.UTF_8)
    }

    private fun entryToJson(item: SavedPassword): JSONObject {
        val obj = JSONObject()
        obj.put("name", cleanName(item.name, anyLength = true))
        obj.put("password", storedPassword(item))
        if (item.username.isNotEmpty()) obj.put("username", cleanUsername(item.username, anyLength = true))
        if (item.url.isNotEmpty()) obj.put("url", cleanUrl(item.url, anyLength = true))
        if (item.notes.isNotEmpty()) obj.put("notes", cleanNotes(item.notes, anyLength = true))
        if (item.category.isNotEmpty()) obj.put("category", cleanCategory(item.category, anyLength = true))
        if (item.favorite) obj.put("favorite", true)
        if (item.archived) obj.put("archived", true)
        if (item.created.isNotEmpty()) obj.put("created", item.created)
        if (item.modified.isNotEmpty()) obj.put("modified", item.modified)
        if (item.lastUsed.isNotEmpty()) obj.put("last_used", item.lastUsed)
        if (item.history.isNotEmpty()) {
            val history = JSONArray()
            for (revision in item.history) {
                val row = JSONObject()
                row.put("password", revision.password)
                if (revision.replacedAt.isNotEmpty()) row.put("replaced_at", revision.replacedAt)
                history.put(row)
            }
            obj.put("history", history)
        }
        for ((key, value) in item.extras) {
            // Android's org.json writes a Kotlin List as its toString() unless it is wrapped.
            if (key !in KNOWN_ENTRY_KEYS && value != null) obj.put(key, JSONObject.wrap(value))
        }
        return obj
    }

    private fun decodeSaved(raw: ByteArray): List<SavedPassword> {
        val text = try {
            raw.toString(Charsets.UTF_8)
        } catch (_: Exception) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
        return try {
            parseSaved(text)
        } catch (exc: VaultException) {
            throw exc
        } catch (_: Exception) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
    }

    private val NOT_ENOUGH_MEMORY: String
        get() = VaultText.text(
            "This phone does not have enough free memory to open this vault. Close other apps and try again."
        )

    val NEWER_VAULT: String
        get() = VaultText.text("This vault was saved by a newer version of Local Password. Update this app to open it.")

    /**
     * The entries of a decrypted payload: {"version": 2, "entries": [...], "meta": {...}},
     * written from 1.37.0, or the bare list earlier releases wrote.
     * Unknown keys are ignored, and "meta" is reserved.
     */
    internal fun entriesArray(text: String): JSONArray {
        fun damaged() = VaultException(VaultText.text("The vault file is damaged."))
        return when (val value = JSONTokener(text).nextValue()) {
            is JSONArray -> value

            is JSONObject -> {
                val version = when (val raw = value.opt("version")) {
                    is Int -> raw.toLong()
                    is Long -> raw
                    else -> throw damaged()
                }
                if (version < PLAINTEXT_VERSION) throw damaged()
                if (version > CODE_PLAINTEXT_VERSION) throw VaultException(NEWER_VAULT)
                if (value.has("meta") && value.opt("meta") !is JSONObject) throw damaged()
                value.opt("entries") as? JSONArray ?: throw damaged()
            }

            else -> throw damaged()
        }
    }

    internal fun parseSaved(text: String): List<SavedPassword> {
        val array = entriesArray(text)
        val saved = mutableListOf<SavedPassword>()
        val used = mutableSetOf<String>()
        for (index in 0 until array.length()) {
            val obj = array.getJSONObject(index)
            val item = entryFromJson(obj)
            if (item.name !in used) {
                used.add(item.name)
                saved.add(item)
            }
        }
        // Names that differ only in letter case, from older versions or other apps, are renamed.
        return distinctNames(saved)
    }

    private fun entryFromJson(obj: JSONObject): SavedPassword {
        val name = obj.optString("name", "")
        val password = obj.optString("password", "")
        if (name.isEmpty() || !obj.has("password")) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
        val extras = mutableMapOf<String, Any?>()
        val keys = obj.keys()
        while (keys.hasNext()) {
            val key = keys.next()
            if (key !in KNOWN_ENTRY_KEYS) {
                extras[key] = obj.get(key)
            }
        }
        return normalizeEntry(
            SavedPassword(
                name = name,
                password = password,
                username = obj.optString("username", ""),
                url = obj.optString("url", ""),
                notes = obj.optString("notes", ""),
                category = obj.optString("category", ""),
                favorite = obj.optBoolean("favorite", false),
                archived = obj.optBoolean("archived", false),
                created = obj.optString("created", ""),
                modified = obj.optString("modified", ""),
                lastUsed = obj.optString("last_used", ""),
                history = historyFromJson(obj.optJSONArray("history")),
                extras = extras
            ),
            anyLength = true
        )
    }

    private fun historyFromJson(array: JSONArray?): List<PasswordRevision> {
        if (array == null) return emptyList()
        val revisions = mutableListOf<PasswordRevision>()
        for (index in 0 until array.length()) {
            val row = array.optJSONObject(index) ?: continue
            val password = row.optString("password", "")
            if (password.isEmpty()) continue
            val secret = try {
                passwordLine(password)
            } catch (_: VaultException) {
                continue
            }
            if (revisions.any { it.password == secret }) continue
            revisions.add(PasswordRevision(secret, row.optString("replaced_at", "").trim()))
            if (revisions.size >= MAX_PASSWORD_HISTORY) break
        }
        return revisions
    }

    private val KNOWN_ENTRY_KEYS = setOf(
        "name", "password", "username", "url", "notes", "category", "favorite", "archived", "created", "modified", "history", "last_used"
    )
}

private fun ByteArray.startsWith(prefix: ByteArray): Boolean {
    if (size < prefix.size) return false
    return prefix.indices.all { this[it] == prefix[it] }
}
