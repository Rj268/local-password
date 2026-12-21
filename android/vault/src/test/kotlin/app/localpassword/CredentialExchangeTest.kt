package app.localpassword

import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Test

/** CredentialExchange against credential_exchange_vectors.json (the computer and iPhone run them too). */
class CredentialExchangeTest {
    private val vectors =
        JSONObject(javaClass.getResourceAsStream("/credential_exchange_vectors.json")!!.readBytes().toString(Charsets.UTF_8))
    private val now = vectors.getString("now")

    private fun plain(value: Any?): Any? = when (value) {
        is JSONObject -> value.keys().asSequence().associateWith { plain(value.get(it)) }
        is JSONArray -> (0 until value.length()).map { plain(value.get(it)) }
        is Map<*, *> -> value.entries.associate { it.key.toString() to plain(it.value) }
        is List<*> -> value.map { plain(it) }
        is Long -> if (value in Int.MIN_VALUE..Int.MAX_VALUE) value.toInt() else value
        JSONObject.NULL -> null
        else -> value
    }

    private fun entryJson(item: SavedPassword): Any? = plain(
        mapOf(
            "name" to item.name,
            "password" to item.password,
            "username" to item.username,
            "url" to item.url,
            "notes" to item.notes,
            "category" to item.category,
            "favorite" to item.favorite,
            "created" to item.created,
            "modified" to item.modified,
            "extras" to item.extras
        )
    )

    private fun entryOf(obj: JSONObject) = SavedPassword(
        name = obj.getString("name"),
        password = obj.getString("password"),
        username = obj.getString("username"),
        url = obj.getString("url"),
        notes = obj.getString("notes"),
        category = obj.getString("category"),
        favorite = obj.getBoolean("favorite"),
        archived = obj.optBoolean("archived"),
        created = obj.getString("created"),
        modified = obj.getString("modified"),
        extras = obj.getJSONObject("extras").let { extras -> extras.keys().asSequence().associateWith { extras.get(it) } }
    )

    @Test
    fun imports() {
        val cases = vectors.getJSONArray("imports")
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            val name = case.getString("name")
            if (case.has("error")) {
                val exc =
                    assertThrows(CredentialExchange.ExchangeException::class.java, {
                        CredentialExchange.read(case.getString("input"), now)
                    }, name)
                assertEquals(case.getString("error"), exc.kind, name)
                continue
            }
            val result = CredentialExchange.read(case.getString("input"), now)
            assertEquals(plain(case.getJSONArray("items")), result.items.map { entryJson(it) }, name)
            assertEquals(plain(case.getJSONArray("skipped")), result.skipped.map { listOf(it.title, it.reason) }, name)
            assertEquals(plain(case.getJSONArray("renamed")), result.renamed.map { listOf(it.first, it.second) }, name)
            assertEquals(plain(case.getJSONObject("not_kept")), plain(result.notKept), name)
        }
    }

    @Test
    fun exports() {
        val cases = vectors.getJSONArray("exports")
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            val name = case.getString("name")
            val entries = case.getJSONArray("entries").let { array -> (0 until array.length()).map { entryOf(array.getJSONObject(it)) } }
            val account = java.util.Base64.getUrlDecoder().decode(case.getString("account_id"))
            val header = CredentialExchange.exportHeader(entries, account, now)
            assertEquals(plain(case.getJSONObject("header")), plain(header), name)
            val back = CredentialExchange.read(header.toString(), now)
            assertEquals(plain(case.getJSONArray("read_back")), back.items.map { entryJson(it) }, name)
        }
    }

    @Test
    fun tooManyItemsIsRefused() {
        val items = JSONArray()
        repeat(CredentialExchange.MAX_ITEMS + 1) {
            items.put(JSONObject().put("id", "aQ").put("title", "x").put("credentials", JSONArray()))
        }
        val header = JSONObject().put("version", JSONObject().put("major", 1).put("minor", 0))
            .put("accounts", JSONArray().put(JSONObject().put("items", items)))
        val exc = assertThrows(CredentialExchange.ExchangeException::class.java) { CredentialExchange.read(header.toString(), now) }
        assertEquals("too_many", exc.kind)
    }
}
