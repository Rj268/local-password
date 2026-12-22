package app.localpassword

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

/**
 * When a passkey signed in while the vault was locked (the usual case: Android shows the
 * passkeys right after an unlock, and the vault closes before the user picks one).
 *
 * The note (credential ID to time) is encrypted with an Android Keystore key that never
 * leaves the phone's secure hardware, and kept in the app's private files. The next unlock
 * in the app writes it into the vault as the passkey's last use and deletes it. Nothing
 * else is kept: no site, user name or key.
 */
internal object PasskeyUseNotes {
    private const val ALIAS = "local_password_passkey_use"
    private const val FILE = "passkey-use.bin"
    private const val MAX_NOTES = 100
    private const val IV_BYTES = 12

    private fun file(context: Context) = File(context.noBackupFilesDir, FILE)

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setKeySize(256)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(spec)
            generateKey()
        }
    }

    private fun readAll(context: Context): Map<String, String> {
        val bytes = try {
            file(context).takeIf { it.exists() }?.readBytes() ?: return emptyMap()
        } catch (_: Exception) {
            return emptyMap()
        }
        return try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes.copyOfRange(0, IV_BYTES)))
            val json = JSONObject(String(cipher.doFinal(bytes.copyOfRange(IV_BYTES, bytes.size)), Charsets.UTF_8))
            json.keys().asSequence().associateWith { json.optString(it) }.filterValues { it.isNotEmpty() }
        } catch (_: Exception) {
            emptyMap() // Unreadable (key reset, damaged): only a last-used date is lost.
        }
    }

    private fun writeAll(context: Context, notes: Map<String, String>) {
        val target = file(context)
        if (notes.isEmpty()) {
            target.delete()
            return
        }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        val sealed = cipher.iv + cipher.doFinal(JSONObject(notes).toString().toByteArray(Charsets.UTF_8))
        val temp = File(target.parentFile, "$FILE.tmp")
        temp.writeBytes(sealed)
        if (!temp.renameTo(target)) {
            target.delete()
            temp.renameTo(target)
        }
    }

    /** Notes that [credentialId] signed in at [stamp]. Never fails the sign-in. */
    @Synchronized
    fun record(context: Context, credentialId: String, stamp: String) {
        if (credentialId.isEmpty()) return
        try {
            val notes = LinkedHashMap(readAll(context))
            if (stamp > notes[credentialId].orEmpty()) notes[credentialId] = stamp
            val kept = notes.entries.sortedByDescending { it.value }.take(MAX_NOTES).associate { it.key to it.value }
            writeAll(context, kept)
        } catch (_: Exception) {
            // The sign-in still works; only its last-used date is not kept.
        }
    }

    /** Forgets every note, when the vault they are for is deleted. */
    @Synchronized
    fun clear(context: Context) {
        file(context).delete()
    }

    /** The notes waiting for the vault, credential ID to time. */
    @Synchronized
    fun pending(context: Context): Map<String, String> = readAll(context)

    /** Forgets the notes the vault now holds, unless a newer one replaced a note meanwhile. */
    @Synchronized
    fun saved(context: Context, written: Map<String, String>) {
        try {
            val left = readAll(context).filter { (id, stamp) -> written[id] != stamp }
            writeAll(context, left)
        } catch (_: Exception) {
            // Kept for the next unlock; writing the same date again changes nothing.
        }
    }
}
