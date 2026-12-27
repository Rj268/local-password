package app.localpassword

import android.view.MotionEvent
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CoveredScreenTest {
    @Test fun onlyTapsThroughAnotherAppsWindowAreRefusedUpToAndroid11() {
        for (sdk in 26..30) {
            assertTrue(CoveredScreen.refuses(MotionEvent.FLAG_WINDOW_IS_OBSCURED, sdk))
            assertTrue(CoveredScreen.refuses(MotionEvent.FLAG_WINDOW_IS_OBSCURED or 0x800, sdk))
            assertFalse(CoveredScreen.refuses(0, sdk))
            // Something covers another part of the screen, such as a chat bubble at its edge.
            assertFalse(CoveredScreen.refuses(MotionEvent.FLAG_WINDOW_IS_PARTIALLY_OBSCURED, sdk))
        }
        assertFalse(CoveredScreen.refuses(MotionEvent.FLAG_WINDOW_IS_OBSCURED, 31))
    }
}
