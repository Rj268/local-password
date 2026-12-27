package app.localpassword

import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until

/** Waits for an object and returns it. A single look-up can miss one in a window that is still opening, even right after a wait. */
internal fun UiDevice.find(selector: BySelector): UiObject2 =
    checkNotNull(wait(Until.findObject(selector), 15_000)) { "Not on the screen: $selector" }
