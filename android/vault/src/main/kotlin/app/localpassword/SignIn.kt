package app.localpassword

import org.json.JSONObject

/**
 * Which logins may be saved without a password, and what that does to the file versions.
 * Matches sign_in.py on the computer; code_vectors.json pins the cases.
 */
object SignIn {
    const val ORDINARY = 0
    const val PASSKEY_ONLY = 1
    const val CODE_ONLY = 2

    /** A code is saved, even one this version cannot read: it must never make a vault look damaged. */
    fun hasCode(extras: Map<String, Any?>): Boolean = !(extras[Totp.KEY] as? String).isNullOrBlank()

    fun needsNoPassword(extras: Map<String, Any?>): Boolean = Passkeys.hasPasskeys(extras) || hasCode(extras)

    /** A login with no password and no passkey, only a website code. */
    fun isCodeOnly(item: SavedPassword): Boolean = item.password.isEmpty() && hasCode(item.extras) && !Passkeys.hasPasskeys(item.extras)

    /** The newest kind of login among entries as stored. */
    fun fileLevel(entries: Iterable<JSONObject>): Int = entries.maxOfOrNull { entry ->
        when {
            entry.opt("password") != "" -> ORDINARY
            Passkeys.hasPasskeys(Passkeys.extrasOf(entry)) -> PASSKEY_ONLY
            else -> CODE_ONLY
        }
    } ?: ORDINARY

    /** Two logins with no password and different codes are different logins, so neither code is lost. */
    fun codesClash(local: SavedPassword, incoming: SavedPassword): Boolean = local.password.isEmpty() &&
        hasCode(local.extras) && hasCode(incoming.extras) && Totp.text(local).trim() != Totp.text(incoming).trim()
}
