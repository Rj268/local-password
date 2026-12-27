package app.localpassword

import android.os.Build
import android.view.MotionEvent

/**
 * On Android 8 to 11 an app that may draw over others can cover a screen with its own picture and let taps through,
 * so that a tap meant for the picture gives out a login here. The screens that do so drop those taps and say why.
 * Android 12 and later stop them by themselves.
 */
internal object CoveredScreen {
    fun refuses(eventFlags: Int, sdk: Int = Build.VERSION.SDK_INT): Boolean =
        sdk < Build.VERSION_CODES.S && eventFlags and MotionEvent.FLAG_WINDOW_IS_OBSCURED != 0
}
