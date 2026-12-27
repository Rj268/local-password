package app.localpassword

import android.text.InputType
import java.util.Locale

/** A field of the screen that asks for a login. [domain] is the website its part of the screen belongs to. */
internal data class ScreenField<Id>(
    val id: Id,
    val inputType: Int,
    val hints: List<String>,
    val domain: String? = null,
    val value: String = ""
)

/** The fields of one sign-in form, all of the website [domain], or of the app when it is null. */
internal data class SignInForm<Id>(
    val domain: String?,
    val username: ScreenField<Id>?,
    val password: ScreenField<Id>?,
    val newPassword: ScreenField<Id>?,
    val saveUsername: ScreenField<Id>?
)

/** Pure classification so overlapping numeric/text variation constants cannot cross-match. */
internal object AutofillFieldRules {
    /**
     * The form to fill or save, from the screen's fields in order. A page can hold parts of other websites, and the
     * user approves only the website of the password field, so the other fields must belong to that one too.
     */
    fun <Id> signInForm(fields: List<ScreenField<Id>>): SignInForm<Id> {
        val password = fields.firstOrNull { isPassword(it.inputType, it.hints) }
        val main = password
            ?: fields.firstOrNull { isNewPassword(it.hints) }
            ?: fields.firstOrNull { isSaveUsername(it.inputType, it.hints) }
        val form = fields.filter { it.domain.equals(main?.domain, ignoreCase = true) }
        return SignInForm(
            domain = main?.domain,
            username = form.firstOrNull { isUsername(it.inputType, it.hints) },
            password = password,
            newPassword = form.firstOrNull { isNewPassword(it.hints) },
            saveUsername = form.firstOrNull { isSaveUsername(it.inputType, it.hints) }
        )
    }

    fun isLoginField(field: ScreenField<*>): Boolean = isPassword(field.inputType, field.hints) ||
        isNewPassword(field.hints) || isSaveUsername(field.inputType, field.hints)

    fun isPassword(inputType: Int, hints: List<String>): Boolean {
        val normalized = hints.map { it.lowercase(Locale.ROOT) }
        if (normalized.any { it == "newpassword" || it == "new-password" }) return false
        if (normalized.any { it == "password" || it == "current-password" }) return true
        val variation = inputType and InputType.TYPE_MASK_VARIATION
        return when (inputType and InputType.TYPE_MASK_CLASS) {
            InputType.TYPE_CLASS_TEXT ->
                variation == InputType.TYPE_TEXT_VARIATION_PASSWORD ||
                    variation == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD

            InputType.TYPE_CLASS_NUMBER -> variation == InputType.TYPE_NUMBER_VARIATION_PASSWORD

            else -> false
        }
    }

    /** A password being chosen, as on a sign-up or change-password form. Never filled, only saved. */
    fun isNewPassword(hints: List<String>): Boolean = hints.any { it.lowercase(Locale.ROOT) in setOf("newpassword", "new-password") }

    /** A username to save with a login, including one being chosen on a sign-up form. */
    fun isSaveUsername(inputType: Int, hints: List<String>): Boolean = isUsername(inputType, hints) || (
        hints.any { it.lowercase(Locale.ROOT) in setOf("newusername", "new-username") } &&
            !isPassword(inputType, hints) && !isNewPassword(hints)
        )

    fun isUsername(inputType: Int, hints: List<String>): Boolean {
        val normalized = hints.map { it.lowercase(Locale.ROOT) }
        if (normalized.any { it == "newusername" || it == "new-username" }) return false
        if (isPassword(inputType, hints)) return false
        if (normalized.any { it == "username" || it == "emailaddress" || it == "email" }) return true
        val variation = inputType and InputType.TYPE_MASK_VARIATION
        return inputType and InputType.TYPE_MASK_CLASS == InputType.TYPE_CLASS_TEXT &&
            (
                variation == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS ||
                    variation == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS
                )
    }
}
