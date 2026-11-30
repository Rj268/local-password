package app.localpassword

import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * The one path that reads and changes the saved vault file.
 *
 * Changes run one at a time, and each starts from the vault the previous change
 * left, so quick edits cannot overwrite each other. Sealing runs on [compute] and
 * file access on [io]. A result is published only while the vault that was open
 * when the change started is still open, so locking during a write keeps the app
 * locked; the write itself still lands and shows after the next unlock.
 */
internal class VaultWriter(
    private val current: () -> OpenVault?,
    private val publish: (OpenVault) -> Unit,
    private val read: () -> ByteArray,
    private val write: (ByteArray) -> Unit,
    private val seal: (OpenVault, List<SavedPassword>) -> ByteArray = Vault::seal,
    private val compute: CoroutineDispatcher = Dispatchers.Default,
    private val io: CoroutineDispatcher = Dispatchers.IO,
) {
    private val mutex = Mutex()

    /**
     * Applies [change] to the latest saved items, then seals, writes, and publishes.
     * Returns the new items, or null when no vault is open or it was closed before
     * the write finished. [change] may throw [VaultException]; nothing is written then.
     */
    suspend fun update(change: (List<SavedPassword>) -> List<SavedPassword>): List<SavedPassword>? =
        mutex.withLock {
            val open = current() ?: return@withLock null
            val next = withContext(compute) { change(open.items) }
            val blob = withContext(compute) { seal(open, next) }
            withContext(io) { write(blob) }
            if (current() !== open) return@withLock null
            publish(open.copy(items = next))
            next
        }

    /**
     * Writes a vault with new keys, built by [build] from the latest open items (null
     * when locked). Publishes it unless the open vault changed meanwhile, and returns
     * it either way so the caller can finish or wipe it.
     */
    suspend fun rekey(build: (List<SavedPassword>?) -> Pair<ByteArray, OpenVault>): Rekeyed =
        mutex.withLock {
            val before = current()
            val (blob, fresh) = withContext(compute) { build(before?.items) }
            withContext(io) { write(blob) }
            val published = current() === before
            if (published) publish(fresh)
            Rekeyed(fresh, published)
        }

    /** Reads the vault file once no change is in progress. */
    suspend fun readFile(): ByteArray = mutex.withLock { withContext(io) { read() } }

    /** Writes [blob] as the whole vault file once no change is in progress. */
    suspend fun writeFile(blob: ByteArray) = mutex.withLock { withContext(io) { write(blob) } }

    data class Rekeyed(val vault: OpenVault, val published: Boolean)

    companion object {
        /** The entry named [name] in [items], as the latest change left it. */
        fun entryNamed(items: List<SavedPassword>, name: String): SavedPassword =
            items.firstOrNull { it.name == name } ?: throw VaultException(VaultText.text("That saved password is gone."))
    }
}
