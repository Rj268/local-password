package app.localpassword

import java.io.File
import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** Reading websites' passkey requests and saving new passkeys (the Android provider's logic). */
class PasskeyRequestsTest {
    // Gradle runs these tests from android/vault; the list is at the repository root.
    private val rules = PasskeySites.parseRules(File("../../public_suffixes.txt").readText())
    private val origin = "https://accounts.example.com"
    private val now = "2026-12-11T20:00:00Z"

    private fun createJson(
        rpId: String? = "example.com",
        algorithms: List<Int> = listOf(-8, -7),
        exclude: List<String> = emptyList()
    ): String {
        val rp = JSONObject().put("name", "Example\nInc")
        if (rpId != null) rp.put("id", rpId)
        return JSONObject()
            .put("rp", rp)
            .put("user", JSONObject().put("id", "dXNlci0x").put("name", "ana@example.com").put("displayName", "Ana"))
            .put("challenge", "Y2hhbGxlbmdlLTEyMzQ=")
            .put("pubKeyCredParams", JSONArray(algorithms.map { JSONObject().put("type", "public-key").put("alg", it) }))
            .put("excludeCredentials", JSONArray(exclude.map { JSONObject().put("type", "public-key").put("id", it) }))
            .toString()
    }

    private fun passkey(rpId: String = "example.com", user: String = "ana@example.com"): JSONObject =
        PasskeySigning.newPasskey(rpId, "Example", "user-1".toByteArray(), user, "Ana", now)

    private fun login(name: String, url: String, user: String, extras: Map<String, Any?> = emptyMap()) =
        SavedPassword(name = name, password = "secret-$name", username = user, url = url, extras = extras)

    @Test
    fun readsACreateRequest() {
        val request = PasskeyRequests.parseCreate(createJson(), origin, rules)
        assertEquals("example.com", request.rpId)
        assertEquals("Example\nInc", request.rpName)
        assertArrayEquals("user-1".toByteArray(), request.userHandle)
        assertEquals("ana@example.com", request.userName)
        assertEquals("Ana", request.userDisplayName)
        // Padded base64 from a website is accepted.
        assertArrayEquals("challenge-1234".toByteArray(), request.challenge)
        assertTrue(request.excluded.isEmpty())
    }

    @Test
    fun aMissingRpIdIsTheOriginsHost() {
        assertEquals("accounts.example.com", PasskeyRequests.parseCreate(createJson(rpId = null), origin, rules).rpId)
    }

    @Test
    fun refusesSitesThatMayNotUseTheRpId() {
        for ((rpId, from) in listOf(
            "example.com" to "https://example.org",
            "com" to "https://example.com",
            "co.uk" to "https://shop.co.uk",
            "example.com" to "http://example.com"
        )) {
            assertThrows(PasskeyException::class.java, { PasskeyRequests.parseCreate(createJson(rpId = rpId), from, rules) }, "$rpId $from")
        }
    }

    @Test
    fun refusesAlgorithmsItCannotMake() {
        assertThrows(PasskeyException::class.java) { PasskeyRequests.parseCreate(createJson(algorithms = listOf(-8, -257)), origin, rules) }
    }

    @Test
    fun readsASignInRequest() {
        val json = JSONObject()
            .put("rpId", "example.com")
            .put("challenge", "AAEC")
            .put("allowCredentials", JSONArray().put(JSONObject().put("type", "public-key").put("id", "AQID")))
            .toString()
        val request = PasskeyRequests.parseGet(json, origin, rules)
        assertEquals("example.com", request.rpId)
        assertArrayEquals(byteArrayOf(0, 1, 2), request.challenge)
        assertEquals(setOf("AQID"), request.allowed)
        assertThrows(PasskeyException::class.java) { PasskeyRequests.parseGet(json, "https://example.net", rules) }
        assertThrows(PasskeyException::class.java) { PasskeyRequests.parseGet("not json", origin, rules) }
    }

    @Test
    fun decodesWhatWebsitesSend() {
        assertArrayEquals(byteArrayOf(-5, -1), PasskeyRequests.decode("+/8="))
        assertArrayEquals(byteArrayOf(-5, -1), PasskeyRequests.decode("-_8"))
        assertThrows(PasskeyException::class.java) { PasskeyRequests.decode("") }
        assertThrows(PasskeyException::class.java) { PasskeyRequests.decode("a b") }
        assertEquals("https://example.com", PasskeyRequests.cleanOrigin("https://example.com/"))
    }

    @Test
    fun aNewPasskeyGoesIntoTheMatchingLogin() {
        val items =
            listOf(login("Example", "https://www.example.com/login", "Ana@Example.com"), login("Other", "https://example.org", "ana"))
        val (saved, name) = PasskeyRequests.withPasskey(items, passkey(), now)
        assertEquals("Example", name)
        assertEquals(2, saved.size)
        val updated = saved.first { it.name == "Example" }
        assertEquals("secret-Example", updated.password)
        assertEquals(1, Passkeys.passkeysOf(updated.extras).size)
        assertEquals(now, updated.modified)
        assertEquals(items[1], saved[1])
    }

    @Test
    fun withoutALoginItMakesAPasskeyOnlyOne() {
        val items = listOf(login("example.com", "https://example.com", "someone-else"))
        val (saved, name) = PasskeyRequests.withPasskey(items, passkey(), now)
        assertEquals("example.com 2", name)
        val entry = saved.first { it.name == name }
        assertTrue(Passkeys.isPasskeyOnly(entry))
        assertEquals("https://example.com", entry.url)
        assertEquals("ana@example.com", entry.username)
    }

