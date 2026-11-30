package app.localpassword

import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.io.File
import java.util.Random

class HealthStrengthTest {
    private val corpus = JSONObject(javaClass.getResourceAsStream("/strength_corpus.json")!!.reader().readText())

    private val words: Set<String> by lazy {
        val list = generateSequence(File("").absoluteFile) { it.parentFile }
            .map { File(it, "app/src/main/assets/eff_large_wordlist.txt") }
            .first { it.isFile }
        list.readLines().mapNotNull { line -> line.trim().split(Regex("\\s+")).lastOrNull()?.takeIf { it.isNotEmpty() } }
            .toSet()
    }

    private fun cases(name: String): List<Pair<String, Double>> {
        val rows: JSONArray = corpus.getJSONArray(name)
        return (0 until rows.length()).map { rows.getJSONObject(it).let { row -> row.getString("password") to row.getDouble("bits") } }
    }

    @Test
    fun limitsMatchTheDesktop() {
        assertEquals(corpus.getDouble("pattern_weak_bits"), StrengthCheck.PATTERN_WEAK_BITS)
        assertEquals(corpus.getDouble("strong_bits"), Generator.STRONG_ENTROPY_BITS)
    }

    @Test
    fun knownWeakPasswordsAreFlaggedWithTheDesktopBits() {
        val check = StrengthCheck(words)
        cases("weak").forEach { (password, bits) ->
            assertEquals(bits, check.of(password).bits, 1e-9, password)
            assertTrue(check.isWeak(SavedPassword("Entry", password)), password)
            assertTrue(StrengthCheck.DEFAULT.isWeak(SavedPassword("Entry", password)), "without the word list: $password")
        }
    }

    @Test
    fun strongExamplesAndKnownMissesAreNotFlagged() {
        val check = StrengthCheck(words)
        (cases("strong") + cases("known_misses")).forEach { (password, bits) ->
            assertEquals(bits, check.of(password).bits, 1e-9, password)
            assertFalse(check.isWeak(SavedPassword("Entry", password)), password)
        }
    }

    @Test
    fun auditExamplesAreNoLongerStrong() {
        val check = StrengthCheck(words)
        listOf("P@ssw0rd2024!", "a".repeat(40), "Summer2026!Summer2026!").forEach { password ->
            assertTrue(Generator.passwordStrengthBits(password) >= Generator.STRONG_ENTROPY_BITS, password)
            assertTrue(check.of(password).bits < Generator.WEAK_ENTROPY_BITS, password)
        }
    }

    @Test
    fun randomPasswordsTheGeneratorCallsStrongStayStrong() {
        val check = StrengthCheck(words)
        val random = Random(20261130)
        val alnum = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        val full = alnum + "!\"#\$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
        listOf(full to 12, alnum to 13).forEach { (pool, length) ->
            repeat(1500) {
                val password = String(CharArray(length) { pool[random.nextInt(pool.length)] })
                if (Generator.passwordStrengthBits(password) >= Generator.STRONG_ENTROPY_BITS) {
                    assertFalse(check.isWeak(SavedPassword("Entry", password)), password)
                }
            }
        }
    }

    @Test
    fun warningSaysWhenAPatternWasFound() {
        val check = StrengthCheck(words)
        assertEquals(
            "Very weak password (about 25 bits): it follows a common password or pattern.",
            Vault.strengthWarningFor(SavedPassword("Mail", "P@ssw0rd2024!"), check),
        )
        assertEquals("Fair password (about 52 bits).", Vault.strengthWarningFor(SavedPassword("Mail", "kV7#pQ2!"), check))
        assertEquals("", Vault.strengthWarningFor(SavedPassword("Mail", "kV7#pQ2!xR9m"), check))
    }

    @Test
    fun healthSummaryCountsPatternWeakEntries() {
        val items = listOf(SavedPassword("Mail", "Summer2026!Summer2026!"), SavedPassword("Bank", "kV7#pQ2!xR9m"))
        val check = StrengthCheck(words)
        assertEquals(listOf("Mail"), Vault.weakPasswordNames(items, check))
        assertTrue(HealthReview.WEAK.matches(items[0], items, strength = check))
        assertFalse(HealthReview.WEAK.matches(items[1], items, strength = check))
    }
}
