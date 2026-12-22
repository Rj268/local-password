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
class VaultWriterDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val secret = "review-test-passphrase"
    private lateinit var model: PasswordModel

    @Before fun openSyntheticVault() {
        check(context.packageName == "app.localpassword.reviewtest") {
            "Device tests require the isolated reviewtest installation; never seed a real vault."
        }
        val (blob, opened) = Vault.create(
            secret,
            "one two three four five six seven eight",
            listOf(
                SavedPassword("Mail", "Synthetic-Mail-Password-42!"),
                SavedPassword("Bank", "Synthetic-Bank-Password-42!")
            )
        )
        opened.dek.fill(0)
        VaultFileStore.write(context, blob)
        model = onMain { PasswordModel(context.applicationContext as Application) }
        onMain { model.unlock(secret, thenSave = false) }
        waitFor("vault unlocked") { onMain { model.unlocked && model.saved.size == 2 } }
    }

    @After fun lock() {
        onMain { model.lockVault() }
    }

    @Test fun quickChangesAreAllKept() {
        onMain {
            val mail = model.saved.first { it.name == "Mail" }
            val bank = model.saved.first { it.name == "Bank" }
            model.toggleFavorite(mail)
            model.toggleArchived(bank)
            model.toggleFavorite(mail)
            model.duplicateEntry(bank)
        }
        waitFor("all four changes written") { onDisk().size == 3 }
        waitFor("model idle") { onMain { !model.busy } }
        val stored = onDisk().associateBy { it.name }
        assertFalse("two favorite toggles cancel out", stored.getValue("Mail").favorite)
        assertTrue("archive kept", stored.getValue("Bank").archived)
        assertTrue("duplicate kept", "Bank (copy)" in stored)
        assertEquals(stored.keys, onMain { model.saved.map { it.name }.toSet() })
    }

    @Test fun lockingDuringAChangeStaysLocked() {
        onMain {
            model.toggleFavorite(model.saved.first { it.name == "Mail" })
            model.lockVault()
        }
        waitFor("change written") { onDisk().first { it.name == "Mail" }.favorite }
        Thread.sleep(500)
        onMain {
            assertFalse("still locked", model.unlocked)
            assertTrue("nothing shown", model.saved.isEmpty())
        }
    }

    @Test fun deletingTheVaultLeavesNothingBehind() {
        onMain { model.toggleFavorite(model.saved.first { it.name == "Mail" }) }
        waitFor("change written") { onDisk().first { it.name == "Mail" }.favorite }
        VaultFileStore.backup(context, VaultBackups.BEFORE_IMPORT)
        assertTrue(VaultBackups.list(VaultBackups.directory(context.filesDir)).isNotEmpty())
        onMain {
            model.setWifiSync(true)
            model.deleteVault()
        }
        waitFor("vault deleted") { !VaultFileStore.exists(context) && onMain { !model.busy } }
        Thread.sleep(1_500)
        onMain {
            assertFalse("nothing wrote it back", model.hasVault())
            assertFalse(model.unlocked)
            assertFalse("the app is not left locked", model.appLocked)
            assertFalse(model.wifiSyncEnabled)
            assertFalse(model.wifiFolder().exists())
        }
        assertTrue(VaultBackups.list(VaultBackups.directory(context.filesDir)).isEmpty())
    }

    private fun onDisk(): List<SavedPassword> {
        val opened = Vault.open(secret, VaultFileStore.read(context))
        opened.dek.fill(0)
        return opened.items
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
