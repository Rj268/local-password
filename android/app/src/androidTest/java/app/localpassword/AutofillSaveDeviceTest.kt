package app.localpassword

import android.os.Build
import android.os.ParcelFileDescriptor
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AutofillSaveDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val device = UiDevice.getInstance(instrumentation)
    private val secret = "review-test-passphrase"

    private fun shell(command: String): String =
        ParcelFileDescriptor.AutoCloseInputStream(instrumentation.uiAutomation.executeShellCommand(command))
            .bufferedReader().use { it.readText().trim() }

    private fun withAutofill(items: List<SavedPassword>, body: () -> Unit) {
        check(context.packageName == "app.localpassword.reviewtest") {
            "Device tests require the isolated reviewtest installation; never seed a real vault."
        }
        val previous = shell("settings get secure autofill_service")
        val (blob, opened) = Vault.create(secret, "one two three four five six seven eight", items)
        opened.dek.fill(0)
        VaultFileStore.write(context, blob)
        try {
            shell("settings put secure autofill_service ${context.packageName}/app.localpassword.PasswordAutofillService")
            body()
        } finally {
            if (previous == "null" || previous.isBlank()) {
                shell("settings delete secure autofill_service")
            } else {
                shell("settings put secure autofill_service $previous")
            }
            device.pressHome()
        }
    }

    private fun saved(): List<SavedPassword> = Vault.open(secret, VaultFileStore.read(context)).items

    @Test
    fun signingUpOffersToSaveAndStoresTheLoginForTheApp() = withAutofill(emptyList()) {
        shell("am start -W -n $fixture/${SignupFixtureActivity::class.java.name}")
        assertTrue(device.wait(Until.hasObject(By.text("Create account")), 15000))
        device.findObject(By.text("Signup username")).text = "new@example.test"
        device.findObject(By.text("Signup password")).text = "Synthetic-Signup-42!"
        device.findObject(By.text("Create account")).click()
        val accept = By.res("android", "autofill_save_yes")
        assertTrue("Android offers to save", device.wait(Until.hasObject(accept), 15000))
        device.findObject(accept).click()
        assertTrue("Save screen", device.wait(Until.hasObject(By.text("Unlock and save")), 15000))
        assertTrue("Username carried over", device.hasObject(By.text("new@example.test")))
        assertTrue("Password stays masked", device.hasObject(By.desc("Password hidden")))
        device.findObject(By.clazz("android.widget.EditText").hasDescendant(By.text("Passphrase or recovery key"))).text = secret
        device.findObject(By.text("Unlock and save")).click()
        assertTrue("Save screen closes", device.wait(Until.gone(By.text("Save login")), 30000))
        val entry = saved().single()
        assertEquals("new@example.test", entry.username)
        assertEquals("Synthetic-Signup-42!", entry.password)
        assertEquals("", entry.url)
        assertEquals(listOf(fixture), AutofillTrust.linkedApps(entry))
    }

    @Test
    fun aFilledLoginIsRememberedForTheAppAndOfferedFirstNextTime() = withAutofill(
        listOf(
            SavedPassword("Fixture login", "Synthetic-Password-42!", username = "fixture@example.test"),
            SavedPassword("Other login", "Synthetic-Other-42!", username = "other@example.test")
        )
    ) {
        openChooser()
        assertTrue("An app sees every login until one is linked", device.hasObject(By.text("Other login")))
        device.findObject(By.text("Fixture login")).click()
        device.wait(Until.hasObject(By.text("Fill login").enabled(true)), 15000)
        device.findObject(By.text("Fill login")).click()
        assertTrue("Password filled", device.wait(Until.hasObject(By.pkg(fixture).text("Synthetic-Password-42!")), 15000))
        assertEquals(listOf(fixture), AutofillTrust.linkedApps(saved().first { it.name == "Fixture login" }))

        openChooser()
        assertTrue("Only the linked login is offered", device.wait(Until.gone(By.text("Other login")), 5000))
        assertTrue("Other logins stay one tap away", device.hasObject(By.text("Show all saved logins")))
        val entry = saved().first { it.name == "Fixture login" }
        val signedBySomeoneElse = AutofillOrigin(fixture, null, trustedBrowser = false, signers = listOf("00:11"))
        assertEquals("Its signer is remembered", AppLink.OTHER_SIGNER, AutofillTrust.appLink(entry, signedBySomeoneElse))
    }

    @Test
    fun anAppSignedBySomeoneElseIsNotOfferedTheLoginAndTheUserIsWarned() = withAutofill(
        listOf(
            SavedPassword("Fixture login", "Synthetic-Password-42!", extras = mapOf(AutofillTrust.APPS_KEY to otherSigner())),
            SavedPassword("Other login", "Synthetic-Other-42!")
        )
    ) {
        openChooser()
        assertTrue("Warning", device.hasObject(By.textStartsWith("You used Fixture login in an app with this name before")))
        assertTrue("Every login is listed, as for an unknown app", device.hasObject(By.text("Other login")))
    }

    /** Android 12 and later drop such a tap themselves. Before that the app does, and says why. */
    @Test
    fun aTapThroughAnotherAppsWindowOpensNothing() = withAutofill(
        listOf(SavedPassword("Fixture login", "Synthetic-Password-42!"))
    ) {
        openUnlock()
        device.findObject(By.clazz("android.widget.EditText")).text = secret
        drawOver(true)
        try {
            device.findObject(By.text("Unlock and choose login")).click()
            if (Build.VERSION.SDK_INT < 31) {
                val reason = By.textStartsWith("Another app is drawing over this screen")
                assertTrue("It says why", device.wait(Until.hasObject(reason), 5000))
            }
            assertNull("The vault stays closed", device.wait(Until.findObject(By.text("Fixture login")), 8000))
        } finally {
            drawOver(false)
        }
        device.findObject(By.text("Unlock and choose login")).click()
        assertTrue("The same tap works without the window", device.wait(Until.hasObject(By.text("Fixture login")), 20000))
    }

    private fun drawOver(on: Boolean) {
        shell("appops set $fixture SYSTEM_ALERT_WINDOW ${if (on) "allow" else "default"}")
        shell("am broadcast -n $fixture/${OverlayFixtureReceiver::class.java.name} --ez on $on")
        val deadline = SystemClock.uptimeMillis() + 10_000
        while (OverlayFixtureReceiver.TITLE in shell("dumpsys window windows") != on) {
            assertTrue("The other app's window", SystemClock.uptimeMillis() < deadline)
            SystemClock.sleep(200)
        }
        SystemClock.sleep(1000)
    }

    private val fixture get() = instrumentation.context.packageName

    private fun otherSigner() = listOf(fixture, "$fixture@00:11")

    private fun openUnlock() {
        shell("am start -W -S -n $fixture/${AutofillFixtureActivity::class.java.name}")
        assertTrue(device.wait(Until.hasObject(By.text("Request Autofill")), 15000))
        device.findObject(By.text("Request Autofill")).click()
        val suggestion = By.textStartsWith("Use saved login")
        assertTrue("Autofill suggestion", device.wait(Until.hasObject(suggestion), 15000))
        device.findObject(suggestion).click()
        assertTrue(device.wait(Until.hasObject(By.text("Unlock and choose login")), 15000))
    }

    private fun openChooser() {
        openUnlock()
        device.findObject(By.clazz("android.widget.EditText")).text = secret
        device.findObject(By.text("Unlock and choose login")).click()
        assertTrue("Account chooser", device.wait(Until.hasObject(By.text("Fixture login")), 20000))
    }
}
