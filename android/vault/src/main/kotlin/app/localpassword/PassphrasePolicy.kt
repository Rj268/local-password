package app.localpassword

import java.text.Normalizer
import kotlin.math.log2
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Vault passphrases protect a file that can be attacked offline, so new ones must
 * clear a pattern-aware estimate rather than length alone. This mirrors
 * random_password_generator.py on the desktop; both are checked against
 * src/test/resources/passphrase_policy_vectors.json.
 */
object PassphrasePolicy {
    const val MIN_LENGTH = 8
    const val MIN_BITS = 50
    const val STRONG_BITS = 65
    const val VERY_STRONG_BITS = 80
    const val MAX_PATTERN_LENGTH = 24
    const val MAX_WORD_LENGTH = 14
    const val MAX_ESTIMATE_LENGTH = 256
    val KEYBOARD_ROWS = listOf("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm", "!@#\$%^&*()")

    /** Letters with an accent, and the plain letter a word list has instead. */
    const val ACCENTED_LETTERS = "àáâãäåçèéêëìíîïñòóôõöøùúûüýÿÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖØÙÚÛÜÝ"
    const val PLAIN_LETTERS = "aaaaaaceeeeiiiinoooooouuuuyyaaaaaaceeeeiiiinoooooouuuuy"
    private const val PUNCTUATION = "!\"#\$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
    private const val SEPARATORS = " -_."
    private const val SEPARATOR_COUNT = 4

    val COMMON_PASSWORDS: Set<String> = setOf(
        "000000", "00000000", "1111", "111111", "11111111", "112233", "121212", "123123",
        "123321", "1234", "12345", "123456", "1234567", "12345678", "123456789", "1234567890",
        "123qwe", "159753", "1q2w3e", "1q2w3e4r", "1q2w3e4r5t", "1qaz2wsx", "654321", "666666",
        "696969", "88888888", "987654321", "a123456", "aa123456", "abc123", "abc12345", "abcd1234",
        "abcdef", "admin", "admin123", "administrator", "america", "amanda", "andrew", "angel",
        "apple", "april", "arsenal", "asd123", "asdfgh", "asdfghjkl", "ashley", "august",
        "autumn", "baby", "babygirl", "barcelona", "baseball", "basketball", "batman", "blessed",
        "buddy", "buster", "changeme", "charlie", "cheese", "chelsea", "chocolate", "coffee",
        "computer", "cookie", "corvette", "cowboy", "daniel", "december", "default", "dragon",
        "facebook", "family", "february", "ferrari", "flower", "football", "forever", "freedom",
        "friday", "friends", "george", "ginger", "google", "guest", "harley", "heaven",
        "hello", "hello123", "hockey", "hunter", "iloveu", "iloveyou", "internet", "january",
        "jennifer", "jessica", "jesus", "jordan", "joshua", "july", "june", "killer",
        "letmein", "letmein1", "linux", "liverpool", "localpassword", "login", "london", "love",
        "loveme", "lovely", "lover", "madrid", "maggie", "march", "master", "matthew",
        "michael", "microsoft", "monday", "money", "monkey", "mustang", "mypassword", "newyork",
        "nicole", "november", "october", "paris", "pass", "pass123", "passpass", "password",
        "password1", "password123", "pepper", "pokemon", "princess", "qazwsx", "qweasd", "qwer1234",
        "qwerty", "qwerty1", "qwerty123", "qwertyuiop", "ranger", "robert", "root", "samsung",
        "secret", "secret123", "september", "shadow", "soccer", "spiderman", "spring", "starwars",
        "summer", "sunday", "sunshine", "superman", "temp", "temp123", "test", "test123",
        "testing", "thomas", "tigger", "trustno1", "twitter", "vault", "welcome", "welcome1",
        "whatever", "windows", "winter", "zaq12wsx", "zxcvbnm"
    )

    /**
     * The line each word has in common_words.txt, the most common first: names, places, everyday words and known
     * passwords. The file is a copy of the one at the repository root; its sources are in common_words.LICENSE.txt.
     */
    val commonWordLines: Map<String, Int> by lazy {
        val lines = HashMap<String, Int>()
        PassphrasePolicy::class.java.getResourceAsStream("/common_words.txt")?.bufferedReader(Charsets.US_ASCII)?.use { file ->
            file.forEachLine { word -> if (word.isNotEmpty()) lines[word] = lines.size + 1 }
        }
        lines
    }

    private val ACCENTS = ACCENTED_LETTERS.toList().zip(PLAIN_LETTERS.toList()).toMap()

