package app.localpassword

import android.app.Activity
import android.app.ActivityOptions
import android.app.PendingIntent
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Message
import android.os.Messenger
import androidx.annotation.RequiresApi

internal const val SHEET_SCREEN = "screen"
internal const val SHEET_REQUEST = "request"
internal const val SHEET_TEST = "test"
internal const val SHEET_ANSWER = "answer"

/**
 * Stands in for Android's own passkey sheet: it opens a screen of the app through the PendingIntent the app made for
 * it, adds Android's request, and hands the screen's answer to the test. Installed only with the instrumentation APK.
 */
@RequiresApi(Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
class PasskeySheetFixtureActivity : Activity() {
    // The mode that replaces this one came with Android 16.
    @Suppress("DEPRECATION")
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        if (state != null) return
        val screen = checkNotNull(intent.getParcelableExtra(SHEET_SCREEN, PendingIntent::class.java))
        val request = intent.getParcelableExtra(SHEET_REQUEST, Intent::class.java)
        val options = ActivityOptions.makeBasic()
            .setPendingIntentBackgroundActivityStartMode(ActivityOptions.MODE_BACKGROUND_ACTIVITY_START_ALLOWED)
        startIntentSenderForResult(screen.intentSender, 1, request, 0, 0, 0, options.toBundle())
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        val answer = Message.obtain(null, resultCode).apply { this.data = Bundle().apply { putParcelable(SHEET_ANSWER, data) } }
        checkNotNull(intent.getParcelableExtra(SHEET_TEST, Messenger::class.java)).send(answer)
        finish()
    }
}
