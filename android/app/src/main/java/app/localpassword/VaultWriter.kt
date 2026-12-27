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
 * left, so quick edits cannot overwrite each other. Every writer in the process
 * shares one lock, and with [latest] each change starts from the vault file, so a
 * login saved from Autofill is not lost when the app saves next. Sealing runs on [compute] and
 * file access on [io]. A result is published only while the vault that was open
 * when the change started is still open, so locking during a write keeps the app
 * locked; the write itself still lands and shows after the next unlock.
 *
 * Last-used stamps from copying are kept with [remember] instead of being written
 * one by one; every write, and [flush], adds them to what it saves.
 */
internal class VaultWriter(
    private val current: () -> OpenVault?,
    private val publish: (OpenVault) -> Unit,
    private val read: () -> ByteArray,
    private val write: (ByteArray) -> Unit,
    private val seal: (OpenVault, List<SavedPassword>) -> ByteArray = Vault::seal,
    /** The items in [ByteArray] when it is the open vault's file sealed with the same keys, else null. */
    private val latest: (OpenVault, ByteArray) -> List<SavedPassword>? = { _, _ -> null },
    private val compute: CoroutineDispatcher = Dispatchers.Default,
    private val io: CoroutineDispatcher = Dispatchers.IO
) {
    private val mutex = fileLock

    // Entry name to last-used stamp, not yet written.
    private val pendingLastUsed = linkedMapOf<String, String>()

    /** Keeps a last-used stamp for the next write; nothing is written now. */
    fun remember(name: String, stamp: String) = synchronized(pendingLastUsed) {
        if (stamp > pendingLastUsed[name].orEmpty()) pendingLastUsed[name] = stamp
    }

    /** True while stamps from [remember] wait for a write. */
    val hasPendingLastUsed: Boolean
        get() = synchronized(pendingLastUsed) { pendingLastUsed.isNotEmpty() }

    private fun pendingStamps(): Map<String, String> = synchronized(pendingLastUsed) { pendingLastUsed.toMap() }

    // Forget the stamps a write saved, unless a newer copy replaced one meanwhile.
    private fun saved(stamps: Map<String, String>) = synchronized(pendingLastUsed) {
        for ((name, stamp) in stamps) {
            if (pendingLastUsed[name] == stamp) pendingLastUsed.remove(name)
        }
    }

    private suspend fun fromFile(open: OpenVault): OpenVault {
        val blob = try {
            withContext(io) { read() }
        } catch (_: VaultException) {
            return open
        }
        return try {
            withContext(compute) { latest(open, blob) }?.let { open.copy(items = it) } ?: open
        } finally {
            blob.fill(0)
        }
    }

    /**
     * Applies [change] to the latest saved items, then seals, writes, and publishes.
     * Returns the new items, or null when no vault is open or it was closed before
     * the write finished. [change] may throw [VaultException]; nothing is written then.
     */
    suspend fun update(change: (List<SavedPassword>) -> List<SavedPassword>): List<SavedPassword>? = mutex.withLock {
        val open = current() ?: return@withLock null
        val stamps = pendingStamps()
        val base = fromFile(open)
        val next = withContext(compute) { change(withStamps(base.items, stamps)) }
        val blob = withContext(compute) { seal(open, next) }
        withContext(io) { write(blob) }
        saved(stamps)
        if (current() !== open) return@withLock null
        publish(open.copy(items = next))
        next
    }

    /**
     * Writes a vault with new keys, built by [build] from the latest open items (null
     * when locked). Publishes it unless the open vault changed meanwhile, and returns
     * it either way so the caller can finish or wipe it. [moveCopies] gets the old vault
     * (null when locked) and the new one once the file is written, before a sync can run.
     */
    suspend fun rekey(
        moveCopies: suspend (OpenVault?, OpenVault) -> Unit = { _, _ -> },
        build: (List<SavedPassword>?) -> Pair<ByteArray, OpenVault>
    ): Rekeyed = mutex.withLock {
        val before = current()
        val stamps = pendingStamps()
        val base = before?.let { fromFile(it) }
        val (blob, fresh) = withContext(compute) { build(base?.items?.let { withStamps(it, stamps) }) }
        withContext(io) { write(blob) }
        if (base != null) saved(stamps)
        moveCopies(before, fresh)
        val published = current() === before
        if (published) publish(fresh)
        Rekeyed(fresh, published)
    }

    /**
     * Runs [merge] on [io] with the latest saved vault while no other change can start,
     * then writes and publishes the items it returns; null items leave the file alone.
     * Returns the second value, or null when no vault is open. A failed write throws,
     * so the caller can tell the merge was not kept.
     */
    suspend fun <T> sync(merge: (OpenVault) -> Pair<List<SavedPassword>?, T>): T? = mutex.withLock {
        val open = current() ?: return@withLock null
        val stamps = pendingStamps()
        val base = fromFile(open).let { it.copy(items = withStamps(it.items, stamps)) }
        val (next, result) = withContext(io) { merge(base) }
        if (next != null) {
            val blob = withContext(compute) { seal(open, next) }
            withContext(io) { write(blob) }
            saved(stamps)
            if (current() === open) publish(open.copy(items = next))
        }
        result
    }

    /**
     * Writes stamps kept by [remember] into [open]'s vault (by default the open one,
     * or the vault that was open when the app locked). Returns true when it wrote.
     */
    suspend fun flush(open: OpenVault? = current()): Boolean = mutex.withLock {
        if (open == null) return@withLock false
        val stamps = pendingStamps()
        if (stamps.isEmpty()) return@withLock false
        val base = fromFile(open)
        val next = withStamps(base.items, stamps)
        val blob = withContext(compute) { seal(open, next) }
        withContext(io) { write(blob) }
        saved(stamps)
        if (current() === open) publish(open.copy(items = next))
        true
    }

    /**
     * Shows changes another writer in this process saved, such as a login saved from
     * Autofill. Returns true when the open vault was replaced with the file's items.
     */
    suspend fun refresh(): Boolean = mutex.withLock {
        val open = current() ?: return@withLock false
        val fresh = fromFile(open)
        if (fresh === open || current() !== open) return@withLock false
        publish(fresh)
        true
    }

    /** Reads the vault file once no change is in progress. */
    suspend fun readFile(): ByteArray = mutex.withLock { withContext(io) { read() } }

    /** Writes [blob] as the whole vault file once no change is in progress. */
    suspend fun writeFile(blob: ByteArray) = mutex.withLock { withContext(io) { write(blob) } }

    /**
     * Runs [remove] once no change is in progress and drops the stamps kept by [remember],
     * so a save that was waiting cannot bring a deleted vault back.
     */
    suspend fun <T> delete(remove: () -> T): T = mutex.withLock {
        synchronized(pendingLastUsed) { pendingLastUsed.clear() }
        withContext(io) { remove() }
    }

    data class Rekeyed(val vault: OpenVault, val published: Boolean)

    companion object {
        private val fileLock = Mutex()

        /** [items] with each stamp in [stamps] that is newer than the entry's own last-used. */
        fun withStamps(items: List<SavedPassword>, stamps: Map<String, String>): List<SavedPassword> = if (stamps.isEmpty()) {
            items
        } else {
            items.map { item ->
                val stamp = stamps[item.name]
                if (stamp != null && stamp > item.lastUsed) item.copy(lastUsed = stamp) else item
            }
        }

        /** The entry named [name] in [items], as the latest change left it. */
        fun entryNamed(items: List<SavedPassword>, name: String): SavedPassword =
            items.firstOrNull { it.name == name } ?: throw VaultException(VaultText.text("That login is gone."))
    }
}