    private val LEET_TABLES = listOf(
        mapOf('0' to 'o', '1' to 'i', '3' to 'e', '4' to 'a', '5' to 's', '7' to 't', '@' to 'a', '$' to 's', '!' to 'i'),
        mapOf('0' to 'o', '1' to 'l', '3' to 'e', '4' to 'a', '5' to 's', '7' to 't', '@' to 'a', '$' to 's', '!' to 'i')
    )

    /** Why a new vault passphrase is not acceptable, or null when it is. */
    fun problem(passphrase: String, words: Set<String>): String? {
        if (passphrase.characters < MIN_LENGTH) {
            return VaultText.text("Use at least %1\$s characters for the passphrase.", MIN_LENGTH)
        }
        if (asciiLower(passphrase.trim()) in COMMON_PASSWORDS) {
            return VaultText.text("That passphrase is on lists of common passwords. Choose something else.")
        }
        val bits = estimateBits(passphrase, words)
        if (bits < MIN_BITS) {
            return VaultText.text(
                "That passphrase is too easy to guess (about %1\$s bits; %2\$s needed). Try four or more random words.",
                bits.roundToInt(),
                MIN_BITS
            )
        }
        return null
    }

    /** Short live feedback for a passphrase being chosen. */
    fun strengthLabel(passphrase: String, words: Set<String>): String {
        if (passphrase.isEmpty()) return ""
        val bits = estimateBits(passphrase, words)
        val short = passphrase.characters < MIN_LENGTH
        val tier = when {
            short || bits < MIN_BITS -> VaultText.text("Too weak")
            bits < STRONG_BITS -> VaultText.text("Acceptable")
            bits < VERY_STRONG_BITS -> VaultText.text("Strong")
            else -> VaultText.text("Very strong")
        }
        return VaultText.text("%1\$s: about %2\$s bits (estimate).", tier, bits.roundToInt())
    }

    /**
     * Pattern-aware strength estimate in bits for a human-chosen secret: the cheapest
     * way to build the text from common passwords, names, places, everyday words and list
     * words (with capitals, accents and l33t substitutions), keyboard runs, sequences, years,
     * and repeats, charging every other character as a random pick from the alphabet in use.
     * An estimate, not a guarantee.
     */
    fun estimateBits(password: String, words: Set<String>): Double {
        val all = Normalizer.normalize(password, Normalizer.Form.NFC).codePoints().toArray()
        val text = if (all.size > MAX_ESTIMATE_LENGTH) all.copyOf(MAX_ESTIMATE_LENGTH) else all
        if (text.isEmpty()) return 0.0
        val pool = poolSize(text)
        val charBits = if (pool > 1) log2(pool.toDouble()) else 0.0
        val separatorBits = min(charBits, log2(SEPARATOR_COUNT.toDouble()))
        val best = DoubleArray(text.size + 1) { Double.POSITIVE_INFINITY }
        best[0] = 0.0
        // runs[unit]: how many characters in a row, ending here, equal the one `unit` before.
        val runs = IntArray(text.size / 2 + 1)
        for (end in 1..text.size) {
            val last = text[end - 1]
            val step = if (last < 128 && SEPARATORS.indexOf(last.toChar()) >= 0) separatorBits else charBits
            best[end] = best[end - 1] + step
            for (start in maxOf(0, end - MAX_PATTERN_LENGTH) until end - 2) {
                val cost = patternCost(text, start, end, words, charBits) ?: continue
                if (best[start] + cost < best[end]) best[end] = best[start] + cost
            }
            // Back-to-back copies of a unit cost the first copy plus log2(copies), at any length.
            for (unit in 1..min(end - 1, runs.size - 1)) {
                runs[unit] = if (text[end - 1] == text[end - 1 - unit]) runs[unit] + 1 else 0
                val copies = (runs[unit] + unit) / unit
                if (copies >= 2) {
                    val cost = best[end - (copies - 1) * unit] + log2(copies.toDouble())
                    if (cost < best[end]) best[end] = cost
                }
            }
        }
        return best[text.size]
    }

    private fun poolSize(text: IntArray): Int {
        var size = 0
        if (text.any { it in 'a'.code..'z'.code }) size += 26
        if (text.any { it in 'A'.code..'Z'.code }) size += 26
        if (text.any { it in '0'.code..'9'.code }) size += 10
        if (text.any { isPunctuation(it) }) size += PUNCTUATION.length
        val extras = text.filter {
            it !in 'a'.code..'z'.code && it !in 'A'.code..'Z'.code && it !in '0'.code..'9'.code && !isPunctuation(it)
        }.toSet()
        return size + extras.size
    }

