package app.localpassword

import android.view.MotionEvent

/**
 * An app that may draw over others can cover a screen with its own picture and let taps through, so that a tap
 * meant for the picture gives out a login here. Android 12 and later make such a window a little see-through, but
 * the tap still arrives. The screens that give out logins drop those taps and say why.
 */
internal object CoveredScreen {
    fun refuses(eventFlags: Int): Boolean = eventFlags and MotionEvent.FLAG_WINDOW_IS_OBSCURED != 0
}
