package app.localpassword

import java.io.File
import java.nio.file.Files
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

class ActivityLogTest {
    private lateinit var folder: File
    private lateinit var file: File

    @BeforeEach
    fun setUp() {
        folder = Files.createTempDirectory("activity").toFile()
        file = File(folder, ActivityLog.FILE_NAME)
    }

    @AfterEach
    fun tearDown() {
        folder.deleteRecursively()
    }

    @Test
    fun aLineHoldsOnlyTheEventItsCountsAndTheTime() {
        // The same line the desktop app writes for the same sync (tests/test_support.py).
        val line = ActivityLog.entry("sync", mapOf("added" to 2, "removed" to 0, "conflicts" to 1), 1_796_380_215_123L)
        assertEquals("{\"time\":\"2026-12-04T10:30:15Z\",\"event\":\"sync\",\"added\":2,\"conflicts\":1}", line)
    }

    @Test
    fun unknownEventsAndCountsAreRefused() {
        assertThrows(IllegalArgumentException::class.java) { ActivityLog.entry("opened", emptyMap(), 0) }
        assertThrows(IllegalArgumentException::class.java) { ActivityLog.entry("sync", mapOf("name" to 1), 0) }
        assertThrows(IllegalArgumentException::class.java) { ActivityLog.entry("sync", mapOf("added" to -1), 0) }
    }

    @Test
    fun linesAreTrimmedAndClearedWithTheSetting() {
        repeat(ActivityLog.MAX_RECORDS + 5) { ActivityLog.note(file, "import_csv", mapOf("added" to 1)) }
        assertEquals(ActivityLog.MAX_RECORDS, ActivityLog.read(file).size)
        ActivityLog.clear(file)
        assertFalse(file.exists())
        assertTrue(ActivityLog.read(file).isEmpty())
    }

    @Test
    fun theDesktopAndAndroidKnowTheSameEventsAndCounts() {
        val desktop = File("../../activity_log.py").readText()
        for (name in ActivityLog.EVENTS + ActivityLog.COUNTS) {
            assertTrue(desktop.contains("\"$name\""), name)
        }
    }

    @Test
    fun exportAddsTheActivityLogOnlyWhenGiven() {
        assertFalse(CrashDiagnostics.exportText(emptyList()).contains("local_password_activity"))
        val exported = CrashDiagnostics.exportText(emptyList(), listOf("{\"event\":\"sync\"}"))
        assertTrue(exported.contains("\"local_password_activity\":[\n{\"event\":\"sync\"}\n]"))
    }
}
