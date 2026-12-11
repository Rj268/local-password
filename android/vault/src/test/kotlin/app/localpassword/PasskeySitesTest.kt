package app.localpassword

import java.io.File
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** The same cases tests/test_passkey_sites.py checks on the computer, with the real list. */
class PasskeySitesTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/passkey_site_vectors.json")!!.reader().readText())

    // Gradle runs these tests from android/vault; the list is at the repository root.
    private val rules = PasskeySites.parseRules(File("../../public_suffixes.txt").readText())

    private fun cases(section: String): List<JSONObject> =
        vectors.getJSONArray(section).let { array -> (0 until array.length()).map { array.getJSONObject(it) } }

    @Test
    fun theListIsLoaded() {
        assertTrue(rules.plain.size > 5000)
        assertTrue("co.uk" in rules.plain && "ck" in rules.wildcard && "www.ck" in rules.exception)
    }

    @Test
    fun theAndroidCopyIsTheSameList() {
        assertEquals(File("../../public_suffixes.txt").readText(), File("../app/src/main/assets/public_suffixes.txt").readText())
    }

    @Test
    fun publicSuffixes() {
        for (case in cases("public_suffix")) {
            assertEquals(case.getString("suffix"), PasskeySites.publicSuffix(case.getString("host"), rules), case.getString("note"))
        }
    }

    @Test
    fun whichSiteMayUseWhichPasskey() {
        val rows = cases("allowed")
        assertTrue(rows.size >= 30)
        for (case in rows) {
            val allowed = PasskeySites.rpIdAllowed(case.getString("rp_id"), case.getString("origin"), rules)
            assertEquals(case.getBoolean("allowed"), allowed, case.getString("origin") + " " + case.getString("note"))
        }
    }

    @Test
    fun defaultRpIds() {
        for (case in cases("default_rp_id")) {
            val expected = if (case.isNull("rp_id")) null else case.getString("rp_id")
            assertEquals(expected, PasskeySites.defaultRpId(case.getString("origin")), case.getString("origin"))
        }
    }
}
