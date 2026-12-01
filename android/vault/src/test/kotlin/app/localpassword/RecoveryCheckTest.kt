package app.localpassword

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class RecoveryCheckTest {
    private val key = "alpha bravo charlie delta echo foxtrot golf hotel"

    @Test fun positionsAreTwoDistinctWordsInOrder() {
        val seen = mutableSetOf<List<Int>>()
        repeat(300) {
            val positions = RecoveryCheck.positions()
            assertEquals(2, positions.size)
            assertTrue(positions[0] < positions[1])
            assertTrue(positions.all { it in 0 until Vault.RECOVERY_WORD_COUNT })
            seen += positions
        }
        assertTrue(seen.size > 15, "positions should vary between keys")
    }

    @Test fun answersMatchIgnoringCaseAndSpaces() {
        assertTrue(RecoveryCheck.matches(key, listOf(2, 6), listOf("charlie", "golf")))
        assertTrue(RecoveryCheck.matches(key, listOf(2, 6), listOf("  Charlie ", "GOLF")))
    }

    @Test fun wrongOrMissingAnswersDoNotMatch() {
        assertFalse(RecoveryCheck.matches(key, listOf(2, 6), listOf("charlie", "hotel")))
        assertFalse(RecoveryCheck.matches(key, listOf(2, 6), listOf("golf", "charlie")))
        assertFalse(RecoveryCheck.matches(key, listOf(2, 6), listOf("charlie")))
        assertFalse(RecoveryCheck.matches(key, listOf(2, 6), listOf("", "")))
        assertFalse(RecoveryCheck.matches(key, listOf(2, 9), listOf("charlie", "")))
    }

    @Test fun promptNamesTheWordsFromOne() {
        assertEquals(
            "To check you have the recovery key, type word 3 and word 7 from what you wrote down.",
            RecoveryCheck.prompt(listOf(2, 6)),
        )
    }
}
