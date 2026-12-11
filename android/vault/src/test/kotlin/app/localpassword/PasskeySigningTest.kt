package app.localpassword

import java.security.MessageDigest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

/** The same cases tests/test_passkey_signing.py checks on the computer. */
class PasskeySigningTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/passkey_signing_vectors.json")!!.reader().readText())

    private fun cases(section: String): List<JSONObject> =
        vectors.getJSONArray(section).let { array -> (0 until array.length()).map { array.getJSONObject(it) } }

    private fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    private fun sha256(data: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(data)

    private fun key(name: String): JSONObject = cases("keys").first { it.getString("name") == name }

    private fun passkeyWith(privateKey: String): JSONObject =
        JSONObject(vectors.getJSONObject("passkey").toString()).put("private_key", privateKey)

    private fun publicKeyNamed(name: String) =
        PasskeySigning.publicKeyOf(PasskeySigning.privateKeyOf(passkeyWith(key(name).getString("private_key"))))

    /** A CBOR value written in the vectors with its type spelled out. */
    private fun value(typed: JSONObject): Any? = when {
        typed.has("int") -> typed.getLong("int")

        typed.has("bytes") -> PasskeySigning.hex(typed.getString("bytes"))

        typed.has("text") -> typed.getString("text")

        typed.has("list") -> typed.getJSONArray("list").let { list -> (0 until list.length()).map { value(list.getJSONObject(it)) } }

        else -> typed.getJSONArray("map").let { map ->
            (0 until map.length()).associate { index ->
                val pair = map.getJSONArray(index)
                value(pair.getJSONObject(0)) to value(pair.getJSONObject(1))
            }
        }
    }

    private fun canonical(value: Any?): String = when (value) {
        is JSONObject -> value.keys().asSequence().sorted().joinToString(",", "{", "}") {
            JSONObject.quote(it) + ":" + canonical(value.opt(it))
        }

        is JSONArray -> (0 until value.length()).joinToString(",", "[", "]") { canonical(value.opt(it)) }

        is String -> JSONObject.quote(value)

        else -> value.toString()
    }

    @Test
    fun cborMatchesTheComputer() {
        val rows = cases("cbor")
        assertTrue(rows.size >= 20)
        for (case in rows) {
            assertEquals(case.getString("hex"), hex(PasskeySigning.cbor(value(case.getJSONObject("value")))), case.getString("note"))
        }
        assertThrows<PasskeyException> { PasskeySigning.cbor(true) }
        assertThrows<PasskeyException> { PasskeySigning.cbor(null) }
    }

    @Test
    fun aaguidIsTheSharedOne() {
        assertEquals(vectors.getString("aaguid"), hex(PasskeySigning.AAGUID))
    }

    @Test
    fun publicKeysAndCoseKeys() {
        for (case in cases("keys")) {
            val private = PasskeySigning.privateKeyOf(passkeyWith(case.getString("private_key")))
            val public = PasskeySigning.publicKeyOf(private)
            assertEquals(case.getString("spki"), hex(PasskeySigning.spki(public)), case.getString("name"))
            assertEquals(case.getString("cose"), hex(PasskeySigning.coseKey(public)), case.getString("name"))
        }
    }

    @Test
    fun authenticatorData() {
        for (case in cases("authenticator_data")) {
            val credential = case.optString("credential_id").takeIf { !case.isNull("credential_id") }
            val public = if (case.isNull("key")) {
                null
            } else {
                publicKeyNamed(case.getString("key"))
            }
            val data = PasskeySigning.authenticatorData(
                case.getString("rp_id"),
                case.getBoolean("user_verified"),
                credential?.let { PasskeySigning.fromB64url(it) },
                public
            )
            assertEquals(case.getString("hex"), hex(data), case.getString("rp_id"))
        }
        val attestation = vectors.getJSONObject("attestation_object")
        val authData = PasskeySigning.hex(attestation.getString("auth_data"))
        assertEquals(attestation.getString("hex"), hex(PasskeySigning.attestationObject(authData)))
    }

    @Test
    fun clientData() {
        for (case in cases("client_data")) {
            val made = PasskeySigning.clientDataJson(
                case.getString("kind"),
                PasskeySigning.fromB64url(case.getString("challenge")),
                case.getString("origin")
            )
            assertEquals(case.getString("json"), made.toString(Charsets.UTF_8), case.getString("note"))
        }
        assertThrows<PasskeyException> { PasskeySigning.clientDataJson("payment.get", byteArrayOf(1), "https://a") }
        assertThrows<PasskeyException> { PasskeySigning.clientDataJson(PasskeySigning.GET, ByteArray(0), "https://a") }
    }

    @Test
    fun signaturesFromBothAppsVerify() {
        val signed = vectors.getJSONObject("signed")
        val public = publicKeyNamed(signed.getString("key"))
        val other = publicKeyNamed(signed.getString("wrong_key"))
        val authData = PasskeySigning.hex(signed.getString("auth_data"))
        val hash = PasskeySigning.hex(signed.getString("client_data_hash"))
        val signatures = signed.getJSONArray("signatures")
        val makers = (0 until signatures.length()).map { signatures.getJSONObject(it).getString("made_by") }
        assertEquals(setOf("python", "java"), makers.toSet())
        for (index in 0 until signatures.length()) {
            val signature = PasskeySigning.hex(signatures.getJSONObject(index).getString("hex"))
            assertTrue(PasskeySigning.verify(public, authData, hash, signature))
            assertFalse(PasskeySigning.verify(other, authData, hash, signature))
            assertFalse(PasskeySigning.verify(public, authData, hash.copyOf().also { it[0] = (it[0] + 1).toByte() }, signature))
        }
        val private = PasskeySigning.privateKeyOf(passkeyWith(key(signed.getString("key")).getString("private_key")))
        assertTrue(PasskeySigning.verify(public, authData, hash, PasskeySigning.sign(private, authData, hash)))
    }

    @Test
    fun registrationResponse() {
        val case = vectors.getJSONObject("registration")
        val made = PasskeySigning.registrationResponse(
            vectors.getJSONObject("passkey"),
            case.getString("client_data").toByteArray(Charsets.UTF_8),
            case.getBoolean("user_verified")
        )
        assertEquals(canonical(case.getJSONObject("response")), canonical(made))
    }

    @Test
    fun authenticationResponse() {
        val case = vectors.getJSONObject("authentication")
        val clientData = case.getString("client_data").toByteArray(Charsets.UTF_8)
        val passkey = vectors.getJSONObject("passkey")
        val made = PasskeySigning.authenticationResponse(passkey, clientData, case.getBoolean("user_verified"))
        val response = made.getJSONObject("response")
        val signature = PasskeySigning.fromB64url(response.remove("signature") as String)
        val expected = JSONObject(case.getJSONObject("response").toString())
        expected.getJSONObject("response").remove("signature")
        assertEquals(canonical(expected), canonical(made))
        val public = PasskeySigning.publicKeyOf(PasskeySigning.privateKeyOf(passkey))
        val authData = PasskeySigning.fromB64url(response.getString("authenticatorData"))
        assertTrue(PasskeySigning.verify(public, authData, sha256(clientData), signature))
    }

    @Test
    fun passkeysThatCannotSign() {
        val rows = cases("cannot_sign")
        assertTrue(rows.size >= 4)
        for (case in rows) {
            assertThrows<PasskeyException>(case.getString("note")) {
                PasskeySigning.assertion(case.getJSONObject("passkey"), ByteArray(32), userVerified = false)
            }
        }
        assertThrows<PasskeyException> { PasskeySigning.assertion(vectors.getJSONObject("passkey"), ByteArray(31), userVerified = false) }
    }

    @Test
    fun aNewPasskeySignsAndIsSaved() {
        val passkey = PasskeySigning.newPasskey(
            "forum.example",
            "Forum\nline two",
            "user-1".toByteArray(),
            "x".repeat(300),
            "Me",
            "2026-12-11T10:00:00Z"
        )
        assertTrue(Passkeys.isValid(passkey))
        assertEquals(16, PasskeySigning.fromB64url(passkey.getString("credential_id")).size)
        assertEquals("Forum line two", passkey.getString("rp_name"))
        assertEquals(200, passkey.getString("user_name").length)
        val hash = ByteArray(32) { it.toByte() }
        val (authData, signature) = PasskeySigning.assertion(passkey, hash, userVerified = true)
        assertEquals(0x1d, authData[32].toInt())
        val public = PasskeySigning.publicKeyOf(PasskeySigning.privateKeyOf(passkey))
        assertTrue(PasskeySigning.verify(public, authData, hash, signature))
        val another = PasskeySigning.newPasskey("forum.example", "Forum", byteArrayOf(1), "", "", "2026-12-11T10:00:00Z")
        assertFalse(passkey.getString("credential_id") == another.getString("credential_id"))
        assertThrows<PasskeyException> { PasskeySigning.newPasskey("forum.example", "", ByteArray(0), "", "", "") }
        assertThrows<PasskeyException> { PasskeySigning.newPasskey("forum.example", "", ByteArray(65), "", "", "") }
        assertThrows<PasskeyException> { PasskeySigning.newPasskey("Forum.Example", "", byteArrayOf(1), "", "", "") }
    }

    @Test
    fun strictBase64Url() {
        assertArrayEquals(byteArrayOf(-5, -1), PasskeySigning.fromB64url("-_8"))
        for (bad in listOf("a", "ab=", "a+b", "a/b", "ab c", "-_9")) {
            assertThrows<PasskeyException>(bad) { PasskeySigning.fromB64url(bad) }
        }
    }
}
