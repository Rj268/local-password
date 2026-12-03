package app.localpassword

import android.app.Activity
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

/** A synthetic sign-up screen installed only with the instrumentation APK. */
class SignupFixtureActivity : Activity() {
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            fitsSystemWindows = true
        }
        val username = EditText(this).apply {
            id = View.generateViewId()
            hint = "Signup username"
            setAutofillHints("newUsername")
            importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_YES
        }
        val password = EditText(this).apply {
            id = View.generateViewId()
            hint = "Signup password"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            setAutofillHints("newPassword")
            importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_YES
        }
        layout.addView(username)
        layout.addView(password)
        layout.addView(
            Button(this).apply {
                isAllCaps = false
                text = "Create account"
                setOnClickListener {
                    // Hiding the form tells Android the sign-up finished, which offers to save it.
                    username.visibility = View.GONE
                    password.visibility = View.GONE
                    visibility = View.GONE
                    layout.addView(TextView(this@SignupFixtureActivity).apply { text = "Account created" })
                }
            }
        )
        setContentView(layout)
    }
}
