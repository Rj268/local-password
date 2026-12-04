package app.localpassword

import java.io.File
import java.nio.file.Files
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

class VaultBackupsTest {
    private lateinit var folder: File
    private val day = 24L * 60 * 60 * 1000

    // 2026-12-04T10:30:15.123Z
    private val now = 1_796_380_215_123L

    @BeforeEach
    fun setUp() {
        folder = Files.createTempDirectory("backups").toFile()
    }

    @AfterEach
    fun tearDown() {
        folder.deleteRecursively()
    }

    private fun vault(keys: Byte, body: Byte) = "LPV2".toByteArray() + ByteArray(44 + 120) { keys } + ByteArray(40) { body }

    @Test
    fun namesMatchTheDesktopBackups() {
        val saved = VaultBackups.save(folder, vault(1, 1), VaultBackups.DAILY, now)
        assertEquals("saved-20261204T103015123000Z-auto.vault", saved.name)
        // A backup the desktop app made, copied over, is listed and kept apart from daily copies.
        File(folder, "saved-20261205T080000000001Z-before-import.vault").writeBytes(vault(1, 2))
        val listed = VaultBackups.list(folder)
        assertEquals(listOf(false, true), listed.map { it.daily })
        File(folder, "notes.txt").writeText("ignored")
        assertEquals(2, VaultBackups.list(folder).size)
    }

    @Test
    fun eachKindKeepsItsOwnLastTenAndIdenticalCopiesAreSkipped() {
        repeat(VaultBackups.MAX_BACKUPS + 3) { index ->
            VaultBackups.save(folder, vault(1, index.toByte()), VaultBackups.DAILY, now + index * day)
            VaultBackups.save(folder, vault(1, (index + 50).toByte()), VaultBackups.BEFORE_IMPORT, now + index * day + 1)
        }
        val listed = VaultBackups.list(folder)
        assertEquals(VaultBackups.MAX_BACKUPS, listed.count { it.daily })
        assertEquals(VaultBackups.MAX_BACKUPS, listed.count { !it.daily })
        val newest = listed.first { it.daily }
        assertEquals(newest.file, VaultBackups.save(folder, newest.file.readBytes(), VaultBackups.DAILY, now + 100 * day))
    }

    @Test
    fun aDailyCopyIsDueOncePerDay() {
        assertTrue(VaultBackups.dailyDue(folder, now))
        VaultBackups.save(folder, vault(1, 1), VaultBackups.DAILY, now)
        assertFalse(VaultBackups.dailyDue(folder, now + day - 1))
        assertTrue(VaultBackups.dailyDue(folder, now + day))
        // A copy taken before an import does not count as the daily copy.
        VaultBackups.save(folder, vault(1, 2), VaultBackups.BEFORE_IMPORT, now + day)
        assertTrue(VaultBackups.dailyDue(folder, now + day))
    }

    @Test
    fun aNewPassphraseRemovesOnlyThisVaultsBackups() {
        VaultBackups.save(folder, vault(1, 1), VaultBackups.DAILY, now)
        VaultBackups.save(folder, vault(1, 2), VaultBackups.BEFORE_IMPORT, now + 1)
        val other = VaultBackups.save(folder, vault(9, 3), VaultBackups.BEFORE_MERGE, now + 2)
        assertEquals(2, VaultBackups.removeSealedLike(folder, vault(1, 7)))
        assertEquals(listOf(other), VaultBackups.list(folder).map { it.file })
    }

    @Test
    fun theDesktopKeepsTheSameCountAndNaming() {
        val desktop = File("../../vault_store.py").readText()
        assertTrue(desktop.contains("MAX_VAULT_BACKUPS = ${VaultBackups.MAX_BACKUPS}"))
        assertTrue(desktop.contains("VAULT_BACKUP_PREFIX = \"saved-\"") && desktop.contains("VAULT_BACKUP_DAILY_TAG = \"auto\""))
        assertTrue(desktop.contains("VAULT_BACKUP_STAMP_FORMAT = \"%Y%m%dT%H%M%S%fZ\""))
    }
}
