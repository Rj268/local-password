package app.localpassword

import android.content.Context
import android.util.AtomicFile
import java.io.File
import java.io.IOException

/** Serializes access to the app-private encrypted vault and recovers an interrupted write. */
internal object VaultFileStore {
    private val lock = Any()

    fun file(context: Context): File = File(context.filesDir, VAULT_FILE_NAME)

    fun exists(context: Context): Boolean = synchronized(lock) {
        val file = file(context)
        file.isFile || File(file.path + BACKUP_SUFFIX).isFile
    }

    @Throws(VaultException::class)
    fun read(context: Context): ByteArray = synchronized(lock) {
        try {
            AtomicFile(file(context)).openRead().use { it.readBytes() }
        } catch (_: IOException) {
            throw VaultException(context.getString(R.string.could_not_read_the_saved_vault_file))
        }
    }

    @Throws(VaultException::class)
    fun write(context: Context, bytes: ByteArray) = synchronized(lock) {
        // The first change each day keeps a copy of the vault as it was (VaultBackups).
        val backups = VaultBackups.directory(context.filesDir)
        if (file(context).isFile && VaultBackups.dailyDue(backups, System.currentTimeMillis())) {
            try {
                VaultBackups.save(backups, AtomicFile(file(context)).openRead().use { it.readBytes() })
            } catch (_: IOException) {
            }
        }
        val atomicFile = AtomicFile(file(context))
        var stream: java.io.FileOutputStream? = null
        try {
            stream = atomicFile.startWrite()
            stream.write(bytes)
            stream.fd.sync()
            atomicFile.finishWrite(stream)
            stream = null
            // Some platform versions log a failed rename rather than throwing.
            val stored = atomicFile.openRead().use { it.readBytes() }
            val matches = stored.contentEquals(bytes)
            stored.fill(0)
            if (!matches) throw IOException("Vault commit verification failed")
        } catch (_: IOException) {
            stream?.let(atomicFile::failWrite)
            throw VaultException(context.getString(R.string.could_not_confirm_the_vault_was_saved))
        }
    }

    /**
     * Keeps a copy of the vault as it is now, before an import, merge or CSV import replaces or changes it.
     * Without that copy nothing may be changed, so a failure is an error to show.
     */
    @Throws(VaultException::class)
    fun backup(context: Context, reason: String) = synchronized(lock) {
        if (!exists(context)) return@synchronized
        try {
            VaultBackups.save(VaultBackups.directory(context.filesDir), AtomicFile(file(context)).openRead().use { it.readBytes() }, reason)
        } catch (_: IOException) {
            throw VaultException(context.getString(R.string.could_not_back_up_the_vault))
        }
    }

    /** Removes the backups that the previous passphrase and recovery key would still open. */
    fun removeBackupsSealedLike(context: Context, previous: ByteArray) = synchronized(lock) {
        VaultBackups.removeSealedLike(VaultBackups.directory(context.filesDir), previous)
    }

    /** Deletes the automatic backups, then the vault. Returns whether every file is gone. */
    fun delete(context: Context): Boolean = synchronized(lock) {
        val backupsGone = VaultBackups.directory(context.filesDir).deleteRecursively()
        AtomicFile(file(context)).delete()
        backupsGone && !exists(context)
    }

    private const val VAULT_FILE_NAME = "saved.vault"
    private const val BACKUP_SUFFIX = ".bak"
}
