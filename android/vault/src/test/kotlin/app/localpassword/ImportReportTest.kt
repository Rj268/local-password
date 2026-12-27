package app.localpassword

import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

/** Imports say what was added, matched, renamed and skipped, the same way on Android and desktop. */
class ImportReportTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/import_vectors.json")!!.reader().readText())

    private fun strings(list: JSONArray): List<String> = (0 until list.length()).map { list.getString(it) }

    private fun pairs(list: JSONArray): List<Pair<String, String>> =
        (0 until list.length()).map { list.getJSONArray(it).getString(0) to list.getJSONArray(it).getString(1) }

    private fun rows(list: JSONArray): List<Pair<Int, String>> =
        (0 until list.length()).map { list.getJSONArray(it).getInt(0) to list.getJSONArray(it).getString(1) }

    @Test
    fun csvRowsSkippedAndRenamed() {
        for (key in listOf("csv", "csv_blank_rows")) {
            val case = vectors.getJSONObject(key)
            val text = case.getString("text")
            val parsed = Vault.readPasswordCsv(text)
            assertEquals(strings(case.getJSONArray("names")), parsed.items.map { it.name }, key)
            assertEquals(rows(case.getJSONArray("skipped")), parsed.skipped.map { it.row to it.reason }, key)
            assertEquals(pairs(case.getJSONArray("renamed")), parsed.renamed, key)
            assertEquals(parsed.items.map { it.name to it.password }, Vault.parsePasswordCsv(text).map { it.name to it.password }, key)
        }
    }

    @Test
    fun passwordsAreKeptExactlyAsTheFileHasThem() {
        val case = vectors.getJSONObject("csv_exact_passwords")
        val parsed = Vault.readPasswordCsv(case.getString("text"))
        assertEquals(pairs(case.getJSONArray("passwords")), parsed.items.map { it.name to it.password })
        assertEquals(rows(case.getJSONArray("skipped")), parsed.skipped.map { it.row to it.reason })
        val padded = Vault.parsePasswordCsv(case.getString("padded_text"))
        assertEquals(pairs(case.getJSONArray("padded_passwords")), padded.map { it.name to it.password })
    }

    @Test
    fun aFileInAnotherEncodingIsNotGuessedAt() {
        val text = "\uFEFFname,password\nTienda,contraseña€\n"
        assertEquals(text, Vault.csvText(text.toByteArray()))
        assertThrows<VaultException> { Vault.csvText("contraseña".toByteArray(Charsets.ISO_8859_1)) }
    }

    @Test
    fun invalidFieldsSayWhatWasWrong() {
        val parsed = Vault.readPasswordCsv(vectors.getJSONObject("csv").getString("text"))
        val invalid = parsed.skipped.single { it.reason == SKIP_INVALID_FIELD }
        assertEquals(true, invalid.detail.isNotBlank())
    }

    @Test
    fun mergeReport() {
        val case = vectors.getJSONObject("merge")
        val incoming = Vault.readPasswordCsv(vectors.getJSONObject("csv").getString("text")).items
        val local = pairs(case.getJSONArray("local")).map { (name, password) -> SavedPassword(name, password) }
        val (merged, report) = Vault.mergeWithReport(local, incoming)
        assertEquals(pairs(case.getJSONArray("expect")), merged.map { it.name to it.password })
        assertEquals(case.getInt("added") to case.getInt("matched"), report.added to report.matched)
        assertEquals(pairs(case.getJSONArray("renamed")), report.renamed)
    }

    @Test
    fun twoAccountsUnderOneNameAreBothKept() {
        val case = vectors.getJSONObject("merge_accounts")

        fun logins(key: String): List<SavedPassword> = case.getJSONArray(key).let { list ->
            (0 until list.length()).map { list.getJSONArray(it) }.map { row ->
                SavedPassword(row.getString(0), row.getString(1), username = row.getString(2))
            }
        }
        val (merged, report) = Vault.mergeWithReport(logins("local"), logins("incoming"))
        assertEquals(logins("expect"), merged)
        assertEquals(case.getInt("added") to case.getInt("matched"), report.added to report.matched)
        assertEquals(pairs(case.getJSONArray("renamed")), report.renamed)
        val (again, second) = Vault.mergeWithReport(merged, logins("incoming"))
        assertEquals(merged, again)
        assertEquals(Triple(0, logins("incoming").size, 0), Triple(second.added, second.matched, second.renamed.size))
    }

    @Test
    fun mergeEntriesStillCountsRenames() {
        val (merged, splits) = Vault.mergeEntries(listOf(SavedPassword("A", "1")), listOf(SavedPassword("a", "2"), SavedPassword("A", "1")))
        assertEquals(listOf("A", "a (imported)") to 1, merged.map { it.name } to splits)
    }
}
