package app.localpassword

import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

/** The same cases tests/test_passkeys.py checks on the computer. */
class PasskeysTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/passkey_format_vectors.json")!!.reader().readText())

    private fun cases(section: String): List<JSONObject> =
        vectors.getJSONArray(section).let { array -> (0 until array.length()).map { array.getJSONObject(it) } }

    private fun extras(obj: JSONObject): Map<String, Any?> = Passkeys.extrasOf(obj)

    private fun canonical(value: Any?): String = when (value) {
        is JSONObject -> value.keys().asSequence().sorted().joinToString(",", "{", "}") {
            JSONObject.quote(it) + ":" + canonical(value.opt(it))
        }

        is JSONArray -> (0 until value.length()).joinToString(",", "[", "]") { canonical(value.opt(it)) }

        is Map<*, *> -> canonical(JSONObject(value))

        is String -> JSONObject.quote(value)

        else -> value.toString()
    }

    private fun syntheticKey(credential: String = "Y3JlZC0x"): JSONObject = JSONObject()
        .put("credential_id", credential)
        .put("rp_id", "forum.example")
        .put("algorithm", -7)
        .put("private_key", "c3ludGhldGljLWtleQ")
        .put("user_handle", "dXNlci0x")
        .put("created", "2026-12-01T10:00:00Z")

    private fun passkeyOnly(name: String = "Forum") =
        SavedPassword(name, "", url = "https://forum.example", extras = mapOf("passkeys" to JSONArray().put(syntheticKey())))

    @Test
    fun whichPasskeysAreValid() {
        val rows = cases("valid")
        assertTrue(rows.size >= 15)
        for (case in rows) {
            assertEquals(case.getBoolean("valid"), Passkeys.isValid(case.get("passkey")), case.getString("why"))
        }
    }

    @Test
    fun listingPasskeys() {
        for (case in cases("lists")) {
            val found = Passkeys.passkeysOf(extras(case.getJSONObject("extras"))).map { it.getString("credential_id") }
            val expect = case.getJSONArray("credential_ids").let { list -> (0 until list.length()).map { list.getString(it) } }
            assertEquals(expect, found, case.getString("why"))
        }
    }

    @Test
    fun passkeyOnlyEntries() {
        for (case in cases("passkey_only")) {
            assertEquals(case.getBoolean("passkey_only"), Passkeys.entryIsPasskeyOnly(case.getJSONObject("entry")), case.getString("why"))
        }
    }

    @Test
    fun merging() {
        for (case in cases("merge")) {
            val versions = case.getJSONArray("versions").let { list -> (0 until list.length()).map { extras(list.getJSONObject(it)) } }
            assertEquals(canonical(case.getJSONObject("expect")), canonical(Passkeys.mergeExtras(versions)), case.getString("why"))
        }
    }

    @Test
    fun deleting() {
        for (case in cases("delete")) {
            val result = Passkeys.withoutPasskey(
                extras(case.getJSONObject("extras")),
                case.getString("credential_id"),
                case.getString("now")
            )
            assertEquals(canonical(case.getJSONObject("expect")), canonical(result), case.getString("why"))
        }
    }

    @Test
    fun aPasskeyOnlyLoginIsSavedAsVersion3AndReadBack() {
        val items = listOf(SavedPassword("Email", "secret"), passkeyOnly())
        val text = Vault.encodedForTest(items)
        assertEquals(3, JSONObject(text).getInt("version"))
        val read = Vault.parseSaved(text)
        assertEquals(listOf("Email" to "secret", "Forum" to ""), read.map { it.name to it.password })
        assertTrue(Passkeys.isPasskeyOnly(read[1]))
        val both = SavedPassword("Forum", "pw", extras = mapOf("passkeys" to JSONArray().put(syntheticKey())))
        assertEquals(2, JSONObject(Vault.encodedForTest(listOf(both))).getInt("version"))
    }

    @Test
    fun anEmptyPasswordWithoutAPasskeyIsStillRefused() {
        assertThrows<VaultException> { Vault.encodedForTest(listOf(SavedPassword("Forum", ""))) }
    }

    @Test
    fun aSyncCopyIsVersion2OnlyWithAPasskeyOnlyLogin() {
        val email = Vault.entryJson(SavedPassword("Email", "x"))
        val plain =
            DeviceCopy("e".repeat(16), "2026-12-01T00:00:00Z", mapOf("Email" to StampedEntry(email, "2026-12-01T00:00:00Z")), emptyMap())
        assertEquals(1, JSONObject(String(FolderSync.encode(plain))).getInt("version"))
        val entry = Vault.entryJson(passkeyOnly())
        val withKey =
            DeviceCopy("e".repeat(16), "2026-12-01T00:00:00Z", mapOf("Forum" to StampedEntry(entry, "2026-12-01T00:00:00Z")), emptyMap())
        val raw = FolderSync.encode(withKey)
        assertEquals(2, JSONObject(String(raw)).getInt("version"))
        assertEquals(canonical(entry), canonical(FolderSync.decode(raw).entries.getValue("Forum").entry))
    }

    @Test
    fun passwordChecksAndAutofillSkipPasskeyOnlyLogins() {
        val items = listOf(passkeyOnly(), passkeyOnly("Shop"), SavedPassword("Mail", "abc"))
        assertFalse(RecoveryWords.holdsPassword(items[0]))
        assertEquals(listOf("Mail"), RecoveryWords.passwordEntries(items).map { it.name })
        assertTrue(Vault.reusedPasswordGroups(items).isEmpty())
        assertFalse(Vault.entryNeedsAttention(items[0], items))
        for (filter in HealthReview.entries) assertFalse(filter.matches(items[0], items), filter.name)
    }

    @Test
    fun aPasskeyOnlyLoginCanGetAPasswordWithoutAnEmptyHistory() {
        val changed = Vault.withChangedPassword(passkeyOnly(), "new-secret")
        assertEquals("new-secret", changed.password)
        assertTrue(changed.history.isEmpty())
    }

    @Test
    fun aLoginWithAPasskeyMayDropItsPassword() {
        val changed = Vault.withChangedPassword(passkeyOnly().copy(password = "old-secret"), "")
        assertEquals("", changed.password)
        assertEquals(listOf("old-secret"), changed.history.map { it.password })
    }

    @Test
    fun aLoginWithoutAPasskeyStillNeedsAPassword() {
        assertThrows<VaultException> { Vault.withChangedPassword(SavedPassword("Mail", "secret"), "") }
    }

    @Test
    fun duplicateLeavesThePasskeysOnTheOriginal() {
        val item = passkeyOnly().copy(password = "secret", extras = passkeyOnly().extras + ("passkeys_deleted" to JSONArray()))
        val copies = Vault.duplicateEntry(listOf(item), item, "2026-12-12T00:00:00Z")
        assertEquals("secret", copies[0].password)
        assertFalse(copies[0].extras.containsKey("passkeys"))
        assertFalse(copies[0].extras.containsKey("passkeys_deleted"))
        assertEquals(1, Passkeys.passkeysOf(copies[1].extras).size)
    }

    @Test
    fun aPasskeyOnlyLoginIsNotDuplicated() {
        assertThrows<VaultException> { Vault.duplicateEntry(listOf(passkeyOnly()), passkeyOnly()) }
    }

    @Test
    fun syncDoesNotRememberAnEmptyPassword() {
        val before = passkeyOnly().copy(created = "2026-12-01T00:00:00Z", modified = "2026-12-01T00:00:00Z")
        val device = "a".repeat(16)
        val base = FolderSync.merge(listOf(before), null, emptyList(), device, "2026-12-02T00:00:00Z").copy
        val withPassword = before.copy(password = "new-secret", modified = "2026-12-12T00:00:00Z")
        val merged = FolderSync.merge(
            listOf(withPassword),
            base,
            listOf(base.copy(device = "b".repeat(16))),
            device,
            "2026-12-13T00:00:00Z"
        )
        val item = merged.items.single()
        assertEquals("new-secret", item.password)
        assertTrue(item.history.isEmpty())
    }

    @Test
    fun noPasswordWarningsForAPasskeyOnlyLogin() {
        val old = passkeyOnly().copy(modified = "2020-01-01T00:00:00Z")
        assertEquals("", Vault.strengthWarningFor(old))
        assertEquals("", Vault.staleWarningFor(old))
    }
}
