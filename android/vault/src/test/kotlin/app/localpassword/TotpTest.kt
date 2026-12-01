package app.localpassword

import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

class TotpTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/totp_vectors.json")!!.reader().readText())

    @Test
    fun codesMatchTheSharedVectors() {
        val codes = vectors.getJSONArray("codes")
        for (index in 0 until codes.length()) {
            val case = codes.getJSONObject(index)
            val got = Totp.code(Totp.parse(case.getString("setup")), case.getLong("time"))
            assertEquals(case.getString("code") to case.getInt("seconds_left"), got, case.toString())
        }
    }

    @Test
    fun storedFormIsNormalizedLikeTheDesktop() {
        val stored = vectors.getJSONArray("stored")
        for (index in 0 until stored.length()) {
            val case = stored.getJSONObject(index)
            assertEquals(case.getString("stored"), Totp.clean(case.getString("input")))
        }
    }

    @Test
    fun unusableSetupKeysAreRejected() {
        val rejected = vectors.getJSONArray("rejected")
        for (index in 0 until rejected.length()) {
            val text = rejected.getString(index)
            assertThrows<VaultException>(text) { Totp.parse(text) }
            assertThrows<VaultException>(text) { Totp.clean(text) }
        }
    }

    @Test
    fun entriesKeepTheKeyInExtrasAndImportKeepsUnreadableKeys() {
        val key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        val item = Totp.withKey(SavedPassword("Site", "secret", extras = mapOf("other" to 1)), key.lowercase())
        assertEquals(mapOf("other" to 1, "totp" to key), item.extras)
        assertNotNull(Totp.of(item))
        assertEquals(mapOf("other" to 1), Totp.withKey(item, "  ").extras)
        assertNull(Totp.of(SavedPassword("Site", "secret", extras = mapOf("totp" to "nope"))))
        assertEquals(mapOf("totp" to "nope"), Totp.imported("nope"))
        assertEquals(emptyMap<String, Any?>(), Totp.imported(""))
        assertEquals("123 456", Totp.grouped("123456"))
    }

    @Test
    fun csvImportsEachManagersColumnAndExportsTheKey() {
        val key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        for ((header, value) in listOf("login_totp" to key.lowercase(), "OTPAuth" to "otpauth://totp/S?secret=$key", "TOTP" to key)) {
            val items = Vault.parsePasswordCsv("name,password,$header\nSite,secret,$value\n")
            assertNotNull(Totp.of(items.single()), header)
        }
        val exported = Vault.formatPasswordCsv(listOf(SavedPassword("Site", "secret", extras = mapOf("totp" to key))))
        assertEquals("name,username,password,url,notes,category,totp", exported.lines().first())
        assertEquals(key, Totp.text(Vault.parsePasswordCsv(exported).single()))
    }

    @Test
    fun theKeySurvivesTheVault() {
        val key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        val (blob, _) = Vault.create(
            "correct horse battery",
            "alpha bravo charlie delta echo foxtrot golf hotel",
            listOf(SavedPassword("Site", "secret", extras = mapOf("totp" to key))),
        )
        assertEquals(key, Totp.text(Vault.open("correct horse battery", blob).items.single()))
    }
}
