package app.localpassword

import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

/** The same cases tests/test_website_codes.py checks on the computer. */
class WebsiteCodesTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/code_vectors.json")!!.reader().readText())
    private val key = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
    private val other = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    private val now = "2026-12-24T10:00:00Z"

    private fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }

    private fun setup(row: JSONObject) = CodeSetup(row.getString("stored"), row.getString("issuer"), row.getString("account"))

    private fun items(rows: JSONArray): List<SavedPassword> = rows.objects().map { row ->
        SavedPassword(
            row.getString("name"),
            "secret",
            username = row.optString("username"),
            url = row.optString("url"),
            archived = row.optBoolean("archived"),
            extras = row.optJSONObject("extras")?.let(Passkeys::extrasOf) ?: emptyMap()
        )
    }

    private fun codeOnly(name: String = "Forum", code: String = key) = SavedPassword(name, "", extras = mapOf("totp" to code))

    @Test
    fun aLinkInSharedText() {
        val link = "otpauth://totp/Shop:sam?secret=$key&issuer=Shop"
        assertEquals(link, WebsiteCodes.linkIn(link))
        assertEquals(link, WebsiteCodes.linkIn("\n $link \nShared from a scanner"))
        assertEquals(link, WebsiteCodes.linkIn("QR code: $link from a scanner"))
        assertEquals("OTPAUTH://totp/My shop?secret=$key", WebsiteCodes.linkIn("OTPAUTH://totp/My shop?secret=$key"))
        assertEquals("otpauth-migration://offline?data=AA", WebsiteCodes.linkIn("See otpauth-migration://offline?data=AA"))
        for (text in listOf("", "hello", key, "https://example.com/?otpauth=1", link + "A".repeat(8000))) {
            assertEquals(null, WebsiteCodes.linkIn(text), text.take(40))
        }
    }

    @Test
    fun readingCodes() {
        val rows = vectors.getJSONArray("read").objects()
        assertTrue(rows.size >= 30)
        for (case in rows) {
            val why = case.getString("why")
            val expect = case.getJSONObject("expect")
            if (expect.has("error")) {
                val error = assertThrows<VaultException>(why) { WebsiteCodes.read(case.getString("text")) }
                assertEquals(expect.getString("error"), error.message, why)
                continue
            }
            val found = WebsiteCodes.read(case.getString("text"))
            if (expect.has("setup")) {
                assertEquals(setup(expect.getJSONObject("setup")), found, why)
            } else {
                val row = expect.getJSONObject("export")
                val wanted = CodeExport(
                    row.getJSONArray("setups").objects().map(::setup),
                    row.getInt("skipped"),
                    row.getLong("batch_id"),
                    row.getInt("index"),
                    row.getInt("size")
                )
                assertEquals(wanted, found, why)
            }
        }
    }

    @Test
    fun choosingALogin() {
        for (case in vectors.getJSONArray("match").objects()) {
            val why = case.getString("why")
            val items = items(case.getJSONArray("items"))
            val setup = CodeSetup(key, case.getString("issuer"), case.getString("account"))
            val best = if (case.isNull("suggested")) null else case.getString("suggested")
            assertEquals(best, WebsiteCodes.suggested(items, setup)?.name, why)
            val order = case.getJSONArray("order").let { names -> List(names.length()) { names.getString(it) } }
            assertEquals(order, WebsiteCodes.loginsFor(items, setup).map { it.name }, why)
            assertEquals(case.getString("new_name"), WebsiteCodes.newLoginName(items, setup), why)
        }
    }

    @Test
    fun placingMany() {
        for (case in vectors.getJSONArray("place").objects()) {
            val items = items(case.getJSONArray("items"))
            val placed = WebsiteCodes.placeAll(items, case.getJSONArray("setups").objects().map(::setup))
            val wanted = case.getJSONArray("expect").objects().map {
                listOf(it.getString("stored"), it.getString("name"), it.getBoolean("is_new"), it.getBoolean("already"))
            }
            assertEquals(wanted, placed.map { listOf(it.setup.stored, it.name, it.isNew, it.already) })
            val saved = WebsiteCodes.withPlaced(items, placed, now).associateBy { it.name }
            for (place in placed) assertEquals(place.setup.stored, Totp.text(saved.getValue(place.name)))
            assertEquals(items.size + placed.count { it.isNew }, saved.size)
        }
    }

    @Test
    fun fileLevels() {
        for (case in vectors.getJSONArray("level").objects()) {
            assertEquals(case.getInt("level"), SignIn.fileLevel(case.getJSONArray("entries").objects()), case.getString("why"))
        }
    }

    @Test
    fun splitExportsArePutTogetherInOrder() {
        val parts = (0..2).map { CodeExport(listOf(CodeSetup(key, "$it")), 0, 5, it, 3) }
        val two = ExportProgress().plus(parts[2]).plus(parts[0]).plus(parts[0])
        assertFalse(two.complete)
        assertEquals(1, two.missing)
        val all = two.plus(parts[1])
        assertTrue(all.complete)
        assertEquals(listOf("0", "1", "2"), all.setups.map { it.issuer })
        val fresh = all.plus(CodeExport(listOf(CodeSetup(key, "new")), 1, 6, 0, 1))
        assertEquals(listOf("new"), fresh.setups.map { it.issuer })
        assertEquals(1, fresh.skipped)
        assertTrue(fresh.complete)
    }

    @Test
    fun aCodeIsSavedInTheChosenOrANewLogin() {
        val items = listOf(SavedPassword("Bank", "a"), SavedPassword("GitHub", "b", notes = "n"))
        val (changed, name) = WebsiteCodes.withCode(items, CodeSetup(key, "GitHub", "alex"), "GitHub", now)
        assertEquals("GitHub", name)
        assertEquals(listOf("GitHub", "Bank"), changed.map { it.name })
        assertEquals(listOf("b", "n", now, key), listOf(changed[0].password, changed[0].notes, changed[0].modified, Totp.text(changed[0])))
        val (added, fresh) = WebsiteCodes.withCode(items, CodeSetup(key, "GitHub", "alex"), null, now)
        assertEquals("GitHub (2)", fresh)
        assertTrue(SignIn.isCodeOnly(added[0]))
        assertEquals("alex", added[0].username)
        assertThrows<VaultException> { WebsiteCodes.withCode(items, CodeSetup(key), "Gone", now) }
    }

    @Test
    fun aLinkWithVeryLongNamesStillFits() {
        val link = WebsiteCodes.makeLink("0123456789".repeat(6).toByteArray(), "é".repeat(80), "é".repeat(200))
        assertTrue(link.length <= Totp.MAX_LENGTH)
        Totp.parse(link)
    }

    @Test
    fun theCodesList() {
        val code = mapOf("totp" to key)
        val items = listOf(
            codeOnly("b"),
            SavedPassword("a", "x", extras = code),
            SavedPassword("c", "x"),
            SavedPassword("d", "x", archived = true, extras = code),
            SavedPassword("e", "x", extras = mapOf("totp" to "bad"))
        )
        assertEquals(listOf("a", "b"), WebsiteCodes.codeLogins(items).map { it.name })
    }

    @Test
    fun theVaultVersionRisesOnlyWhenNeeded() {
        val withPassword = SavedPassword("Mail", "secret", extras = mapOf("totp" to key))
        assertEquals(2, JSONObject(Vault.encodedForTest(listOf(withPassword))).getInt("version"))
        val text = Vault.encodedForTest(listOf(withPassword, codeOnly()))
        assertEquals(4, JSONObject(text).getInt("version"))
        assertEquals(listOf("secret", ""), Vault.parseSaved(text).map { it.password })
    }

    @Test
    fun anImportNeverLosesADifferentCode() {
        assertEquals(1, Vault.mergeWithReport(listOf(codeOnly()), listOf(codeOnly())).first.size)
        val both = Vault.mergeWithReport(listOf(codeOnly()), listOf(codeOnly(code = other))).first
        assertEquals(listOf("Forum" to key, "Forum (imported)" to other), both.map { it.name to Totp.text(it) })
    }

    @Test
    fun aPictureWithSeveralCodesGivesTheOneForSignIn() {
        val link = "otpauth://totp/Shop:sam?secret=$key&issuer=Shop"
        assertEquals("Shop", (WebsiteCodes.pick(listOf("WIFI:S:home;;", "https://example.com", link)) as CodeSetup).issuer)
        val counter = "otpauth://hotp/Shop?secret=$key&counter=1"
        assertTrue(assertThrows<VaultException> { WebsiteCodes.pick(listOf(counter, "https://example.com")) }.message!!.contains("counter"))
        assertTrue(assertThrows<VaultException> { WebsiteCodes.pick(listOf(key)) }.message!!.contains("not for two-factor"))
    }
}
