package app.localpassword

import java.util.WeakHashMap

/**
 * Strength for the saved-password health checks, matching vault_health.py: bits from the
 * character classes, lowered to the pattern-aware estimate when that finds the password
 * built from a common password, word, keyboard run, sequence, year or repeat.
 *
 * Random passwords can contain short words or runs by chance, which costs a 12-character
 * one up to about 20 of its 79 bits, so the pattern estimate only overrides the
 * character-class one under [PATTERN_WEAK_BITS], the line a new vault passphrase must clear.
 */
class StrengthCheck(private val words: Set<String> = emptySet()) {
    data class Result(val bits: Double, val patterned: Boolean)

    // Results hold no password text, and each one goes when its entry is collected.
    private val byEntry = WeakHashMap<SavedPassword, Result>()

    fun of(password: String): Result {
        val charset = Generator.passwordStrengthBits(password)
        val pattern = PassphrasePolicy.estimateBits(password, words)
        return if (pattern < PATTERN_WEAK_BITS && pattern < charset) Result(pattern, true) else Result(charset, false)
    }

    fun of(item: SavedPassword): Result {
        synchronized(byEntry) { byEntry[item] }?.let { return it }
        val result = of(item.password)
        synchronized(byEntry) { byEntry[item] = result }
        return result
    }

    fun isWeak(item: SavedPassword): Boolean = of(item).bits < Generator.STRONG_ENTROPY_BITS

    companion object {
        const val PATTERN_WEAK_BITS = PassphrasePolicy.MIN_BITS.toDouble()
        val DEFAULT = StrengthCheck()
    }
}
