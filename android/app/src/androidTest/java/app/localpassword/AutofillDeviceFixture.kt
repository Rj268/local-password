package app.localpassword

import android.app.Activity
import android.app.Instrumentation
import android.os.Build
import android.os.SystemClock
import android.util.Log
import android.view.autofill.AutofillManager
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.Assert.assertTrue
import org.junit.Assert.fail

/**
 * Runs a device test against this app's autofill service and drives the synthetic fixture screens.
 *
 * Android ends every autofill session when the autofill service setting or an autofill DeviceConfig
 * flag changes, and Google Play services syncs such flags for minutes after an emulator boots. A
 * session ended under a test hides its suggestion, rejects the tap on it, or drops the login the
 * unlock screen returns. So [use] turns DeviceConfig sync off for the test and waits until Android
 * uses this app's service, each fixture starts fresh, and [openUnlockScreen] asks again when Android
 * dropped a request before the unlock screen opened.
 */
internal class AutofillDeviceFixture(private val instrumentation: Instrumentation) {
    val device: UiDevice = UiDevice.getInstance(instrumentation)

    /** The package of the fixture activities: the instrumentation APK. */
    val fixturePackage: String = instrumentation.context.packageName
    private val context = instrumentation.targetContext

    fun use(body: AutofillDeviceFixture.() -> Unit) {
        check(context.packageName == "app.localpassword.reviewtest") {
            "Device tests require the isolated reviewtest installation; never seed a real vault."
        }
        val previousService = instrumentation.shell("settings get secure autofill_service")
        val previousSync = if (Build.VERSION.SDK_INT >= 33) instrumentation.shell("device_config get_sync_disabled_for_tests") else null
        try {
            if (previousSync != null) instrumentation.shell("device_config set_sync_disabled_for_tests until_reboot")
            instrumentation.shell("settings put secure autofill_service ${context.packageName}/${PasswordAutofillService::class.java.name}")
            val autofill = context.getSystemService(AutofillManager::class.java)
            assertTrue("Android uses this app's autofill service", waitUntil(15_000) { autofill.hasEnabledAutofillServices() })
            body()
        } catch (failure: Throwable) {
            DeviceDiagnostics.dump(instrumentation, failure)
            throw failure
        } finally {
            if (previousService == "null" || previousService.isBlank()) {
                instrumentation.shell("settings delete secure autofill_service")
            } else {
                instrumentation.shell("settings put secure autofill_service $previousService")
            }
            if (previousSync in listOf("none", "persistent", "until_reboot")) {
                instrumentation.shell("device_config set_sync_disabled_for_tests $previousSync")
            }
            device.pressHome()
        }
    }

    /**
     * Starts [activity] fresh: its process stopped and its task cleared, so nothing an earlier test
     * left (a focused field, an unlock screen, an autofill session) carries over.
     */
    fun launch(activity: Class<out Activity>, readyText: String) {
        instrumentation.shell("am start -W -S --activity-clear-task -n $fixturePackage/${activity.name}")
        assertTrue("$readyText shown", device.wait(Until.hasObject(By.pkg(fixturePackage).text(readyText)), 15_000))
        device.waitForIdle()
    }

    /**
     * Starts the login fixture, asks for autofill and taps the locked suggestion until the unlock
     * screen opens. A fresh fixture and a new request are tried when Android drops the request.
     */
    fun openUnlockScreen() {
        val suggestion = By.textStartsWith("Use saved login")
        val unlockScreen = By.pkg(context.packageName).text("Unlock and choose login")
        for (attempt in 1..ATTEMPTS) {
            launch(AutofillFixtureActivity::class.java, "Request Autofill")
            device.findObject(By.pkg(fixturePackage).text("Request Autofill")).click()
            if (!device.wait(Until.hasObject(suggestion), 10_000)) {
                retryOrFail(attempt, "Autofill suggestion")
                continue
            }
            // The suggestion can close between finding and tapping it when Android ends the session.
            device.findObject(suggestion)?.click()
            if (device.wait(Until.hasObject(unlockScreen), 15_000)) return
            retryOrFail(attempt, "Authentication activity")
        }
    }

    /** Unlocks the open unlock screen and waits for the account chooser to list [firstLogin]. */
    fun unlock(secret: String, firstLogin: String) {
        device.findObject(By.pkg(context.packageName).clazz("android.widget.EditText")).text = secret
        device.findObject(By.pkg(context.packageName).text("Unlock and choose login")).click()
        assertTrue("Account chooser", device.wait(Until.hasObject(By.pkg(context.packageName).text(firstLogin)), 20_000))
    }

    /** Taps Fill login and waits until the unlock screen has handed the login back to Android. */
    fun fillChosenLogin() {
        val fill = By.pkg(context.packageName).text("Fill login")
        assertTrue("Fill button", device.wait(Until.hasObject(By.copy(fill).enabled(true)), 15_000))
        device.findObject(fill).click()
        assertTrue("Unlock screen closes", device.wait(Until.gone(fill), 15_000))
    }

    /** True once the fixture shows [text], as a filled field does. */
    fun fixtureShows(text: String): Boolean = device.wait(Until.hasObject(By.pkg(fixturePackage).text(text)), 15_000)

    private fun retryOrFail(attempt: Int, step: String) {
        if (attempt == ATTEMPTS) fail(step)
        Log.w(DeviceDiagnostics.TAG, "$step did not appear (attempt $attempt of $ATTEMPTS); requesting autofill again")
    }

    private fun waitUntil(timeoutMillis: Long, condition: () -> Boolean): Boolean {
        val end = SystemClock.uptimeMillis() + timeoutMillis
        while (!condition()) {
            if (SystemClock.uptimeMillis() > end) return false
            SystemClock.sleep(100)
        }
        return true
    }

    private companion object {
        const val ATTEMPTS = 3
    }
}
