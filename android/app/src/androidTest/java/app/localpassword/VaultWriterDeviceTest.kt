package app.localpassword

import android.app.Application
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class VaultWriterDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val secret = "review-test-passphrase"
    private val newSecret = "copper meadow drifting anchor"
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

    /**
     * Leaving the app can lock it at once, also just after "Change passphrase" was tapped. Nearly
     * always the lock comes first and nothing changes. On a slow device the change can have begun;
     * it then goes through with every login, and shows the new recovery key.
     */
    @Test fun lockingAsAPassphraseChangeBeginsLosesNothing() {
        onMain { model.confirmChangeCurrent(secret) }
        waitFor("current passphrase accepted") { onMain { model.askChangeNew && !model.busy } }
        // Autofill saves a login into the file, which the app has not read yet.
        val file = Vault.open(secret, VaultFileStore.read(context))
        VaultFileStore.write(context, Vault.seal(file, file.items + SavedPassword("Shop", "Synthetic-Shop-Password-42!")))
        val before = VaultFileStore.read(context)
        onMain {
            model.confirmChangeNew(newSecret, newSecret)
            model.lockVault()
        }
        waitFor("the change ended") { onMain { !model.busy } }
        assertFalse("the app stays locked", onMain { model.unlocked })
        if (onMain { model.recoveryKey } == null) {
            assertArrayEquals("the file is as it was", before, VaultFileStore.read(context))
            assertEquals(context.getString(R.string.unlock_the_vault_before_changing_the), onMain { model.error })
        } else {
            assertEquals(setOf("Mail", "Bank", "Shop"), onDisk(newSecret).map { it.name }.toSet())
            assertThrows(VaultException::class.java) { onDisk(secret) }
        }
    }

    @Test fun changingThePassphraseKeepsEveryLogin() {
        onMain { model.confirmChangeCurrent(secret) }
        waitFor("current passphrase accepted") { onMain { model.askChangeNew && !model.busy } }
        val file = Vault.open(secret, VaultFileStore.read(context))
        VaultFileStore.write(context, Vault.seal(file, file.items + SavedPassword("Shop", "Synthetic-Shop-Password-42!")))
        onMain { model.confirmChangeNew(newSecret, newSecret) }
        waitFor("passphrase changed") { onMain { !model.busy && model.recoveryKey != null } }
        assertEquals(setOf("Mail", "Bank", "Shop"), onDisk(newSecret).map { it.name }.toSet())
        assertThrows(VaultException::class.java) { onDisk(secret) }
        onMain {
            model.startRecoveryCheck()
            val words = model.recoveryKey!!.split(" ")
            model.confirmRecoveryWords(model.recoveryCheckPositions!!.map { words[it] })
            assertNull("the recovery key was written down", model.recoveryKey)
        }
    }

    @Test fun nothingIsImportedWithoutABackup() {
        val csv = "name,password\nShop,Synthetic-Shop-Password-42!\n"
        val backups = VaultBackups.directory(context.filesDir)
        backups.deleteRecursively()
        // A file where the folder belongs, so that no copy can be made.
        assertTrue(backups.createNewFile())
        try {
            onMain { model.importCsv(csv) }
            waitFor("the import ended") { onMain { !model.busy } }
            assertEquals(context.getString(R.string.could_not_back_up_the_vault), onMain { model.error })
            assertEquals(2, onDisk().size)
            onMain { model.toggleFavorite(model.saved.first { it.name == "Mail" }) }
            waitFor("a change is saved also without the daily copy") { onDisk().first { it.name == "Mail" }.favorite }
        } finally {
            backups.delete()
        }
        onMain { model.importCsv(csv) }
        waitFor("imported") { onDisk().size == 3 }
        assertTrue(VaultBackups.list(backups).isNotEmpty())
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

    private fun onDisk(passphrase: String = secret): List<SavedPassword> {
        val opened = Vault.open(passphrase, VaultFileStore.read(context))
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
