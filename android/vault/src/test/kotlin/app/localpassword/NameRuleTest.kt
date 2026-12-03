package app.localpassword

import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotEquals
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

/** One entry-name rule on Android and desktop: letter case does not make a new name. */
class NameRuleTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/name_vectors.json")!!.reader().readText())

    private fun pairs(key: String): List<Pair<String, String>> = pairs(vectors.getJSONArray(key))

    private fun strings(list: JSONArray): List<String> = (0 until list.length()).map { list.getString(it) }

    private fun entries(list: JSONArray): List<SavedPassword> = pairs(list).map { (name, password) -> SavedPassword(name, password) }

    private fun pairs(list: JSONArray): List<Pair<String, String>> =
        (0 until list.length()).map { list.getJSONArray(it).getString(0) to list.getJSONArray(it).getString(1) }

    @Test
    fun sameAndDifferentNames() {
        for ((left, right) in pairs("same")) assertEquals(Vault.nameKey(left), Vault.nameKey(right), "$left / $right")
        for ((left, right) in pairs("different")) assertNotEquals(Vault.nameKey(left), Vault.nameKey(right), "$left / $right")
    }

    @Test
    fun clashingNamesAreRenamedTheSameWay() {
        val case = vectors.getJSONObject("distinct")
        val names = strings(case.getJSONArray("names"))
        val expect = strings(case.getJSONArray("expect"))
        assertEquals(expect, Vault.distinctNames(names.map { SavedPassword(it, "p") }).map { it.name })
        assertEquals(expect.reversed(), Vault.distinctNames(names.reversed().map { SavedPassword(it, "p") }).map { it.name })
    }

    @Test
    fun mergeMatchesNamesIgnoringCase() {
        val case = vectors.getJSONObject("merge")
        val (merged, splits) = Vault.mergeEntries(entries(case.getJSONArray("local")), entries(case.getJSONArray("incoming")))
        assertEquals(pairs(case.getJSONArray("expect")), merged.map { it.name to it.password })
        assertEquals(case.getInt("splits"), splits)
    }

    @Test
    fun csvImportKeepsNamesApartIgnoringCase() {
        val case = vectors.getJSONObject("csv")
        assertEquals(strings(case.getJSONArray("expect")), Vault.parsePasswordCsv(case.getString("text")).map { it.name })
    }

    @Test
    fun readingAVaultRenamesCaseOnlyClashes() {
        val case = vectors.getJSONObject("decode")
        assertEquals(pairs(case.getJSONArray("expect")), Vault.parseSaved(case.getString("plaintext")).map { it.name to it.password })
    }

    @Test
    fun everyWayOfAddingRefusesOrRenamesACaseClash() {
        val existing = listOf(SavedPassword("Gmail", "a"), SavedPassword("Bank", "b"))
        assertThrows<VaultException> { Vault.addEntry(existing, SavedPassword("GMAIL", "new")) }
        assertThrows<VaultException> { Vault.renameEntry(existing, existing[1], "gmail") }
        val withCopy = listOf(SavedPassword("Gmail", "a"), SavedPassword("gmail (copy)", "x"))
        val copied = Vault.duplicateEntry(withCopy, withCopy[0])
        assertEquals("Gmail (copy 2)", copied.first().name)
        assertEquals("GMAIL (restored)", Vault.restoreRemovedEntry(existing, SavedPassword("GMAIL", "old")).first().name)
        assertEquals("gmail 2", AutofillTrust.freeName(existing, "gmail"))
    }

    @Test
    fun renamingOnlyTheCaseIsAllowed() {
        val existing = listOf(SavedPassword("gmail", "a"))
        assertEquals("Gmail", Vault.renameEntry(existing, existing[0], "Gmail").first().name)
    }

    @Test
    fun codePointOrderMatchesTheDesktop() {
        // U+1F600 is one code point above U+FF61, but its first UTF-16 unit (a surrogate) is below it.
        assertEquals(1, Vault.compareCodePoints("😀", "｡"))
        assertEquals(-1, Vault.compareCodePoints("GMAIL", "Gmail"))
    }
}
