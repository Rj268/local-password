package app.localpassword

import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

class RecoveryWordsTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/recovery_words_vectors.json")!!.reader().readText())

    @Test
    fun wordsAreCleanedLikeTheDesktop() {
        assertEquals(vectors.getInt("max_words"), RecoveryWords.MAX_WORDS)
        assertEquals(vectors.getInt("max_length"), RecoveryWords.MAX_LENGTH)
        val clean = vectors.getJSONArray("clean")
        for (index in 0 until clean.length()) {
            val case = clean.getJSONObject(index)
            assertEquals(case.getString("stored"), RecoveryWords.clean(case.getString("input")), case.getString("name"))
        }
    }

    @Test
    fun emptyOrOverlongListsAreRefused() {
        val rejected = vectors.getJSONArray("rejected")
        for (index in 0 until rejected.length()) {
            val case = rejected.getJSONObject(index)
            assertThrows<VaultException>(case.getString("name")) { RecoveryWords.clean(case.getString("input")) }
        }
    }

    @Test
    fun theMarkerSurvivesASaveAndReopen() {
        val words = SavedPassword(
            "Wallet",
            "abandon ability able",
            extras = RecoveryWords.marked(mapOf("note" to "kept")),
        )
        val login = SavedPassword("Mail", "abandon ability able")
        val reopened = listOf(words, login).map { Vault.entryOf(Vault.entryJson(it)) }
        assertTrue(RecoveryWords.isRecoveryWords(reopened[0]))
        assertEquals("kept", reopened[0].extras["note"])
        assertFalse(RecoveryWords.isRecoveryWords(reopened[1]))
        assertEquals(listOf("Mail"), RecoveryWords.passwordEntries(reopened).map { it.name })
        assertEquals(listOf("1. abandon", "2. ability", "3. able"), RecoveryWords.numbered(reopened[0].password))
    }

    @Test
    fun recoveryWordsAreNeverWeakReusedOrStale() {
        val old = "2020-01-01T00:00:00Z"
        val words = SavedPassword("Wallet", "cat dog", created = old, modified = old, extras = RecoveryWords.marked(emptyMap()))
        val login = SavedPassword("Mail", "cat dog", created = old, modified = old)
        val items = listOf(words, login)
        assertTrue(Vault.reusedPasswordGroups(items).isEmpty())
        assertEquals(listOf("Mail"), Vault.weakPasswordNames(items))
        assertEquals(listOf("Mail"), Vault.stalePasswordNames(items))
        assertFalse(Vault.entryNeedsAttention(words, items, breached = { true }))
        val health = Vault.passwordHealthSummary(items)
        assertEquals(1, health.weakCount)
        assertEquals(0, health.reuseCount)
        assertEquals(1, health.attentionCount)
        for (review in HealthReview.entries) {
            assertFalse(review.matches(words, items, breached = { true }), review.name)
        }
    }
}
