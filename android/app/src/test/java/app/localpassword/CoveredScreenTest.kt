package app.localpassword

import android.view.MotionEvent
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CoveredScreenTest {
    @Test fun onlyTapsThroughAnotherAppsWindowAreRefused() {
        assertTrue(CoveredScreen.refuses(MotionEvent.FLAG_WINDOW_IS_OBSCURED))
        assertTrue(CoveredScreen.refuses(MotionEvent.FLAG_WINDOW_IS_OBSCURED or 0x800))
        assertFalse(CoveredScreen.refuses(0))
        // Something covers another part of the screen, such as a chat bubble at its edge.
        assertFalse(CoveredScreen.refuses(MotionEvent.FLAG_WINDOW_IS_PARTIALLY_OBSCURED))
    }
}
