package app.localpassword

import android.app.Application
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** Deleting passkeys from the vault screen: the deletion is recorded, and a login left empty is removed with Undo. */
@RunWith(AndroidJUnit4::class)
class PasskeyDeleteDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val secret = "review-test-passphrase"
    private lateinit var model: PasswordModel

    private fun key(credential: String, user: String): JSONObject = JSONObject()
        .put("credential_id", credential)
        .put("rp_id", "forum.example")
        .put("algorithm", -7)
        .put("private_key", "c3ludGhldGljLWtleQ")
        .put("user_handle", "dXNlci0x")
        .put("user_name", user)
        .put("created", "2026-12-01T10:00:00Z")

    @Before fun openSyntheticVault() {
        check(context.packageName == "app.localpassword.reviewtest") {
            "Device tests require the isolated reviewtest installation; never seed a real vault."
        }
        val (blob, opened) = Vault.create(
            secret,
            "one two three four five six seven eight",
            listOf(
                SavedPassword(
                    "Forum",
                    "Synthetic-Forum-Password-42!",
                    extras = mapOf("passkeys" to JSONArray().put(key("YQ", "sam")).put(key("Yg", "work")))
                ),
                SavedPassword("Shop", "", extras = mapOf("passkeys" to JSONArray().put(key("Yw", "sam"))))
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

    @Test fun deletingOnePasskeyKeepsTheLoginAndRecordsIt() {
        onMain {
            model.requestDeletePasskey(model.saved.first { it.name == "Forum" }, "YQ")
            model.confirmDeletePasskey()
        }
        waitFor("deletion written") { Passkeys.passkeysOf(onDisk().getValue("Forum").extras).size == 1 }
        val forum = onDisk().getValue("Forum")
        assertEquals("Synthetic-Forum-Password-42!", forum.password)
        assertEquals(listOf("Yg"), Passkeys.passkeysOf(forum.extras).map { it.getString("credential_id") })
        assertTrue("deletion recorded for sync", "YQ" in Passkeys.deletionsOf(forum.extras))
    }

    @Test fun cancelDeletesNothing() {
        onMain {
            model.requestDeletePasskey(model.saved.first { it.name == "Forum" }, "YQ")
            model.cancelDeletePasskey()
            model.confirmDeletePasskey()
        }
        Thread.sleep(500)
        assertEquals(2, Passkeys.passkeysOf(onDisk().getValue("Forum").extras).size)
    }

    @Test fun deletingTheOnlyPasskeyOfAPasskeyOnlyLoginRemovesItWithUndo() {
        onMain {
            model.requestDeletePasskey(model.saved.first { it.name == "Shop" }, "Yw")
            model.confirmDeletePasskey()
        }
        waitFor("login removed") { "Shop" !in onDisk() }
        waitFor("model idle") { onMain { !model.busy } }
        assertEquals("Shop", onMain { model.lastRemoved?.name })
        onMain { model.undoRemove() }
        waitFor("login restored") { "Shop" in onDisk() }
        assertFalse(Passkeys.passkeysOf(onDisk().getValue("Shop").extras).isEmpty())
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
