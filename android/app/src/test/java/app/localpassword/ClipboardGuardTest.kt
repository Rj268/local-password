package app.localpassword

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ClipboardGuardTest {
    @Test
    fun clearsItsOwnCopyAndAnUnreadableClipboard() {
        assertTrue(ClipboardGuard.shouldClear(clipReadable = true, clipToken = "mine", expected = "mine"))
        // In the background Android hides the clipboard; the copy may still be there.
        assertTrue(ClipboardGuard.shouldClear(clipReadable = false, clipToken = null, expected = "mine"))
    }

    @Test
    fun leavesTextTheUserCopiedSince() {
        assertFalse(ClipboardGuard.shouldClear(clipReadable = true, clipToken = null, expected = "mine"))
        assertFalse(ClipboardGuard.shouldClear(clipReadable = true, clipToken = "newer", expected = "mine"))
    }

    @Test
    fun aStoredDelayIsUsedOnlyWhenItIsAChoice() {
        assertEquals(listOf(0, 15, 30, 60), ClipboardGuard.OPTIONS)
        assertEquals(30, ClipboardGuard.seconds(null))
        assertEquals(0, ClipboardGuard.seconds(0))
        assertEquals(60, ClipboardGuard.seconds(60))
        assertEquals(30, ClipboardGuard.seconds(45))
    }
}
