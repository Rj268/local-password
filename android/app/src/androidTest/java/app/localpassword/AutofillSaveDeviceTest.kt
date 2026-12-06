package app.localpassword

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Until
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AutofillSaveDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val secret = "review-test-passphrase"

    private fun withAutofill(items: List<SavedPassword>, body: AutofillDeviceFixture.() -> Unit) {
        val fixture = AutofillDeviceFixture(instrumentation)
        fixture.use {
            val (blob, opened) = Vault.create(secret, "one two three four five six seven eight", items)
            opened.dek.fill(0)
            VaultFileStore.write(context, blob)
            body()
        }
    }

    private fun saved(): List<SavedPassword> = Vault.open(secret, VaultFileStore.read(context)).items

    @Test
    fun signingUpOffersToSaveAndStoresTheLoginForTheApp() = withAutofill(emptyList()) {
        launch(SignupFixtureActivity::class.java, "Create account")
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
        assertEquals(listOf(fixturePackage), AutofillTrust.linkedApps(entry))
    }

    @Test
    fun aFilledLoginIsRememberedForTheAppAndOfferedFirstNextTime() = withAutofill(
        listOf(
            SavedPassword("Fixture login", "Synthetic-Password-42!", username = "fixture@example.test"),
            SavedPassword("Other login", "Synthetic-Other-42!", username = "other@example.test")
        )
    ) {
        openUnlockScreen()
        unlock(secret, "Fixture login")
        assertTrue("An app sees every login until one is linked", device.hasObject(By.text("Other login")))
        device.findObject(By.text("Fixture login")).click()
        fillChosenLogin()
        assertTrue("Password filled", fixtureShows("Synthetic-Password-42!"))
        assertEquals(listOf(fixturePackage), AutofillTrust.linkedApps(saved().first { it.name == "Fixture login" }))

        openUnlockScreen()
        unlock(secret, "Fixture login")
        assertTrue("Only the linked login is offered", device.wait(Until.gone(By.text("Other login")), 5000))
        assertTrue("Other logins stay one tap away", device.hasObject(By.text("Show all saved logins")))
    }
}
