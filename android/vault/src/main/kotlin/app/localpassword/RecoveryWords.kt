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
    private val numbering = Regex("^[0-9]{1,2}[.):]")

    // The characters Python's str.split() splits on. Java's \\s alone misses
    // Unicode spaces such as the ideographic space U+3000.
    private val spaces = Regex("[\\s\\x1C-\\x1F\\u0085\\u00A0\\u1680\\u2000-\\u200A\\u2028\\u2029\\u202F\\u205F\\u3000]+")

    fun isRecoveryWords(item: SavedPassword): Boolean = item.extras[KIND_KEY] == KIND

    /** True for an entry with a password: not recovery words, not a login with only a passkey or a code. */
    fun holdsPassword(item: SavedPassword): Boolean = item.password.isNotEmpty() && !isRecoveryWords(item)

    /** Entries that hold a password, leaving out recovery words and logins with no password. */
    fun passwordEntries(items: List<SavedPassword>): List<SavedPassword> = items.filter(::holdsPassword)

    /** The extras for a recovery words entry, keeping any other extra fields. */
    fun marked(extras: Map<String, Any?>): Map<String, Any?> = extras + (KIND_KEY to KIND)

    /**
     * The stored form: the words in order, one space apart. Line breaks and
     * repeated spaces become one space, a trailing comma or semicolon is dropped,
     * and list numbering such as "1." or "12)" is removed. A bare number stays.
     */
    fun clean(text: String): String {
        val words = text.split(spaces)
            .map { numbering.replaceFirst(it, "").trimEnd(',', ';') }
            .filter { it.isNotEmpty() }
        if (words.isEmpty()) throw VaultException(VaultText.text("Enter the recovery words to save."))
        val joined = words.joinToString(" ")
        if (words.size > MAX_WORDS || joined.codePointCount(0, joined.length) > MAX_LENGTH) {
            throw VaultException(
                VaultText.text("That is more than %1\$s words. Save each set of recovery words as its own entry.", MAX_WORDS)
            )
        }
        return joined
    }

    fun words(stored: String): List<String> = stored.split(' ').filter { it.isNotEmpty() }

    fun numbered(stored: String): List<String> = words(stored).mapIndexed { index, word -> "${index + 1}. $word" }
}
