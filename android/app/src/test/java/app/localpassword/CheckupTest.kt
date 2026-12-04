package app.localpassword

import java.io.File
import java.time.LocalDate
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CheckupTest {
    private val today = LocalDate.of(2026, 12, 4)

    @Test
    fun copyAgeCountsDaysAndIgnoresBadDates() {
        assertNull(Checkup.copyAgeDays("", today))
        assertNull(Checkup.copyAgeDays("not a date", today))
        assertEquals(0, Checkup.copyAgeDays("2026-12-04", today))
        assertEquals(33, Checkup.copyAgeDays("2026-11-01", today))
        // A clock set back does not show a negative age.
        assertEquals(0, Checkup.copyAgeDays("2026-12-10", today))
    }

    @Test
    fun theDateIsSavedAtMostOnceADay() {
        assertEquals("2026-12-04", Checkup.copyRecorded("", today))
        assertEquals("2026-12-04", Checkup.copyRecorded("2026-12-01", today))
        assertNull(Checkup.copyRecorded("2026-12-04", today))
    }

    @Test
    fun anOldOrMissingCopyNeedsAttention() {
        assertTrue(Checkup.copyNeedsAttention(null))
        assertFalse(Checkup.copyNeedsAttention(Checkup.COPY_REMINDER_DAYS))
        assertTrue(Checkup.copyNeedsAttention(Checkup.COPY_REMINDER_DAYS + 1))
    }

    @Test
    fun setupStepsFollowWhatWasDone() {
        assertEquals(
            listOf("recovery_key" to true, "copy" to false, "autofill" to false),
            Checkup.setupSteps(hasRecoveryKey = true, lastCopy = "", syncOn = false, autofillOn = false)
        )
        assertTrue(Checkup.setupSteps(true, "", syncOn = true, autofillOn = false).toMap().getValue("copy"))
        assertTrue(Checkup.setupSteps(true, "2026-01-01", syncOn = false, autofillOn = false).toMap().getValue("copy"))
    }

    @Test
    fun theDesktopUsesTheSameReminderAndPreferenceNames() {
        val desktop = File("../../vault_checkup.py").readText()
        assertTrue(desktop.contains("COPY_REMINDER_DAYS = ${Checkup.COPY_REMINDER_DAYS}"))
        assertTrue(desktop.contains("\"${Checkup.STEP_RECOVERY_KEY}\"") && desktop.contains("\"${Checkup.STEP_COPY}\""))
        val preferences = File("../../preferences.py").readText()
        assertTrue(preferences.contains(Checkup.PREF_LAST_COPY) && preferences.contains(Checkup.PREF_SETUP_HIDDEN))
    }
}
