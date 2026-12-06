package app.localpassword

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Until
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class SecurityDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private fun requireIsolatedInstall() {
        check(context.packageName == "app.localpassword.reviewtest") {
            "Device tests require the isolated reviewtest installation; never seed a real vault."
        }
    }

    @Test fun encryptionRequiresFreshBiometricAuthorization() {
        requireIsolatedInstall()
        val store = BiometricSecretStore(context)
        try {
            val cipher = store.encryptionCipher()
            val failed = runCatching { store.save(cipher, "synthetic-test-secret") }.isFailure
            assertTrue("Unapproved encryption must fail", failed)
            assertFalse(store.isEnrolled())
        } finally {
            store.clear()
        }
    }

    @Test fun unfinishedWriteRetainsPreviousVault() {
        requireIsolatedInstall()
        val original = "synthetic-original-vault".toByteArray()
        VaultFileStore.write(context, original)
        val file = android.util.AtomicFile(VaultFileStore.file(context))
        file.startWrite().use { it.write("incomplete-replacement".toByteArray()) }
        assertArrayEquals(original, VaultFileStore.read(context))
    }

    @Test fun fillsSyntheticLoginAfterVaultAuthentication() = AutofillDeviceFixture(instrumentation).use {
        val secret = "review-test-passphrase"
        val (blob, opened) = Vault.create(
            secret,
            "one two three four five six seven eight",
            listOf(SavedPassword("Fixture login", "Synthetic-Password-42!", username = "fixture@example.test"))
        )
        opened.dek.fill(0)
        VaultFileStore.write(context, blob)
        blob.fill(0)
        openUnlockScreen()
        unlock(secret, "Fixture login")
        assertTrue("Masked password is spoken as hidden", device.hasObject(By.desc("Password hidden")))
        device.findObject(By.text("Fixture login")).click()
        assertTrue(
            "Account row is one selectable radio option",
            device.wait(Until.hasObject(By.checkable(true).checked(true).hasDescendant(By.text("Fixture login"))), 5000)
        )
        fillChosenLogin()
        assertTrue("Username filled", fixtureShows("fixture@example.test"))
        assertTrue("Password filled", fixtureShows("Synthetic-Password-42!"))
    }
}