    private fun isPunctuation(codePoint: Int): Boolean = codePoint < 128 && PUNCTUATION.indexOf(codePoint.toChar()) >= 0

    private fun patternCost(text: IntArray, start: Int, end: Int, words: Set<String>, charBits: Double): Double? {
        val token = text.copyOfRange(start, end)
        var best: Double? = null
        for (cost in listOf(
            dictionaryCost(token, words),
            sequenceCost(token),
            keyboardCost(token),
            yearCost(token),
            repeatCost(token, text, start, charBits)
        )) {
            if (cost != null && (best == null || cost < best)) best = cost
        }
        return best
    }

    private fun asString(token: IntArray): String = String(token, 0, token.size)

    private fun asciiLower(text: String): String = buildString(text.length) {
        for (char in text) append(if (char in 'A'..'Z') char + 32 else char)
    }

    private fun caseBits(token: IntArray): Double {
        val upper = token.count { it in 'A'.code..'Z'.code }
        val lower = token.count { it in 'a'.code..'z'.code }
        if (upper == 0) return 0.0
        if (lower == 0 || (upper == 1 && token[0] in 'A'.code..'Z'.code)) return 1.0
        return min(upper, lower).toDouble() + 1.0
    }

    private fun dictionaryCost(token: IntArray, words: Set<String>): Double? {
        if (token.size < 3 || token.size > MAX_WORD_LENGTH) return null
        val lowered = asciiLower(asString(token))
        val plain = translated(lowered, ACCENTS)
        if (plain.any { it.code >= 128 }) return null
        var best: Double? = null
        for (table in listOf<Map<Char, Char>?>(null) + LEET_TABLES) {
            val candidate = if (table == null) plain else translated(plain, table)
            if (table != null && candidate == plain) continue
            // How many guesses reach the word: the size of its list, or its line in the ranked one.
            var guesses = Int.MAX_VALUE
            if (candidate in COMMON_PASSWORDS) guesses = COMMON_PASSWORDS.size
            commonWordLines[candidate]?.let { guesses = minOf(guesses, maxOf(it, COMMON_PASSWORDS.size)) }
            if (words.size > 1 && candidate in words) guesses = minOf(guesses, words.size)
            if (guesses == Int.MAX_VALUE) continue
            val changed = lowered.indices.count { lowered[it] != candidate[it] }
            val cost = log2(guesses.toDouble()) + caseBits(token) + changed
            if (best == null || cost < best) best = cost
        }
        return best
    }

    private fun translated(text: String, table: Map<Char, Char>): String = buildString(text.length) {
        for (char in text) append(table[char] ?: char)
    }

    private fun sequenceCost(token: IntArray): Double? {
        if (token.size < 3) return null
        for (range in listOf('a'.code..'z'.code, 'A'.code..'Z'.code, '0'.code..'9'.code)) {
            if (token.all { it in range }) {
                val step = token[1] - token[0]
                if (step != 1 && step != -1) return null
                for (k in 0 until token.size - 1) {
                    if (token[k + 1] - token[k] != step) return null
                }
                val descending = if (step == -1) 1.0 else 0.0
                val size = range.last - range.first + 1
                return log2(size.toDouble()) + log2(token.size.toDouble()) + descending
            }
        }
        return null
    }

    private fun keyboardCost(token: IntArray): Double? {
        if (token.size < 4) return null
        val lowered = asciiLower(asString(token))
        for (row in KEYBOARD_ROWS) {
            if (row.contains(lowered) || row.reversed().contains(lowered)) {
                return log2((KEYBOARD_ROWS.size * 2 * 10).toDouble()) + log2(token.size.toDouble()) + caseBits(token)
            }
        }
        return null
    }

    private fun yearCost(token: IntArray): Double? {
        if (token.size != 4 || !token.all { it in '0'.code..'9'.code }) return null
        val year = asString(token).toInt()
        return if (year in 1900..2099) log2(200.0) else null
    }

    private fun repeatCost(token: IntArray, text: IntArray, start: Int, charBits: Double): Double? {
        if (token.size < 3) return null
        if (token.all { it == token[0] }) return charBits + log2(token.size.toDouble())
        if (start > 0 && occursBefore(token, text, start)) {
            return log2(start.toDouble()) + log2(token.size.toDouble())
        }
        return null
    }

    private fun occursBefore(token: IntArray, text: IntArray, limit: Int): Boolean {
        var from = 0
        while (from + token.size <= limit) {
            var matched = true
            for (k in token.indices) {
                if (text[from + k] != token[k]) {
                    matched = false
                    break
                }
            }
            if (matched) return true
            from += 1
        }
        return false
    }
}
