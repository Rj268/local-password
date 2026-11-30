package app.localpassword

/**
 * Translations for text this module shows to people. The English text is the message id and the
 * default; the app installs [VaultText.messages] backed by its string resources. Templates use
 * Android's `%1$s` placeholders so the same text can live in strings.xml.
 */
interface VaultMessages {
    fun text(english: String): String = english

    fun plural(one: String, other: String, count: Int): String = if (count == 1) one else other
}

object VaultText {
    @Volatile
    var messages: VaultMessages = object : VaultMessages {}

    fun text(english: String, vararg args: Any?): String = fill(messages.text(english), args)

    fun plural(one: String, other: String, count: Int, vararg args: Any?): String =
        fill(messages.plural(one, other, count), args)

    private fun fill(template: String, args: Array<out Any?>): String =
        if (args.isEmpty()) template else String.format(template, *args)
}
