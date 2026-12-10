package app.localpassword

/**
 * Recovery words entries: a wallet seed phrase or another app's recovery words.
 * The words live in the entry's password field, one space apart, and the entry
 * carries "kind": "recovery_words". Matches recovery_words.py on the computer.
 * These entries are never offered for autofill, never sent to the breach check,
 * and never counted as weak or reused.
 */
object RecoveryWords {
    const val KIND_KEY = "kind"
    const val KIND = "recovery_words"
    const val MAX_WORDS = 48
    const val MAX_LENGTH = 1000

    // "1." or "12)" on its own, or glued to the word that follows ("1.abandon").
    private val numbering = Regex("^\\d{1,2}[.):]")

    fun isRecoveryWords(item: SavedPassword): Boolean = item.extras[KIND_KEY] == KIND

    fun passwordEntries(items: List<SavedPassword>): List<SavedPassword> = items.filterNot(::isRecoveryWords)

    /** The extras for a recovery words entry, keeping any other extra fields. */
    fun marked(extras: Map<String, Any?>): Map<String, Any?> = extras + (KIND_KEY to KIND)

    /**
     * The stored form: the words in order, one space apart. Line breaks and
     * repeated spaces become one space, a trailing comma or semicolon is dropped,
     * and list numbering such as "1." or "12)" is removed. A bare number stays.
     */
    fun clean(text: String): String {
        val words = text.split(Regex("\\s+"))
            .map { numbering.replaceFirst(it, "").trimEnd(',', ';') }
            .filter { it.isNotEmpty() }
        if (words.isEmpty()) throw VaultException(VaultText.text("Enter the recovery words to save."))
        val joined = words.joinToString(" ")
        if (words.size > MAX_WORDS || joined.length > MAX_LENGTH) {
            throw VaultException(
                VaultText.text("That is more than %1\$s words. Save each set of recovery words as its own entry.", MAX_WORDS)
            )
        }
        return joined
    }

    fun words(stored: String): List<String> = stored.split(' ').filter { it.isNotEmpty() }

    fun numbered(stored: String): List<String> = words(stored).mapIndexed { index, word -> "${index + 1}. $word" }
}
