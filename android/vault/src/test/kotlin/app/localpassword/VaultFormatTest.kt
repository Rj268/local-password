package app.localpassword

import java.io.File
import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

/** The vault file format in docs/VAULT_FORMAT.md, checked against the vectors the desktop also reads. */
class VaultFormatTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/format_vectors.json")!!.readBytes().toString(Charsets.UTF_8))
    private val vaults = vectors.getJSONArray("vaults").let { list ->
        (0 until list.length()).associate { list.getJSONObject(it).let { vault -> vault.getString("name") to vault } }
    }
    private val passphrase = "vector café passphrase"
    private val recovery = "alpha bravo charlie delta echo foxtrot golf hotel"

    private fun bytes(vault: String): ByteArray = hex(vaults.getValue(vault).getString("file"))

    private fun hex(text: String): ByteArray = ByteArray(text.length / 2) { text.substring(it * 2, it * 2 + 2).toInt(16).toByte() }

    private fun outcome(secret: String, blob: ByteArray): String = try {
        Vault.open(secret, blob)
        "opens"
    } catch (exc: VaultException) {
        val message = exc.message.orEmpty()
        when {
            message.startsWith("That passphrase") -> "wrong_secret"
            "damaged" in message || "could not be verified" in message -> "damaged"
            else -> throw exc
        }
    }

    private fun entryJson(item: SavedPassword): Map<String, Any?> = mapOf(
        "name" to item.name,
        "password" to item.password,
        "username" to item.username,
        "url" to item.url,
        "notes" to item.notes,
        "category" to item.category,
        "favorite" to item.favorite,
        "archived" to item.archived,
        "created" to item.created,
        "modified" to item.modified,
        "last_used" to item.lastUsed,
        "history" to item.history.map { mapOf("password" to it.password, "replaced_at" to it.replacedAt) },
        "extras" to item.extras
    )

    private fun expectedEntries(vault: String): List<Any?> = vaults.getValue(vault).getJSONArray("entries").plain()

    private fun cases(key: String): List<JSONObject> = vectors.getJSONArray(key).let { list ->
        (0 until list.length()).map { list.getJSONObject(it) }
    }

    @Test
    fun androidReadsTheEntriesAndTheDataKey() {
        for (name in vaults.keys) {
            val opened = Vault.open(passphrase, bytes(name))
            assertEquals(expectedEntries(name), opened.items.map(::entryJson), name)
            assertEquals(vaults.getValue(name).getString("data_key"), opened.dek.joinToString("") { "%02x".format(it) }, name)
            val header = vaults.getValue(name).getJSONObject("header")
            assertEquals(listOf(header.getInt("n"), header.getInt("r"), header.getInt("p")), listOf(opened.n, opened.r, opened.p), name)
        }
    }

    @Test
    fun unlockOutcomes() {
        for (case in cases("unlock")) {
            assertEquals(
                case.getString("outcome"),
                outcome(case.getString("secret"), bytes(case.getString("vault"))),
                case.getString("why")
            )
        }
    }

    @Test
    fun damagedFiles() {
        for (case in cases("damaged")) {
            var blob = bytes(case.getString("vault"))
            if (case.has("flip_byte")) {
                val index = case.getInt("flip_byte")
                blob[index] = (blob[index].toInt() xor 1).toByte()
            }
            if (case.has("truncate")) {
                blob = blob.copyOfRange(0, case.getInt("truncate"))
            }
            if (case.has("set_n")) {
                val n = case.getInt("set_n")
                for (index in 0 until 4) blob[4 + index] = (n ushr (24 - 8 * index)).toByte()
            }
            assertEquals(case.getString("outcome"), outcome(case.getString("secret"), blob), case.getString("why"))
        }
    }

    @Test
    fun plaintextLayouts() {
        for (case in cases("plaintext")) {
            val why = case.getString("why")
            val got = try {
                val items = Vault.parseSaved(case.getString("plaintext"))
                val names = case.getJSONArray("names").let { list -> (0 until list.length()).map { list.getString(it) } }
                assertEquals(names, items.map { it.name }, why)
                "opens"
            } catch (exc: VaultException) {
                if (exc.message == Vault.NEWER_VAULT) "newer" else "damaged"
            } catch (_: Exception) {
                // decodeSaved turns any other parse failure into "damaged".
                "damaged"
            }
            assertEquals(case.getString("outcome"), got, why)
        }
    }

    @Test
    fun thisReleaseStillWritesTheBareListAndN215() {
        assertEquals(1 shl 15, Vault.SCRYPT_N)
        assertEquals(1 shl 18, Vault.MAX_READ_SCRYPT_N)
        assertEquals(Vault.MAX_READ_SCRYPT_N, vaults.getValue("lpv2-next").getJSONObject("header").getInt("n"))
    }

    @Test
    fun anLpv1VaultOpensButIsNeverWritten() {
        val opened = Vault.open(passphrase, bytes("lpv1"))
        assertEquals(expectedEntries("lpv1"), opened.items.map(::entryJson))
        val refused = assertThrows<VaultException> { Vault.seal(opened, opened.items) }
        assertTrue(refused.message.orEmpty().contains("can only be read"))
    }

    @Test
    fun resealedVectorStillOpensWithBothSecrets() {
        val opened = Vault.open(passphrase, bytes("lpv2"))
        val resealed = Vault.seal(opened, opened.items)
        for (secret in listOf(passphrase, recovery)) {
            assertEquals(expectedEntries("lpv2"), Vault.open(secret, resealed).items.map(::entryJson))
        }
    }

    /** Writes build/format/android.vault; copy it to src/test/resources to refresh the desktop's fixture. */
    @Test
    fun vaultCreatedOnAndroidOpensWithBothSecrets() {
        val items = Vault.open(passphrase, bytes("lpv2")).items
        val (blob, _) = Vault.create(passphrase, recovery, items)
        assertTrue(String(blob.copyOfRange(0, 4), Charsets.US_ASCII) == "LPV2")
        for (secret in listOf(passphrase, recovery)) {
            assertEquals(expectedEntries("lpv2"), Vault.open(secret, blob).items.map(::entryJson))
        }
        File("build/format").apply { mkdirs() }.resolve("android.vault").writeBytes(blob)
    }
}

private fun JSONArray.plain(): List<Any?> = (0 until length()).map { normalize(get(it)) }

private fun normalize(value: Any?): Any? = when (value) {
    is JSONObject -> value.keys().asSequence().associateWith { normalize(value.get(it)) }
    is JSONArray -> value.plain()
    JSONObject.NULL -> null
    else -> value
}
