package app.localpassword

import java.io.File
import java.nio.file.Files
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

class CrashDiagnosticsTest {
    private lateinit var folder: File
    private lateinit var file: File
    private var previousHandler: Thread.UncaughtExceptionHandler? = null

    @BeforeEach
    fun setUp() {
        folder = Files.createTempDirectory("diagnostics").toFile()
        file = File(folder, CrashDiagnostics.FILE_NAME)
        previousHandler = Thread.getDefaultUncaughtExceptionHandler()
        CrashDiagnostics.resetForTest()
    }

    @AfterEach
    fun tearDown() {
        Thread.setDefaultUncaughtExceptionHandler(previousHandler)
        CrashDiagnostics.resetForTest()
        folder.deleteRecursively()
    }

    private fun failWithSecret(): Nothing {
        val password = SECRET
        throw IllegalStateException("could not save $password")
    }

    private fun caught(): Throwable = try {
        failWithSecret()
    } catch (error: IllegalStateException) {
        error
    }

    @Test
    fun recordHoldsLocationsNotText() {
        val record = CrashDiagnostics.describe(caught(), "1.2.3", 36, 1_764_547_200_123)
        assertTrue(
            record.startsWith("{\"time\":\"2025-12-01T00:00:00Z\",\"version\":\"1.2.3\",\"platform\":\"android\",\"sdk\":36,"),
            record
        )
        assertTrue(record.contains("\"error\":\"java.lang.IllegalStateException\""), record)
        assertTrue(record.contains("[\"CrashDiagnosticsTest.kt\","), record)
        assertTrue(record.contains("app.localpassword.CrashDiagnosticsTest.failWithSecret\"]"), record)
        assertFalse(record.contains(SECRET))
        assertFalse(record.contains("could not save"))
        assertFalse(record.contains(folder.path))
    }

    @Test
    fun keepsNewestRecordsAndClears() {
        repeat(CrashDiagnostics.MAX_RECORDS + 5) { number ->
            CrashDiagnostics.append(file, CrashDiagnostics.describe(caught(), "0.0.$number", 36, 0))
        }
        val records = CrashDiagnostics.read(file)
        assertEquals(CrashDiagnostics.MAX_RECORDS, records.size)
        assertTrue(records.last().contains("\"version\":\"0.0.${CrashDiagnostics.MAX_RECORDS + 4}\""))
        val exported = CrashDiagnostics.exportText(records)
        assertTrue(exported.startsWith("{\"local_password_diagnostics\":[\n"))
        assertEquals(records.size, exported.lines().count { it.startsWith("{\"time\"") })
        CrashDiagnostics.clear(file)
        assertFalse(file.exists())
        assertEquals(emptyList<String>(), CrashDiagnostics.read(file))
    }

    @Test
    fun quotesEveryStringItWrites() {
        val odd = IllegalStateException().apply {
            stackTrace = arrayOf(StackTraceElement("a\"b\\c", "m\n", "F\u0001.kt", 7))
        }
        val record = CrashDiagnostics.describe(odd, "v\"1", 36, 0)
        assertTrue(record.contains("\"version\":\"v\\\"1\""), record)
        assertTrue(record.contains("[\"F\\u0001.kt\",7,\"a\\\"b\\\\c.m\\u000a\"]"), record)
    }

    @Test
    fun handlerRecordsOnlyWhenOnAndStillReports() {
        val reported = mutableListOf<Throwable>()
        Thread.setDefaultUncaughtExceptionHandler { _, error -> reported += error }
        var enabled = false
        CrashDiagnostics.install(file, "1.2.3", 36) { enabled }
        runThatCrashes()
        assertEquals(1, reported.size)
        assertFalse(file.exists())

        enabled = true
        runThatCrashes()
        assertEquals(2, reported.size)
        val records = CrashDiagnostics.read(file)
        assertEquals(1, records.size)
        assertFalse(records.single().contains(SECRET))
    }

    @Test
    fun brokenDiagnosticsNeverHideTheCrash() {
        val reported = mutableListOf<Throwable>()
        Thread.setDefaultUncaughtExceptionHandler { _, error -> reported += error }
        CrashDiagnostics.install(file, "1", 36) { throw IllegalStateException("prefs unreadable") }
        runThatCrashes()
        assertEquals(1, reported.size)
    }

    private fun runThatCrashes() {
        val thread = Thread { failWithSecret() }
        thread.start()
        thread.join()
    }

    private companion object {
        const val SECRET = "hunter2-vault-passphrase"
    }
}
