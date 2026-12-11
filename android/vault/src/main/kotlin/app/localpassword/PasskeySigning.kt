package app.localpassword

import java.io.ByteArrayOutputStream
import java.math.BigInteger
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.PublicKey
import java.security.SecureRandom
import java.security.Signature
import java.security.SignatureException
import java.security.interfaces.ECPrivateKey
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.ECPoint
import java.security.spec.ECPublicKeySpec
import java.security.spec.PKCS8EncodedKeySpec
import java.util.Base64
import org.bouncycastle.math.ec.custom.sec.SecP256R1Curve
import org.json.JSONArray
import org.json.JSONObject

/** The request or the stored passkey can't be used; nothing was signed. */
class PasskeyException(message: String, cause: Throwable? = null) : IllegalArgumentException(message, cause)

/**
 * Passkey signing: create a passkey and sign in with it, the WebAuthn way. These are the
 * same rules and bytes as passkey_signing.py on the computer, checked against the same
 * cases in passkey_signing_vectors.json (see docs/PASSKEYS.md).
 *
 * Everything happens on this device: the private key stays in the vault and nothing is
 * sent anywhere. The key is ES256 (P-256 with SHA-256); attestation is "none"; the
 * signature counter is always 0; user present is always set, user verified only when the
 * user unlocked for this request, and backup eligible and backed up are set because the
 * vault is copied between devices. Checking that a website may use a passkey's rp_id is
 * the caller's job and happens before anything here.
 */
object PasskeySigning {
    /** Local Password's AAGUID: one fixed random value on every device. It is not secret. */
    val AAGUID: ByteArray = hex("b2dda68e9b5147769a7431a91301b716")
    const val FLAG_USER_PRESENT = 0x01
    const val FLAG_USER_VERIFIED = 0x04
    const val FLAG_BACKUP_ELIGIBLE = 0x08
    const val FLAG_BACKED_UP = 0x10
    const val FLAG_ATTESTED = 0x40
    const val CREDENTIAL_ID_BYTES = 16
    const val MAX_USER_HANDLE_BYTES = 64
    const val CREATE = "webauthn.create"
    const val GET = "webauthn.get"
    private const val MAX_TEXT_LENGTH = 200
    private const val COORDINATE_BYTES = 32
    private const val SIGNATURE = "SHA256withECDSA"
    private val P256_ORDER = BigInteger("FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551", 16)
    private val BASE64URL = Regex("[A-Za-z0-9_-]*")
    private val random = SecureRandom()

    internal fun hex(text: String): ByteArray = ByteArray(text.length / 2) { text.substring(2 * it, 2 * it + 2).toInt(16).toByte() }

