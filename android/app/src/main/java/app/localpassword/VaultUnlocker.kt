package app.localpassword

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Opens the vault file with a passphrase or recovery key. The app and the autofill screen
 * share it, so both treat a lock that lands mid-unlock the same way.
 *
 * Deriving the key takes about a second. [cancel] (the app going to the background, or the
 * autofill screen closing) makes every attempt still deriving come back as null with its key
 * wiped, so a late unlock never reopens a vault that was just locked.
 *
 * Call it from one thread (the main thread); only the key derivation runs elsewhere.
 */
internal class VaultUnlocker(private val read: suspend () -> ByteArray, private val wipeRead: Boolean = false) {
    private var generation = 0

    /** Discards every attempt that began before now. */
    fun cancel() {
        generation++
    }

    /** Marks an attempt beginning now, for [open] and [isCurrent]. */
    fun begin(): Int = generation

    /** False once [cancel] ran after [attempt] began. */
    fun isCurrent(attempt: Int): Boolean = attempt == generation

    /**
     * The vault [secret] opens, or null when [cancel] ran after [attempt] began.
     * Throws [VaultException] when [secret] does not open it.
     */
    suspend fun open(secret: String, attempt: Int): OpenVault? {
        val blob = read()
        try {
            val vault = withContext(Dispatchers.Default) { Vault.open(secret, blob) }
            if (!isCurrent(attempt)) {
                vault.dek.fill(0)
                return null
            }
            return vault
        } finally {
            if (wipeRead) blob.fill(0)
        }
    }
}