    @Test
    fun aSignInMarksOnlyThatPasskeyAsUsed() {
        val used = passkey()
        val other = passkey(rpId = "example.org")
        val id = used.getString("credential_id")
        val items = listOf(
            login("Example", "https://example.com", "ana@example.com", mapOf(Passkeys.PASSKEYS_KEY to JSONArray().put(used))),
            login("Other", "https://example.org", "ana@example.com", mapOf(Passkeys.PASSKEYS_KEY to JSONArray().put(other)))
        )
        val stamped = PasskeyRequests.withLastUsed(items, mapOf(id to "2026-12-21T10:00:00Z"))
        val entry = stamped.first { it.name == "Example" }
        assertEquals("2026-12-21T10:00:00Z", Passkeys.passkeysOf(entry.extras).single().getString("last_used"))
        assertEquals("2026-12-21T10:00:00Z", entry.lastUsed)
        assertEquals(items[0].modified, entry.modified)
        assertEquals(items[1], stamped[1])
        // An older time never replaces a newer one.
        val again = PasskeyRequests.withLastUsed(stamped, mapOf(id to "2026-12-01T10:00:00Z"))
        assertEquals(stamped, again)
    }

    @Test
    fun findsPasskeysForASignIn() {
        val first = passkey()
        val other = passkey(rpId = "example.org")
        val items = listOf(
            login("Example", "https://example.com", "ana", mapOf(Passkeys.PASSKEYS_KEY to JSONArray().put(first))),
            login("Org", "https://example.org", "ana", mapOf(Passkeys.PASSKEYS_KEY to JSONArray().put(other))),
            login("Old", "https://example.com", "old", mapOf(Passkeys.PASSKEYS_KEY to JSONArray().put(passkey()))).copy(archived = true)
        )
        val any = PasskeyRequests.matches(items, PasskeyRequests.Get("example.com", ByteArray(0), emptySet()))
        assertEquals(listOf("Example"), any.map { it.itemName })
        val id = first.getString("credential_id")
        assertEquals(id, PasskeyRequests.find(items, "example.com", id)?.passkey?.getString("credential_id"))
        assertEquals(null, PasskeyRequests.find(items, "example.org", id))
        assertTrue(PasskeyRequests.matches(items, PasskeyRequests.Get("example.com", ByteArray(0), setOf("AAAA"))).isEmpty())

        val request = PasskeyRequests.parseCreate(createJson(exclude = listOf(id)), origin, rules)
        assertTrue(PasskeyRequests.alreadySaved(items, request))
        assertFalse(PasskeyRequests.alreadySaved(items, PasskeyRequests.parseCreate(createJson(), origin, rules)))
        // Another website that lists the same passkey learns nothing.
        val elsewhere = createJson("example.org", exclude = listOf(id))
        assertFalse(PasskeyRequests.alreadySaved(items, PasskeyRequests.parseCreate(elsewhere, "https://example.org", rules)))
    }

    @Test
    fun answersVerifyWithThePublicKey() {
        val key = passkey()
        val publicKey = PasskeySigning.publicKeyOf(PasskeySigning.privateKeyOf(key))
        val create = PasskeyRequests.parseCreate(createJson(), origin, rules)
        val registration = PasskeyRequests.registration(key, create, origin)
        val clientData = PasskeySigning.fromB64url(registration.getJSONObject("response").getString("clientDataJSON"))
        assertEquals("webauthn.create", JSONObject(String(clientData)).getString("type"))
        assertEquals(origin, JSONObject(String(clientData)).getString("origin"))

        val get = PasskeyRequests.Get("example.com", "challenge".toByteArray(), emptySet())
        val sha = java.security.MessageDigest.getInstance("SHA-256")
        for (hash in listOf<ByteArray?>(null, sha.digest("browser client data".toByteArray()))) {
            val answer = PasskeyRequests.signIn(key, get, origin, hash).getJSONObject("response")
            val authData = PasskeySigning.fromB64url(answer.getString("authenticatorData"))
            val signed = hash ?: sha.digest(PasskeySigning.fromB64url(answer.getString("clientDataJSON")))
            assertTrue(PasskeySigning.verify(publicKey, authData, signed, PasskeySigning.fromB64url(answer.getString("signature"))))
            assertEquals(0x1d, authData[32].toInt() and 0xff)
            assertEquals(PasskeySigning.b64url("user-1".toByteArray()), answer.getString("userHandle"))
        }
    }

    @Test
    fun theAllowlistIsInCredentialManagersFormat() {
        val browsers = AutofillTrust.parseBrowsers(File("../app/src/main/assets/trusted_browsers.json").readText())
        val list = JSONObject(PasskeyRequests.privilegedAllowlist(browsers)).getJSONArray("apps")
        assertEquals(browsers.size, list.length())
        val chrome = (0 until list.length()).map { list.getJSONObject(it) }
            .first { it.getJSONObject("info").getString("package_name") == "com.android.chrome" }
        assertEquals("android", chrome.getString("type"))
        val print = chrome.getJSONObject("info").getJSONArray("signatures").getJSONObject(0)
        assertEquals("release", print.getString("build"))
        assertTrue(print.getString("cert_fingerprint_sha256") in browsers.getValue("com.android.chrome"))
    }
}
