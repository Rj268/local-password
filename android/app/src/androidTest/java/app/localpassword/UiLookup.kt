package app.localpassword

import androidx.test.uiautomator.By
import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until

/** Waits for an object and returns it. A single look-up can miss one in a window that is still opening, even right after a wait. */
internal fun UiDevice.find(selector: BySelector): UiObject2 =
    checkNotNull(wait(Until.findObject(selector), 15_000)) { "Not on the screen: $selector" }

/**
 * Taps one of the app's buttons as soon as it is active. A button that needs a passphrase first becomes active one
 * frame after the text is there, and a test is fast enough to tap it before that.
 */
internal fun UiDevice.tapButton(label: String) = find(By.clickable(true).enabled(true).hasDescendant(By.text(label))).click()
