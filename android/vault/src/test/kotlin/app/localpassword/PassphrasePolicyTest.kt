package app.localpassword

import java.io.File
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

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
        assertEquals(vectors.getInt("max_word_length"), PassphrasePolicy.MAX_WORD_LENGTH)
        assertEquals(vectors.getString("accented_letters"), PassphrasePolicy.ACCENTED_LETTERS)
        assertEquals(vectors.getString("plain_letters"), PassphrasePolicy.PLAIN_LETTERS)
        assertEquals(vectors.getInt("common_words"), PassphrasePolicy.commonWordLines.size)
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
    fun namesAndPlacesAreEasyToGuess() {
        for (weak in listOf("Christopher1985", "California2023", "Jonathan&Rebecca", "Manchester2024!", "Contraseña2024")) {
            assertNotNull(PassphrasePolicy.problem(weak, words), weak)
            assertTrue(PassphrasePolicy.strengthLabel(weak, words).startsWith("Too weak"), weak)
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
        repeat(300) {
            val passphrase = Generator.passphrase(4, list, words)
            assertEquals(4, passphrase.split(" ").toSet().size, passphrase)
            assertNull(PassphrasePolicy.problem(passphrase, words), passphrase)
        }
    }

    private fun scripted(list: List<String>, vararg draws: String): (Int) -> Int {
        val next = draws.map { list.indexOf(it).also { index -> assertTrue(index >= 0, it) } }.iterator()
        return { next.next() }
    }

    @Test
    fun aWordIsNeverUsedTwice() {
        val list = words.toList()
        val pick = scripted(list, "deputize", "sake", "sake", "walrus", "deputize", "quarry")
        assertEquals("deputize sake walrus quarry", Generator.passphrase(4, list, words, pick))
    }

    @Test
    fun aDrawTheVaultWouldRejectIsDrawnAgain() {
        val list = words.toList()
        val rejected = "frequent spring king theater"
        assertNotNull(PassphrasePolicy.problem(rejected, words))
        val pick = scripted(list, *rejected.split(" ").toTypedArray(), "deputize", "sake", "walrus", "quarry")
        assertEquals("deputize sake walrus quarry", Generator.passphrase(4, list, words, pick))
    }

    @Test
    fun tooFewWordsToPassAreNotRedrawn() {
        val list = words.toList()
        val rejected = "frequent spring king"
        val pick = scripted(list, *rejected.split(" ").toTypedArray())
        assertEquals(rejected, Generator.passphrase(3, list, words, pick))
    }

    @Test
    fun sixWordsAreCheckedAndSevenAreNot() {
        val list = List(words.size) { "aaaa" }
        var draws = 0
        Generator.passphrase(6, list, words) {
            draws++
            it - 1
        }
        assertEquals(6 * Generator.PASSPHRASE_DRAW_ATTEMPTS, draws)
        draws = 0
        val seven = Generator.passphrase(7, list, words) {
            draws++
            it - 1
        }
        assertEquals(7, draws)
        assertNotNull(PassphrasePolicy.problem(seven, words))
    }

    @Test
    fun redrawingIsBounded() {
        val list = List(words.size) { "aaaa" }
        var draws = 0
        val passphrase = Generator.passphrase(4, list, words) {
            draws++
            it - 1
        }
        assertEquals("aaaa aaaa aaaa aaaa", passphrase)
        assertEquals(4 * Generator.PASSPHRASE_DRAW_ATTEMPTS, draws)
    }

    @Test
    fun aListShorterThanTheWordCountStillFillsEveryWord() {
        assertEquals("solo solo solo solo solo", Generator.passphrase(5, listOf("solo")))
        assertEquals(listOf("a", "b"), Generator.passphrase(2, listOf("a", "a", "b")).split(" ").sorted())
    }

    @Test
    fun recoveryKeysStillUseEightWords() {
        val list = words.toList()
        val key = Generator.recoveryKey(list)
        assertEquals(Vault.RECOVERY_WORD_COUNT, key.split(" ").size)
        assertTrue(key.split(" ").all { it in words })
    }

    @Test
    fun liveLabelTracksTheGate() {
        assertEquals("", PassphrasePolicy.strengthLabel("", words))
        assertTrue(PassphrasePolicy.strengthLabel("password", words).startsWith("Too weak"))
        assertTrue(PassphrasePolicy.strengthLabel("deputize sake walrus quarry unflawed overact", words).startsWith("Very strong"))
    }

    @Test
    fun backToBackRepeatsCostOneCopyAtAnyLength() {
        for (repeated in listOf(List(20) { "chariot" }.joinToString(" "), "word ".repeat(60), "password ".repeat(8), "ab".repeat(128))) {
            assertTrue(PassphrasePolicy.estimateBits(repeated, words) < 30, repeated.take(24))
            assertNotNull(PassphrasePolicy.problem(repeated, words), repeated.take(24))
        }
        val once = PassphrasePolicy.estimateBits("correct horse battery staple ", words)
        val thrice = PassphrasePolicy.estimateBits("correct horse battery staple ".repeat(3), words)
        assertEquals(once + kotlin.math.log2(3.0), thrice, 1e-9)
    }

    @Test
    fun adversarialRepeatsStayFast() {
        for (text in listOf("ab".repeat(128), "abc".repeat(86), "a".repeat(256))) {
            val started = System.nanoTime()
            PassphrasePolicy.estimateBits(text, words)
            assertTrue(System.nanoTime() - started < 1_000_000_000L, text.take(6))
        }
    }

    @Test
    fun veryLongInputStaysFast() {
        val started = System.nanoTime()
        PassphrasePolicy.estimateBits("x".repeat(5000) + "word ".repeat(2000), words)
        assertTrue(System.nanoTime() - started < 2_000_000_000L)
    }
}
