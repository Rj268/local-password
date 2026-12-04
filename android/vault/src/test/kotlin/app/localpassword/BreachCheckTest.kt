package app.localpassword

import java.io.IOException
import java.util.Collections
import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** The breach-check cases tests/test_breach_vectors.py also checks on the desktop. */
class BreachCheckTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/breach_vectors.json")!!.reader().readText())

    private fun rows(list: JSONArray) = (0 until list.length()).map { list.getJSONArray(it) }

    private fun strings(list: JSONArray) = (0 until list.length()).map { list.getString(it) }

    @Test
    fun sha1MatchesTheDesktop() {
        for (row in rows(vectors.getJSONArray("sha1"))) assertEquals(row.getString(1), BreachCheck.sha1Hex(row.getString(0)))
    }

    @Test
    fun rangeMatchesTheDesktop() {
        val range = vectors.getJSONObject("range")
        for (row in rows(range.getJSONArray("matches"))) {
            assertEquals(row.getInt(1), BreachCheck.matchRange(range.getString("body"), row.getString(0)), row.getString(0))
        }
        val bad = vectors.getJSONObject("bad_count")
        assertEquals(bad.getInt("count"), BreachCheck.matchRange(bad.getString("body"), bad.getString("suffix")))
    }

    @Test
    fun prefixesMatchTheDesktop() {
        val prefixes = vectors.getJSONObject("prefixes")
        strings(prefixes.getJSONArray("valid")).forEach { assertTrue(BreachCheck.validPrefix(it), it) }
        strings(prefixes.getJSONArray("invalid")).forEach { assertFalse(BreachCheck.validPrefix(it), it) }
    }

    @Test
    fun onlyFivePrefixCharactersAreFetchedOncePerRange() {
        val asked = Collections.synchronizedList(mutableListOf<String>())
        val digest = BreachCheck.sha1Hex("password")
        val results = BreachCheck.check(listOf("password", "password", "other"), fetch = { prefix ->
            asked += prefix
            if (prefix == digest.substring(0, 5)) "${digest.substring(5)}:42" else ""
        })
        assertEquals(asked.size, asked.toSet().size)
        assertTrue(asked.all { it.length == 5 })
        assertEquals(42, results.counts[digest])
        assertEquals(0, results.counts[BreachCheck.sha1Hex("other")])
        assertEquals(0, results.failed)
    }

    @Test
    fun aFailedRangeKeepsTheOthers() {
        val bad = BreachCheck.sha1Hex("bad").substring(0, 5)
        val results = BreachCheck.check(listOf("good", "bad"), fetch = { prefix ->
            if (prefix == bad) throw IOException("offline") else ""
        })
        assertEquals(1, results.failed)
        assertEquals(listOf(BreachCheck.sha1Hex("good")), results.counts.keys.toList())
        assertTrue(results.problem is IOException)
    }

    @Test
    fun nothingToCheckAsksNothing() {
        assertEquals(BreachResults(), BreachCheck.check(emptyList(), { error("not called") }))
    }
}
