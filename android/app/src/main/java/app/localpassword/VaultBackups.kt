package app.localpassword

import java.io.File
import java.io.IOException
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException

/**
 * Automatic encrypted backups of the vault file, kept in app-private storage.
 *
 * The same rules and file names as the desktop app (vault_store.py): a daily copy the first time
 * the vault changes each day, and a copy before every import, merge or CSV import. The last
 * [MAX_BACKUPS] of each kind are kept. The bytes are copied unchanged, so a backup opens with the
 * passphrase or recovery key that sealed it; changing the passphrase removes this vault's backups.
 * Uninstalling the app deletes them with the vault, so they are not a substitute for Export vault.
 */
object VaultBackups {
    const val MAX_BACKUPS = 10
    const val DAILY = "auto"
    const val BEFORE_IMPORT = "before-import"
    const val BEFORE_MERGE = "before-merge"
    const val BEFORE_CSV_IMPORT = "before-csv-import"
    private const val DIRECTORY = "backups"
    private const val PREFIX = "saved-"
    private const val SUFFIX = ".vault"
    private const val DAY_MILLIS = 24L * 60 * 60 * 1000
    private const val WRAP_LEN = 60
    private val stamp = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmssSSSSSS'Z'").withZone(ZoneOffset.UTC)

    data class Backup(val file: File, val millis: Long, val daily: Boolean)

    fun directory(filesDir: File) = File(filesDir, DIRECTORY)

    /** Backups, newest first. Files that do not follow the naming are left alone. */
    fun list(directory: File): List<Backup> = (directory.listFiles() ?: emptyArray())
        .mapNotNull { file -> parse(file) }
        .sortedByDescending { it.millis }

    private fun parse(file: File): Backup? {
        val name = file.name
        if (!file.isFile || !name.startsWith(PREFIX) || !name.endsWith(SUFFIX)) return null
        val parts = name.removePrefix(PREFIX).removeSuffix(SUFFIX).split("-", limit = 2)
        val millis = try {
            Instant.from(stamp.parse(parts[0])).toEpochMilli()
        } catch (_: DateTimeParseException) {
            return null
        }
        return Backup(file, millis, parts.size == 1 || parts[1] == DAILY)
    }

    fun dailyDue(directory: File, nowMillis: Long): Boolean {
        val newest = list(directory).firstOrNull { it.daily } ?: return true
        return nowMillis - newest.millis >= DAY_MILLIS
    }

    /** Copies [blob] in and prunes the oldest of the same kind. Skips a copy identical to the newest. */
    @Throws(IOException::class)
    fun save(directory: File, blob: ByteArray, reason: String = DAILY, nowMillis: Long = System.currentTimeMillis()): File {
        val tag = reason.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-').ifEmpty { DAILY }
        val daily = tag == DAILY
        val existing = list(directory).filter { it.daily == daily }
        existing.firstOrNull()?.let { newest -> if (newest.file.readBytes().contentEquals(blob)) return newest.file }
        if (!directory.isDirectory && !directory.mkdirs()) throw IOException(directory.path)
        val target = File(directory, "$PREFIX${stamp.format(Instant.ofEpochMilli(nowMillis))}-$tag$SUFFIX")
        val temporary = File(directory, target.name + ".tmp")
        try {
            temporary.writeBytes(blob)
            if (!temporary.renameTo(target)) throw IOException(target.path)
        } finally {
            temporary.delete() // Still there only when the copy failed.
        }
        list(directory).filter { it.daily == daily }.drop(MAX_BACKUPS).forEach { it.file.delete() }
        return target
    }

    /** Deletes backups sealed with the same key material as [previous]; backups of other vaults stay. */
    fun removeSealedLike(directory: File, previous: ByteArray): Int {
        val section = keySection(previous) ?: return 0
        return list(directory).count { backup ->
            val sameKeys = try {
                keySection(backup.file.readBytes())?.contentEquals(section) == true
            } catch (_: IOException) {
                false
            }
            sameKeys && backup.file.delete()
        }
    }

    private fun keySection(blob: ByteArray): ByteArray? {
        val size = when {
            blob.startsWithMagic("LPV2") -> 48 + WRAP_LEN + WRAP_LEN
            blob.startsWithMagic("LPV1") -> 32
            else -> return null
        }
        return if (blob.size > size) blob.copyOfRange(0, size) else null
    }
}
