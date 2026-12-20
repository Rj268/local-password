// Header rows are copied verbatim from each password manager's export.
@file:Suppress("ktlint:standard:max-line-length")

package app.localpassword

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CsvExportStepsTest {
    // Header rows as each manager writes them; the data rows are synthetic.
    private val exports = mapOf(
        "Chrome" to "name,url,username,password,note\n" +
            "Example,https://example.com/login,ada@example.com,Fixture-Pass-1,Work account\n",
        "Microsoft Edge" to "name,url,username,password,note\n" +
            "Example,https://example.com/login,ada@example.com,Fixture-Pass-1,Work account\n",
        "Firefox" to
            "\"url\",\"username\",\"password\",\"httpRealm\",\"formActionOrigin\",\"guid\",\"timeCreated\",\"timeLastUsed\",\"timePasswordChanged\"\n" +
            "\"https://example.com\",\"ada@example.com\",\"Fixture-Pass-1\",,\"https://example.com\",\"{0}\",\"1\",\"1\",\"1\"\n",
        "Bitwarden" to "folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp\n" +
            "Work,1,login,Example,Work account,,0,https://example.com/login,ada@example.com,Fixture-Pass-1,\n",
        "1Password" to "Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes\n" +
            "Example,https://example.com/login,ada@example.com,Fixture-Pass-1,,false,false,,Work account\n",
        "LastPass" to "url,username,password,totp,extra,name,grouping,fav\n" +
            "https://example.com/login,ada@example.com,Fixture-Pass-1,,Work account,Example,Work,0\n",
        "KeePassXC" to "\"Group\",\"Title\",\"Username\",\"Password\",\"URL\",\"Notes\",\"TOTP\",\"Icon\",\"Last Modified\",\"Created\"\n" +
            "\"Work\",\"Example\",\"ada@example.com\",\"Fixture-Pass-1\",\"https://example.com/login\",\"Work account\",\"\",\"0\",\"2026-01-01T00:00:00Z\",\"2026-01-01T00:00:00Z\"\n"
    )

    @Test
    fun everyListedManagerHasAFixture() {
        assertEquals(exports.keys, CSV_EXPORT_STEPS.map { it.manager }.toSet())
    }

    @Test
    fun everyManagerLinksToItsOwnHelpOverHttps() {
        CSV_EXPORT_STEPS.forEach { step -> assertTrue(step.help.startsWith("https://"), step.manager) }
    }

    @Test
    fun eachManagerExportImportsItsFields() {
        exports.forEach { (manager, text) ->
            val items = Vault.parsePasswordCsv(text)
            assertEquals(1, items.size, manager)
            val item = items.single()
            assertEquals("Fixture-Pass-1", item.password, manager)
            assertEquals("ada@example.com", item.username, manager)
            assertTrue(item.url.startsWith("https://example.com"), manager)
            if (manager == "Firefox") {
                assertEquals("https://example.com", item.name, manager)
            } else {
                assertEquals("Example", item.name, manager)
                assertEquals("Work account", item.notes, manager)
            }
            if (manager in setOf("Bitwarden", "LastPass", "KeePassXC")) assertEquals("Work", item.category, manager)
        }
    }
}
