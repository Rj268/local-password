package app.localpassword

import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertSame
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class VaultWriterTest {
    private val computeThreads = Executors.newSingleThreadExecutor { Thread(it, "test-compute") }
    private val ioThreads = Executors.newSingleThreadExecutor { Thread(it, "test-io") }
    private val compute = computeThreads.asCoroutineDispatcher()
    private val io = ioThreads.asCoroutineDispatcher()

    @Volatile private var open: OpenVault? = vault(listOf(entry("Mail")))
    private val written = Collections.synchronizedList(mutableListOf<String>())
    private var published = 0
    private var onWrite: () -> Unit = {}
    private var onRead: () -> Unit = {}

    private val writer = VaultWriter(
        current = { open },
        publish = {
            open = it
            published++
        },
        read = {
            onRead()
            "file".toByteArray()
        },
        write = { blob ->
            onWrite()
            written += String(blob)
        },
        seal = { _, items -> items.joinToString(",") { it.name }.toByteArray() },
        compute = compute,
        io = io
    )

    @AfterEach
    fun stopThreads() {
        computeThreads.shutdownNow()
        ioThreads.shutdownNow()
    }

    @Test
    fun concurrentChangesEachStartFromThePreviousResult() = runBlocking {
        onWrite = { Thread.sleep(1) }
        (1..40).map { index ->
            async(Dispatchers.Default) { writer.update { items -> items + entry("Site $index") } }
        }.awaitAll()
        val names = open!!.items.map { it.name }
        assertEquals(41, names.size)
        assertEquals((1..40).map { "Site $it" }.toSet() + "Mail", names.toSet())
        assertEquals(40, written.size)
        assertEquals(41, written.last().split(",").size)
    }

    @Test
    fun repeatedTogglesUseTheLatestEntry() = runBlocking {
        repeat(3) {
            writer.update { items ->
                val latest = VaultWriter.entryNamed(items, "Mail")
                items.map { if (it.name == latest.name) it.copy(favorite = !latest.favorite) else it }
            }
        }
        assertTrue(open!!.items.single().favorite)
    }

    @Test
    fun lockingDuringAWriteKeepsTheVaultLocked() = runBlocking {
        onWrite = { open = null }
        val result = writer.update { items -> items + entry("New") }
        assertNull(result)
        assertNull(open)
        assertEquals(0, published)
        assertEquals(listOf("Mail,New"), written)
    }

    @Test
    fun aRejectedChangeWritesNothingAndReleasesTheLock() = runBlocking {
        assertThrows(VaultException::class.java) {
            runBlocking {
                writer.update { items ->
                    VaultWriter.entryNamed(items, "Gone")
                    items
                }
            }
        }
        assertTrue(written.isEmpty())
        assertEquals(listOf("Mail", "Next"), writer.update { it + entry("Next") }!!.map { it.name })
    }

    @Test
    fun nothingIsWrittenWhenNoVaultIsOpen() = runBlocking {
        open = null
        assertNull(writer.update { it + entry("New") })
        assertTrue(written.isEmpty())
    }

    @Test
    fun sealingAndWritingLeaveTheCallerThread() = runBlocking {
        val threads = Collections.synchronizedMap(mutableMapOf<String, String>())
        val tracked = VaultWriter(
            current = { open },
            publish = { open = it },
            read = { ByteArray(0) },
            write = { threads["write"] = Thread.currentThread().name },
            seal = { _, _ ->
                threads["seal"] = Thread.currentThread().name
                ByteArray(0)
            },
            compute = compute,
            io = io
        )
        tracked.update {
            threads["change"] = Thread.currentThread().name
            it
        }
        assertEquals("test-compute", threads["change"]?.substringBefore(" @"))
        assertEquals("test-compute", threads["seal"]?.substringBefore(" @"))
        assertEquals("test-io", threads["write"]?.substringBefore(" @"))
    }

    @Test
    fun readsWaitForAWriteInProgress() = runBlocking {
        val writing = CountDownLatch(1)
        val release = CountDownLatch(1)
        val order = Collections.synchronizedList(mutableListOf<String>())
        onWrite = {
            writing.countDown()
            release.await(5, TimeUnit.SECONDS)
            order += "write"
        }
        val change = launch(Dispatchers.Default) { writer.update { it + entry("New") } }
        assertTrue(writing.await(5, TimeUnit.SECONDS))
        onRead = { order += "read" }
        val read = async(Dispatchers.Default) { writer.readFile() }
        Thread.sleep(50)
        assertTrue(order.isEmpty())
        release.countDown()
        change.join()
        read.await()
        assertEquals(listOf("write", "read"), order)
    }

    @Test
    fun rekeyUsesLatestItemsAndPublishesWhileStillOpen() = runBlocking {
        writer.update { it + entry("Bank") }
        val result = writer.rekey { items -> "rekeyed".toByteArray() to vault(items!!) }
        assertTrue(result.published)
        assertSame(result.vault, open)
        assertEquals(listOf("Mail", "Bank"), open!!.items.map { it.name })
        assertEquals("rekeyed", written.last())
    }

    @Test
    fun rekeyMovesTheSyncCopiesBeforeAnyoneSeesTheNewKey() = runBlocking {
        val before = open
        var moved: Pair<OpenVault?, OpenVault>? = null
        val move: suspend (OpenVault?, OpenVault) -> Unit = { old, new ->
            assertEquals("rekeyed", written.last(), "the vault file comes first")
            assertSame(before, open, "not published yet, so no sync uses the new key")
            moved = old to new
        }
        val result = writer.rekey(moveCopies = move) { items -> "rekeyed".toByteArray() to vault(items!!) }
        assertSame(before, moved!!.first)
        assertSame(result.vault, moved!!.second)
        assertSame(result.vault, open)
        open = null
        writer.rekey(moveCopies = { old, _ -> assertNull(old, "locked") }) { "rekeyed".toByteArray() to vault(emptyList()) }
        Unit
    }

    @Test
    fun rekeyIsNotPublishedWhenLockedMeanwhile() = runBlocking {
        onWrite = { open = null }
        val result = writer.rekey { items -> ByteArray(0) to vault(items!!) }
        assertFalse(result.published)
        assertNull(open)
    }

    private inner class SharedFile {
        @Volatile var names = "Mail"

        fun writer(holder: Array<OpenVault?>) = VaultWriter(
            current = { holder[0] },
            publish = { holder[0] = it },
            read = { names.toByteArray() },
            write = { names = String(it) },
            seal = { _, items -> items.joinToString(",") { it.name }.toByteArray() },
            latest = { _, blob -> String(blob).split(",").map(::entry) },
            compute = compute,
            io = io
        )
    }

    @Test
    fun aChangeFromAnotherWriterIsKeptByTheNextChange() = runBlocking {
        val file = SharedFile()
        val app = arrayOf<OpenVault?>(vault(listOf(entry("Mail"))))
        val autofill = arrayOf<OpenVault?>(vault(listOf(entry("Mail"))))
        file.writer(autofill).update { it + entry("Shop") }
        file.writer(app).update { it + entry("Bank") }
        assertEquals("Mail,Shop,Bank", file.names)
        assertEquals(listOf("Mail", "Shop", "Bank"), app[0]!!.items.map { it.name })
    }

    @Test
    fun refreshShowsWhatAnotherWriterSaved() = runBlocking {
        val file = SharedFile()
        val app = arrayOf<OpenVault?>(vault(listOf(entry("Mail"))))
        val appWriter = file.writer(app)
        file.writer(arrayOf(vault(listOf(entry("Mail"))))).update { it + entry("Shop") }
        assertTrue(appWriter.refresh())
        assertEquals(listOf("Mail", "Shop"), app[0]!!.items.map { it.name })
        app[0] = null
        assertFalse(appWriter.refresh())
    }

    @Test
    fun aFileFromOtherKeysIsIgnoredAndTheOpenItemsAreUsed() = runBlocking {
        assertFalse(writer.refresh())
        assertEquals(listOf("Mail", "Next"), writer.update { it + entry("Next") }!!.map { it.name })
    }

    @Test
    fun syncStartsFromTheFileAndWritesOnlyWhenItemsChanged() = runBlocking {
        val file = SharedFile()
        val app = arrayOf<OpenVault?>(vault(listOf(entry("Mail"))))
        val appWriter = file.writer(app)
        file.writer(arrayOf(vault(listOf(entry("Mail"))))).update { it + entry("Shop") }

        var seen = emptyList<String>()
        assertEquals(
            "checked",
            appWriter.sync { open ->
                seen = open.items.map { it.name }
                null to "checked"
            }
        )
        assertEquals(listOf("Mail", "Shop"), seen)
        assertEquals("Mail,Shop", file.names)

        assertEquals(3, appWriter.sync { open -> (open.items + entry("Bank")) to 3 })
        assertEquals("Mail,Shop,Bank", file.names)
        assertEquals(listOf("Mail", "Shop", "Bank"), app[0]!!.items.map { it.name })

        app[0] = null
        assertNull(appWriter.sync { _ -> null to "locked" })
    }

    @Test
    fun aFailedSyncWriteThrowsAndPublishesNothing() = runBlocking {
        onWrite = { throw VaultException("disk full") }
        assertThrows(VaultException::class.java) {
            runBlocking { writer.sync { open -> (open.items + entry("Bank")) to Unit } }
        }
        assertEquals(0, published)
        assertEquals(listOf("Mail"), open!!.items.map { it.name })
    }

    @Test
    fun aSaveWaitsForARunningSync() = runBlocking {
        val inside = CountDownLatch(1)
        val release = CountDownLatch(1)
        val order = Collections.synchronizedList(mutableListOf<String>())
        val syncing = launch(Dispatchers.Default) {
            writer.sync { open ->
                inside.countDown()
                release.await(5, TimeUnit.SECONDS)
                order += "sync"
                (open.items + entry("Synced")) to Unit
            }
        }
        assertTrue(inside.await(5, TimeUnit.SECONDS))
        val saving = async(Dispatchers.Default) {
            writer.update { items ->
                order += "save"
                items + entry("Saved")
            }
        }
        Thread.sleep(50)
        release.countDown()
        syncing.join()
        saving.await()
        assertEquals(listOf("sync", "save"), order)
        assertEquals(listOf("Mail", "Synced", "Saved"), open!!.items.map { it.name })
    }

    @Test
    fun rememberedStampsWaitForTheNextWrite() = runBlocking {
        val seen = mutableListOf<List<SavedPassword>>()
        val stamping = VaultWriter(
            current = { open },
            publish = { open = it },
            read = { "file".toByteArray() },
            write = { blob -> written += String(blob) },
            seal = { _, items ->
                seen += items
                items.joinToString(",") { it.name }.toByteArray()
            },
            compute = compute,
            io = io
        )
        stamping.remember("Mail", "2026-12-01T10:00:00Z")
        assertTrue(written.isEmpty(), "remembering writes nothing")
        assertTrue(stamping.hasPendingLastUsed)
        stamping.update { it + entry("Bank") }
        assertEquals("2026-12-01T10:00:00Z", seen.last().first { it.name == "Mail" }.lastUsed)
        assertEquals("2026-12-01T10:00:00Z", open!!.items.first { it.name == "Mail" }.lastUsed)
        assertFalse(stamping.hasPendingLastUsed)
        assertFalse(stamping.flush(), "nothing left to flush")
    }

    @Test
    fun flushWritesStampsIntoTheVaultThatWasOpenEvenAfterLocking() = runBlocking {
        val before = open!!
        writer.remember("Mail", "2026-12-01T10:00:00Z")
        writer.remember("Mail", "2026-12-01T09:00:00Z")
        open = null
        assertTrue(writer.flush(before))
        assertEquals(listOf("Mail"), written)
        assertEquals(0, published, "a locked vault stays locked")
        assertFalse(writer.hasPendingLastUsed)
    }

    @Test
    fun nothingWritesAfterTheVaultIsDeleted() = runBlocking {
        val before = open!!
        writer.remember("Mail", "2026-12-01T10:00:00Z")
        open = null
        assertEquals("gone", writer.delete { "gone" })
        assertFalse(writer.flush(before), "a waiting last-used save must not bring the vault back")
        assertNull(writer.update { it })
        assertTrue(written.isEmpty())
    }

    @Test
    fun deletingNeedsTheWholeWordInAnyCase() {
        assertTrue(confirmsDeletion(" delete ", "DELETE"))
        assertTrue(confirmsDeletion("ELIMINAR", "ELIMINAR"))
        assertFalse(confirmsDeletion("", "DELETE"))
        assertFalse(confirmsDeletion("delet", "DELETE"))
    }

    @Test
    fun anOlderStampDoesNotReplaceANewerOne() {
        val items = listOf(entry("Mail").copy(lastUsed = "2026-12-02T00:00:00Z"), entry("Bank"))
        val stamped = VaultWriter.withStamps(items, mapOf("Mail" to "2026-12-01T00:00:00Z", "Bank" to "2026-12-01T00:00:00Z"))
        assertEquals(listOf("2026-12-02T00:00:00Z", "2026-12-01T00:00:00Z"), stamped.map { it.lastUsed })
    }

    @Test
    fun entryNamedReportsAMissingEntry() {
        val error = assertThrows(VaultException::class.java) { VaultWriter.entryNamed(emptyList(), "Mail") }
        assertEquals("That login is gone.", error.message)
    }

    private fun entry(name: String) = SavedPassword(name = name, password = "Synthetic-$name-42!")

    private fun vault(items: List<SavedPassword>) = OpenVault(
        items = items,
        dek = ByteArray(32),
        n = 2,
        r = 1,
        p = 1,
        passphraseSalt = ByteArray(16),
        recoverySalt = ByteArray(16),
        passphraseWrap = ByteArray(48),
        recoveryWrap = ByteArray(48)
    )
}
