package app.localpassword

import java.security.SecureRandom

/** Asks two words of a new recovery key back, so a key that was never written down is caught. */
object RecoveryCheck {
    const val WORDS = 2

    /** 0-based positions of the words to ask for, in order. */
    fun positions(random: SecureRandom = SecureRandom()): List<Int> {
        val pool = (0 until Vault.RECOVERY_WORD_COUNT).toMutableList()
        val chosen = mutableListOf<Int>()
        repeat(WORDS) { chosen += pool.removeAt(random.nextInt(pool.size)) }
        return chosen.sorted()
    }

    fun matches(recoveryKey: String, positions: List<Int>, answers: List<String>): Boolean {
        val words = Vault.normalizeRecoveryKey(recoveryKey).split(" ")
        if (answers.size != positions.size) return false
        return positions.zip(answers).all { (position, answer) ->
            position in words.indices && Vault.normalizeRecoveryKey(answer) == words[position]
        }
    }

    fun prompt(positions: List<Int>): String =
        "To check you have the recovery key, type " +
            positions.joinToString(" and ") { "word ${it + 1}" } + " from what you wrote down."
}
