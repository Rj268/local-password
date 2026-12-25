package app.localpassword

import android.app.Application
import android.content.Intent
import android.net.Uri
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** Website codes: a set-up link, the Codes view, Google Authenticator's codes and Android's "Open with". */
@RunWith(AndroidJUnit4::class)
class WebsiteCodesDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val secret = "review-test-passphrase"
    private val key = "JBSWY3DPEHPK3PXP"
    private lateinit var model: PasswordModel

    @Before fun prepareSyntheticVault() {
        check(context.packageName == "app.localpassword.reviewtest") {
            "Device tests require the isolated reviewtest installation; never seed a real vault."
        }
        val (blob, opened) = Vault.create(
            secret,
            "one two three four five six seven eight",
            listOf(
                SavedPassword("Shop", "Synthetic-Shop-Password-42!", username = "sam"),
                SavedPassword("Bank", "Synthetic-Bank-Password-42!")
            )
        )
        opened.dek.fill(0)
        VaultFileStore.write(context, blob)
        model = onMain { PasswordModel(context.applicationContext as Application) }
    }

    @After fun lock() {
        onMain { model.lockVault() }
    }

    private fun unlock() {
        onMain { model.unlock(secret, thenSave = false) }
        waitFor("vault unlocked") { onMain { model.unlocked && !model.busy } }
    }

    @Test fun aLinkWaitsForTheVaultThenGoesIntoTheMatchingLogin() {
        onMain { model.openCodeLink("otpauth://totp/Shop:sam?secret=$key&issuer=Shop") }
        assertTrue(onMain { model.askUnlock })
        assertNull(onMain { model.codeStep })
        unlock()
        onMain { model.takeWaitingCode() }
        val setup = (onMain { model.codeStep } as CodeStep.Place).setup
        assertEquals("Shop", onMain { WebsiteCodes.suggested(model.saved, setup)?.name })
        onMain { model.saveCode(setup, "Shop") }
        waitFor("code written") { SignIn.hasCode(onDisk().getValue("Shop").extras) }
        waitFor("model idle") { onMain { !model.busy } }
        assertEquals("Synthetic-Shop-Password-42!", onDisk().getValue("Shop").password)
        assertTrue(onMain { model.codesOnly })
        assertEquals(listOf("Shop"), onMain { model.filteredSaved().map { it.name } })
    }

    @Test fun aNewLoginNeedsNoPasswordAndKeepsItsCodeWhenEdited() {
        unlock()
        onMain { model.openCodeLink("otpauth://totp/Forum:sam?secret=$key&issuer=Forum") }
        val setup = (onMain { model.codeStep } as CodeStep.Place).setup
        onMain { model.saveCode(setup, null, "bank") }
        waitFor("a used name is refused") { onMain { model.codeProblem.isNotEmpty() && !model.busy } }
        onMain { model.saveCode(setup, null, "My forum") }
        waitFor("login written") { "My forum" in onDisk() }
        waitFor("model idle") { onMain { !model.busy } }
        onMain {
            model.beginEdit(model.saved.first { it.name == "My forum" })
            model.saveEdit(model.saved.first { it.name == "My forum" }.copy(notes = "synthetic"))
        }
        waitFor("edit written") { onDisk().getValue("My forum").notes == "synthetic" }
        val forum = onDisk().getValue("My forum")
        assertEquals("", forum.password)
        assertEquals("sam", forum.username)
        assertTrue(SignIn.isCodeOnly(forum))
    }

    @Test fun aSplitExportIsCollectedAndAdded() {
        unlock()
        fun part(index: Int, name: String, key: String) =
            CodeExport(listOf(CodeSetup("otpauth://totp/$name:sam?secret=$key&issuer=$name", name, "sam")), 0, 7, index, 2)
        val progress = ExportProgress().plus(part(0, "Shop", key)).plus(part(1, "Forum", "GEZDGNBVGY3TQOJQ"))
        assertTrue(progress.complete)
        onMain { model.addCodes(progress) }
        waitFor("codes written") { onDisk().values.count { SignIn.hasCode(it.extras) } == 2 }
        assertEquals(setOf("Shop", "Bank", "Forum"), onDisk().keys)
    }

    @Test fun androidOffersThisAppForSetUpLinks() {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse("otpauth://totp/Shop?secret=$key")).addCategory(Intent.CATEGORY_BROWSABLE)
        val found = context.packageManager.queryIntentActivities(intent, 0).map { it.activityInfo }
        assertTrue(found.any { it.packageName == context.packageName && it.name == SetupLinkActivity::class.java.name })
    }

    private fun onDisk(): Map<String, SavedPassword> {
        val opened = Vault.open(secret, VaultFileStore.read(context))
        opened.dek.fill(0)
        return opened.items.associateBy { it.name }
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
