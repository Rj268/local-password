package app.localpassword

/**
 * How long a text is as the desktop and the iPhone count it, in Unicode characters: an emoji is
 * one. Kotlin's own length counts it as two, so a field that fits there would be too long here.
 */
val String.characters: Int get() = codePointCount(0, length)

/** The first [limit] characters counted the same way, so no emoji is cut in half. */
fun String.takeCharacters(limit: Int): String = if (characters <= limit) this else substring(0, offsetByCodePoints(0, limit))
