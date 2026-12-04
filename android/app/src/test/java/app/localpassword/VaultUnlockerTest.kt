package app.localpassword

import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class VaultUnlockerTest {
    private val recovery = "alpha bravo charlie delta echo foxtrot golf hotel"
    private val file = Vault.create("correct horse battery", recovery, listOf(SavedPassword("Mail", "secret"))).first

    @Test
    fun theRightSecretOpensTheVault() = runBlocking {
        val unlocker = VaultUnlocker(read = { file.copyOf() })
        assertEquals("Mail", unlocker.open("correct horse battery", unlocker.begin())!!.items.single().name)
        assertEquals("Mail", unlocker.open(recovery, unlocker.begin())!!.items.single().name)
    }

    @Test
    fun theWrongSecretThrows() {
        val unlocker = VaultUnlocker(read = { file.copyOf() })
        assertThrows(VaultException::class.java) {
            runBlocking { unlocker.open("wrong horse battery", unlocker.begin()) }
        }
    }

    @Test
    fun aCancelWhileTheKeyIsDerivedDiscardsTheResult() = runBlocking {
        lateinit var unlocker: VaultUnlocker
        unlocker = VaultUnlocker(read = {
            // The app went to the background after the passphrase was submitted.
            unlocker.cancel()
            file.copyOf()
        })
        val attempt = unlocker.begin()
        assertNull(unlocker.open("correct horse battery", attempt))
        assertFalse(unlocker.isCurrent(attempt))
        assertTrue(unlocker.isCurrent(unlocker.begin()))
    }

    @Test
    fun theFileCopyIsWipedOnlyWhenAsked() = runBlocking {
        val reads = mutableListOf<ByteArray>()
        val read: suspend () -> ByteArray = { file.copyOf().also { reads += it } }
        VaultUnlocker(read).open("correct horse battery", 0)
        VaultUnlocker(read, wipeRead = true).open("correct horse battery", 0)
        assertTrue(reads[0].contentEquals(file))
        assertTrue(reads[1].all { it == 0.toByte() })
    }
}