    fun b64url(data: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(data)

    /** Strict base64url without padding; anything else is a PasskeyException. */
    fun fromB64url(text: String): ByteArray {
        if (!BASE64URL.matches(text) || text.length % 4 == 1) throw PasskeyException("not base64url")
        val data = try {
            Base64.getUrlDecoder().decode(text)
        } catch (error: IllegalArgumentException) {
            throw PasskeyException("not base64url", error)
        }
        if (b64url(data) != text) throw PasskeyException("not base64url")
        return data
    }

    private fun head(major: Int, value: Long, out: ByteArrayOutputStream) {
        val type = major shl 5
        val size = when {
            value < 24 -> 0
            value < 0x100 -> 1
            value < 0x10000 -> 2
            value < 0x100000000L -> 4
            else -> 8
        }
        val extra = when (size) {
            0 -> value.toInt()
            1 -> 24
            2 -> 25
            4 -> 26
            else -> 27
        }
        out.write(type or extra)
        for (shift in (size - 1) downTo 0) out.write((value ushr (8 * shift)).toInt() and 0xff)
    }

    private fun compareEncoded(a: ByteArray, b: ByteArray): Int {
        if (a.size != b.size) return a.size.compareTo(b.size)
        for (index in a.indices) {
            val order = (a[index].toInt() and 0xff).compareTo(b[index].toInt() and 0xff)
            if (order != 0) return order
        }
        return 0
    }

    /**
     * CTAP2 canonical CBOR for the few types WebAuthn needs: integers, byte strings, text,
     * lists and maps. Map keys are ordered by their encoded bytes, shorter first.
     */
    fun cbor(value: Any?): ByteArray {
        val out = ByteArrayOutputStream()
        when (value) {
            is Int, is Long -> {
                val number = (value as Number).toLong()
                if (number >= 0) head(0, number, out) else head(1, -1 - number, out)
            }

            is ByteArray -> {
                head(2, value.size.toLong(), out)
                out.write(value)
            }

            is String -> {
                val bytes = value.toByteArray(Charsets.UTF_8)
                head(3, bytes.size.toLong(), out)
                out.write(bytes)
            }

            is List<*> -> {
                head(4, value.size.toLong(), out)
                for (item in value) out.write(cbor(item))
            }

            is Map<*, *> -> {
                val pairs = value.entries.map { cbor(it.key) to cbor(it.value) }.sortedWith { a, b -> compareEncoded(a.first, b.first) }
                if (pairs.map { b64url(it.first) }.toSet().size != pairs.size) throw PasskeyException("duplicate CBOR map key")
                head(5, pairs.size.toLong(), out)
                for ((key, item) in pairs) {
                    out.write(key)
                    out.write(item)
                }
            }

            else -> throw PasskeyException("unsupported CBOR value")
        }
        return out.toByteArray()
    }

    /** The passkey's P-256 key; a PasskeyException for any other kind of key. */
    fun privateKeyOf(passkey: JSONObject): ECPrivateKey {
        if (!Passkeys.isValid(passkey) || (passkey.get("algorithm") as Number).toLong() != Passkeys.ES256.toLong()) {
            throw PasskeyException("unsupported passkey")
        }
        val key = try {
            KeyFactory.getInstance("EC").generatePrivate(PKCS8EncodedKeySpec(fromB64url(passkey.getString("private_key"))))
        } catch (error: Exception) {
            throw PasskeyException("unreadable passkey key", error)
        }
        if (key !is ECPrivateKey || key.params.order != P256_ORDER) throw PasskeyException("unsupported passkey key")
        return key
    }

    /** The public half of a P-256 private key (BouncyCastle's P-256 curve, called directly). */
    fun publicKeyOf(privateKey: ECPrivateKey): ECPublicKey {
        if (privateKey.params.order != P256_ORDER) throw PasskeyException("unsupported passkey key")
        val generator = privateKey.params.generator
        val point = SecP256R1Curve().createPoint(generator.affineX, generator.affineY).multiply(privateKey.s).normalize()
        val w = ECPoint(point.affineXCoord.toBigInteger(), point.affineYCoord.toBigInteger())
        return KeyFactory.getInstance("EC").generatePublic(ECPublicKeySpec(w, privateKey.params)) as ECPublicKey
    }

    private fun coordinate(value: BigInteger): ByteArray {
        val raw = value.toByteArray().dropWhile { it == 0.toByte() }.toByteArray()
        return ByteArray(COORDINATE_BYTES - raw.size) + raw
    }

    /** The public key as a COSE EC2 key: kty 2, alg -7, crv 1 (P-256), x, y. */
    fun coseKey(publicKey: ECPublicKey): ByteArray = cbor(
        mapOf(1 to 2, 3 to Passkeys.ES256, -1 to 1, -2 to coordinate(publicKey.w.affineX), -3 to coordinate(publicKey.w.affineY))
    )

    /** The public key as DER SubjectPublicKeyInfo, which getPublicKey() returns. */
    fun spki(publicKey: PublicKey): ByteArray = publicKey.encoded

    private fun sha256(data: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(data)

    /** rpIdHash, flags, a zero counter and, when creating, the new credential. */
    fun authenticatorData(rpId: String, userVerified: Boolean, credentialId: ByteArray? = null, publicKey: ECPublicKey? = null): ByteArray {
        var flags = FLAG_USER_PRESENT or FLAG_BACKUP_ELIGIBLE or FLAG_BACKED_UP
        if (userVerified) flags = flags or FLAG_USER_VERIFIED
        val out = ByteArrayOutputStream()
        out.write(sha256(rpId.toByteArray(Charsets.UTF_8)))
        if (credentialId == null) {
            out.write(flags)
            out.write(ByteArray(4))
            return out.toByteArray()
        }
        if (publicKey == null) throw PasskeyException("a new credential needs its public key")
        out.write(flags or FLAG_ATTESTED)
        out.write(ByteArray(4))
        out.write(AAGUID)
        out.write(credentialId.size shr 8)
        out.write(credentialId.size and 0xff)
        out.write(credentialId)
        out.write(coseKey(publicKey))
        return out.toByteArray()
    }

    /** Attestation format "none": no statement, only the authenticator data. */
    fun attestationObject(authData: ByteArray): ByteArray =
        cbor(mapOf("fmt" to "none", "attStmt" to emptyMap<String, Any>(), "authData" to authData))

    /** A JSON string as WebAuthn's CCDToString writes it. */
    private fun jsonString(text: String): String {
        val out = StringBuilder("\"")
        var index = 0
        while (index < text.length) {
            val character = text[index]
            when {
                character == '"' || character == '\\' -> out.append('\\').append(character)

                character == '\b' -> out.append("\\b")

                character == '\u000C' -> out.append("\\f")

                character == '\n' -> out.append("\\n")

                character == '\r' -> out.append("\\r")

                character == '\t' -> out.append("\\t")

                character.isHighSurrogate() && index + 1 < text.length && text[index + 1].isLowSurrogate() -> {
                    out.append(character).append(text[index + 1])
                    index++
                }

                character.code < 0x20 || character.isSurrogate() -> out.append("\\u%04x".format(character.code))

                else -> out.append(character)
            }
            index++
        }
        return out.append('"').toString()
    }

    /** The client data a browser would make, in WebAuthn's fixed field order. */
    fun clientDataJson(kind: String, challenge: ByteArray, origin: String): ByteArray {
        if (kind != CREATE && kind != GET) throw PasskeyException("unknown request type")
        if (challenge.isEmpty()) throw PasskeyException("empty challenge")
        val text = "{\"type\":" + jsonString(kind) + ",\"challenge\":" + jsonString(b64url(challenge)) +
            ",\"origin\":" + jsonString(origin) + ",\"crossOrigin\":false}"
        return text.toByteArray(Charsets.UTF_8)
    }

    /** ECDSA P-256 SHA-256 over authenticator data and the client data hash, DER encoded. */
    fun sign(privateKey: PrivateKey, authData: ByteArray, clientDataHash: ByteArray): ByteArray = Signature.getInstance(SIGNATURE).run {
        initSign(privateKey, random)
        update(authData)
        update(clientDataHash)
        sign()
    }

    fun verify(publicKey: PublicKey, authData: ByteArray, clientDataHash: ByteArray, signature: ByteArray): Boolean = try {
        Signature.getInstance(SIGNATURE).run {
            initVerify(publicKey)
            update(authData)
            update(clientDataHash)
            verify(signature)
        }
    } catch (_: SignatureException) {
        false
    }

    private fun oneLine(text: String): String {
        val line = text.replace('\r', ' ').replace('\n', ' ').trim(' ')
        if (line.codePointCount(0, line.length) <= MAX_TEXT_LENGTH) return line
        return line.substring(0, line.offsetByCodePoints(0, MAX_TEXT_LENGTH))
    }

    /** A new passkey to save with a login: a fresh P-256 key and credential ID. */
    fun newPasskey(
        rpId: String,
        rpName: String,
        userHandle: ByteArray,
        userName: String,
        userDisplayName: String,
        now: String
    ): JSONObject {
        if (userHandle.isEmpty() || userHandle.size > MAX_USER_HANDLE_BYTES) throw PasskeyException("the user handle must be 1 to 64 bytes")
        val keys = KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1"), random) }.generateKeyPair()
        val credential = ByteArray(CREDENTIAL_ID_BYTES).also { random.nextBytes(it) }
        val passkey = JSONObject()
            .put("credential_id", b64url(credential))
            .put("rp_id", rpId)
            .put("rp_name", oneLine(rpName))
            .put("user_handle", b64url(userHandle))
            .put("user_name", oneLine(userName))
            .put("user_display_name", oneLine(userDisplayName))
            .put("algorithm", Passkeys.ES256)
            .put("private_key", b64url(keys.private.encoded))
            .put("created", now)
            .put("last_used", "")
        if (!Passkeys.isValid(passkey)) throw PasskeyException("this website's passkey details can't be saved")
        return passkey
    }

    /** The PublicKeyCredential (as JSON) that answers a create request. */
    fun registrationResponse(passkey: JSONObject, clientData: ByteArray, userVerified: Boolean): JSONObject {
        val key = privateKeyOf(passkey)
        val publicKey = publicKeyOf(key)
        val credential = passkey.getString("credential_id")
        val authData = authenticatorData(passkey.getString("rp_id"), userVerified, fromB64url(credential), publicKey)
        val response = JSONObject()
            .put("clientDataJSON", b64url(clientData))
            .put("attestationObject", b64url(attestationObject(authData)))
            .put("authenticatorData", b64url(authData))
            .put("publicKey", b64url(spki(publicKey)))
            .put("publicKeyAlgorithm", Passkeys.ES256)
            .put("transports", JSONArray().put("internal"))
        return JSONObject()
            .put("id", credential)
            .put("rawId", credential)
            .put("type", "public-key")
            .put("authenticatorAttachment", "platform")
            .put("response", response)
            .put("clientExtensionResults", JSONObject().put("credProps", JSONObject().put("rk", true)))
    }

    /** Authenticator data and signature for a sign-in, from the client data hash. */
    fun assertion(passkey: JSONObject, clientDataHash: ByteArray, userVerified: Boolean): Pair<ByteArray, ByteArray> {
        if (clientDataHash.size != 32) throw PasskeyException("the client data hash must be 32 bytes")
        val key = privateKeyOf(passkey)
        val authData = authenticatorData(passkey.getString("rp_id"), userVerified)
        return authData to sign(key, authData, clientDataHash)
    }

    /** The PublicKeyCredential (as JSON) that answers a sign-in request. */
    fun authenticationResponse(passkey: JSONObject, clientData: ByteArray, userVerified: Boolean): JSONObject {
        val (authData, signature) = assertion(passkey, sha256(clientData), userVerified)
        val response = JSONObject()
            .put("clientDataJSON", b64url(clientData))
            .put("authenticatorData", b64url(authData))
            .put("signature", b64url(signature))
        val handle = passkey.optString("user_handle", "")
        if (handle.isNotEmpty()) response.put("userHandle", handle)
        val credential = passkey.getString("credential_id")
        return JSONObject()
            .put("id", credential)
            .put("rawId", credential)
            .put("type", "public-key")
            .put("authenticatorAttachment", "platform")
            .put("response", response)
            .put("clientExtensionResults", JSONObject())
    }
}
