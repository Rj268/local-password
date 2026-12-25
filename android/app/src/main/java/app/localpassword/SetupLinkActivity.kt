package app.localpassword

import android.app.Activity
import android.content.Intent
import android.os.Bundle

/**
 * Opens a website's set-up link for two-factor sign-in (otpauth://...) in the app itself, from a
 * browser or from the Share menu: many QR scanners treat the link as plain text and only share it.
 * Other apps start this in their own task; it only passes the link on, so there is one Local
 * Password screen. Shared text without a link is not passed on: the app only says what is wrong.
 */
class SetupLinkActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val shared = intent?.action == Intent.ACTION_SEND
        val link = if (shared) {
            WebsiteCodes.linkIn(intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString().orEmpty()).orEmpty()
        } else {
            intent?.dataString.orEmpty()
        }
        if (shared || WebsiteCodes.isSetupLink(link)) {
            startActivity(
                Intent(this, MainActivity::class.java)
                    .setAction(ACTION_OPEN_CODE)
                    .putExtra(EXTRA_LINK, link)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            )
        }
        finish()
    }

    companion object {
        const val ACTION_OPEN_CODE = "app.localpassword.action.OPEN_CODE"
        const val EXTRA_LINK = "app.localpassword.extra.LINK"
    }
}
