package app.localpassword

import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

/** The spreadsheet-safe CSV rule, from the vectors the desktop tests also read. */
class CsvExportTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/csv_export_vectors.json")!!.reader().readText())

    @Test
    fun formulaCellsGetALeadingApostrophe() {
        val cells = vectors.getJSONArray("cells")
        for (index in 0 until cells.length()) {
            val case = cells.getJSONObject(index)
            assertEquals(case.getString("safe"), Vault.spreadsheetSafeCell(case.getString("value")), case.getString("value"))
        }
    }

    @Test
    fun exportsMatchTheDesktopWithTheOptionOffAndOn() {
        val entries = vectors.getJSONArray("entries")
        val items = (0 until entries.length()).map { index ->
            val entry = entries.getJSONObject(index)
            SavedPassword(
                name = entry.getString("name"),
                password = entry.getString("password"),
                username = entry.getString("username"),
                url = entry.getString("url"),
                notes = entry.getString("notes"),
                category = entry.getString("category")
            )
        }
        assertEquals(vectors.getString("export"), Vault.formatPasswordCsv(items))
        assertEquals(vectors.getString("safe_export"), Vault.formatPasswordCsv(items, spreadsheetSafe = true))
    }

    @Test
    fun aSafeExportStillReadsBackWithTheApostrophe() {
        val item = SavedPassword(name = "=Site", password = "-secret")
        val back = Vault.parsePasswordCsv(Vault.formatPasswordCsv(listOf(item), spreadsheetSafe = true)).single()
        assertEquals("'=Site", back.name)
        assertEquals("'-secret", back.password)
    }
}
