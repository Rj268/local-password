package app.localpassword

import android.app.Application
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CsvImportDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val secret = "Quiet-Harbor-Lantern-Orbit-73"
    private val csv = "folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp\n" +
        "Work,0,login,Mail,,,0,https://mail.example.com,ada@example.com,Synthetic-Mail-Password-42!,\n" +
        ",0,login,Bank,,,0,https://bank.example.com,ada,Synthetic-Bank-Password-42!,\n"
    private lateinit var model: PasswordModel

    @Before fun startWithoutAVault() {
        check(context.packageName == "app.localpassword.reviewtest") {
            "Device tests require the isolated reviewtest installation; never touch a real vault."
        }
        VaultFileStore.file(context).delete()
        model = onMain { PasswordModel(context.applicationContext as Application) }
    }

    @After fun cleanUp() {
        onMain { model.lockVault() }
        VaultFileStore.file(context).delete()
    }

    @Test fun firstImportCreatesTheVaultFromTheCsv() {
        onMain { model.importCsv(csv) }
        waitFor("passphrase requested") { onMain { model.askNewPassphrase } }
        assertFalse("nothing written before a passphrase", VaultFileStore.exists(context))
        onMain { model.createVault(secret, secret) }
        waitFor("recovery key shown") { onMain { model.recoveryKey != null } }
        val opened = Vault.open(secret, VaultFileStore.read(context))
        opened.dek.fill(0)
        assertEquals(setOf("Mail", "Bank"), opened.items.map { it.name }.toSet())
        assertEquals("Work", opened.items.first { it.name == "Mail" }.category)
        onMain {
            assertEquals("saved", model.section)
            assertTrue(model.status.startsWith("Imported 2 entries"))
        }
    }

    @Test fun cancellingThePassphraseDropsTheImport() {
        onMain { model.importCsv(csv) }
        waitFor("passphrase requested") { onMain { model.askNewPassphrase } }
        onMain { model.cancelNewVault() }
        onMain { model.createVault(secret, secret) }
        waitFor("model idle") { onMain { !model.busy } }
        assertFalse("the CSV entries were not sealed later", VaultFileStore.exists(context))
    }

    @Test fun aCsvWithoutPasswordsAsksForNothing() {
        onMain { model.importCsv("name,username\nMail,ada\n") }
        waitFor("error shown") { onMain { model.error.isNotEmpty() } }
        onMain {
            assertEquals("That CSV file needs a password column.", model.error)
            assertFalse(model.askNewPassphrase)
        }
    }

    private fun <T> onMain(block: () -> T): T {
        var result: Result<T>? = null
        instrumentation.runOnMainSync { result = runCatching(block) }
        return result!!.getOrThrow()
    }

    private fun waitFor(what: String, condition: () -> Boolean) {
        val deadline = System.currentTimeMillis() + 30_000
        while (System.currentTimeMillis() < deadline) {
            if (condition()) return
            Thread.sleep(100)
        }
        throw AssertionError("Timed out waiting for $what")
    }
}
