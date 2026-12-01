package app.localpassword

import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.io.File

class PassphrasePolicyTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/passphrase_policy_vectors.json")!!.reader().readText())

    private val words: Set<String> by lazy {
        val list = generateSequence(File("").absoluteFile) { it.parentFile }
            .map { File(it, "app/src/main/assets/eff_large_wordlist.txt") }
            .first { it.isFile }
        list.readLines().mapNotNull { line -> line.trim().split(Regex("\\s+")).lastOrNull()?.takeIf { it.isNotEmpty() } }
            .toSet()
    }

    @Test
    fun limitsAndCommonListMatchTheDesktop() {
        assertEquals(vectors.getInt("min_length"), PassphrasePolicy.MIN_LENGTH)
        assertEquals(vectors.getInt("min_bits"), PassphrasePolicy.MIN_BITS)
        assertEquals(vectors.getInt("max_pattern_length"), PassphrasePolicy.MAX_PATTERN_LENGTH)
        assertEquals(vectors.getInt("max_estimate_length"), PassphrasePolicy.MAX_ESTIMATE_LENGTH)
        val rows = vectors.getJSONArray("keyboard_rows")
        assertEquals((0 until rows.length()).map { rows.getString(it) }, PassphrasePolicy.KEYBOARD_ROWS)
        val common = vectors.getJSONArray("common_passwords")
        assertEquals((0 until common.length()).map { common.getString(it) }.toSet(), PassphrasePolicy.COMMON_PASSWORDS)
    }

    @Test
    fun estimatesAndDecisionsMatchTheDesktop() {
        assertEquals(7776, words.size)
        val cases = vectors.getJSONArray("cases")
        for (index in 0 until cases.length()) {
            val case = cases.getJSONObject(index)
            val passphrase = case.getString("passphrase")
            val label = passphrase.take(40)
            assertEquals(case.getDouble("bits"), PassphrasePolicy.estimateBits(passphrase, words), 1e-9, label)
            assertEquals(case.getBoolean("accepted"), PassphrasePolicy.problem(passphrase, words) == null, label)
        }
    }

    @Test
    fun guidanceExplainsWhatToDo() {
        assertTrue(PassphrasePolicy.problem("short", words)!!.contains("at least 8"))
        assertTrue(PassphrasePolicy.problem("password", words)!!.contains("common passwords"))
        val message = PassphrasePolicy.problem("correct-battery-staple", words)
        assertNotNull(message)
        assertTrue(message!!.contains("50 needed"))
        assertTrue(message.contains("random words"))
    }

    @Test
    fun generatedPassphrasesPass() {
        val list = words.toList()
        repeat(20) {
            assertNull(PassphrasePolicy.problem(Generator.passphrase(4, list), words))
        }
    }

    @Test
    fun liveLabelTracksTheGate() {
        assertEquals("", PassphrasePolicy.strengthLabel("", words))
        assertTrue(PassphrasePolicy.strengthLabel("password", words).startsWith("Too weak"))
        assertTrue(PassphrasePolicy.strengthLabel("zebra-quartz-mango-violin-cactus", words).startsWith("Very strong"))
    }

    @Test
    fun veryLongInputStaysFast() {
        val started = System.nanoTime()
        PassphrasePolicy.estimateBits("x".repeat(5000) + "word ".repeat(2000), words)
        assertTrue(System.nanoTime() - started < 2_000_000_000L)
    }
}
