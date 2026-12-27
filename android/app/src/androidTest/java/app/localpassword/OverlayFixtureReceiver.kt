package app.localpassword

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.graphics.PixelFormat
import android.view.View
import android.view.WindowManager

/**
 * Draws over the whole screen and lets taps through, as an app allowed to display over other apps can.
 * It is installed only with the instrumentation APK and runs in that APK's own process, not in Local Password's.
 */
class OverlayFixtureReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val windows = context.applicationContext.getSystemService(WindowManager::class.java)
        shown?.let(windows::removeView)
        shown = null
        if (!intent.getBooleanExtra("on", false)) return
        val view = View(context.applicationContext).apply { setBackgroundColor(0x40FF0000) }
        windows.addView(
            view,
            WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
                PixelFormat.TRANSLUCENT
            ).apply { title = TITLE }
        )
        shown = view
    }

    companion object {
        const val TITLE = "OverlayFixture"
        private var shown: View? = null
    }
}
