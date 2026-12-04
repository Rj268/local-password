package app.localpassword

import java.io.ByteArrayOutputStream
import java.math.BigInteger
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.AEADBadTagException
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.bouncycastle.math.ec.rfc7748.X25519

/**
 * Wi-Fi transfer version 2: CPace on X25519 with SHA-512 (draft-irtf-cfrg-cpace,
 * the CPACE-X25519-SHA512 suite). Both devices turn the pairing code into a shared
 * key without sending it, and the vault travels encrypted with that key. Matches
 * vault_sync.py; transfer_vectors.json holds the shared test cases.
 */
object TransferPake {
    const val SID_BYTES = 16
    const val POINT_BYTES = 32
    const val TAG_BYTES = 32
    const val NONCE_BYTES = 12
    const val SEAL_OVERHEAD = NONCE_BYTES + 16
    val MAGIC_V2 = "LPS2".toByteArray(Charsets.US_ASCII)
    val TRANSFER_CI = "LocalPassword vault transfer".toByteArray(Charsets.US_ASCII)
    private val DSI = "CPace255".toByteArray(Charsets.US_ASCII)
    private val SENDER_CONFIRMS = "LPS2 sender confirms".toByteArray(Charsets.US_ASCII)
    private val RECEIVER_CONFIRMS = "LPS2 receiver confirms".toByteArray(Charsets.US_ASCII)
    private val VAULT_KEY = "LPS2 vault key".toByteArray(Charsets.US_ASCII)
    private val FIELD: BigInteger = BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(19))
    private val CURVE_A = BigInteger.valueOf(486662)
    private val random = SecureRandom()

    fun randomBytes(size: Int): ByteArray = ByteArray(size).also { random.nextBytes(it) }

    private fun leb128(value: Int): ByteArray {
        val out = ByteArrayOutputStream()
        var rest = value
        do {
            val byte = rest and 0x7f
            rest = rest ushr 7
            out.write(if (rest != 0) byte or 0x80 else byte)
        } while (rest != 0)
        return out.toByteArray()
    }

    private fun prependLen(data: ByteArray): ByteArray = leb128(data.size) + data

    private fun lvCat(vararg parts: ByteArray): ByteArray {
        val out = ByteArrayOutputStream()
        for (part in parts) out.write(prependLen(part))
        return out.toByteArray()
    }

    fun generatorString(prs: ByteArray, ci: ByteArray, sid: ByteArray, sInBytes: Int = 128): ByteArray {
        val padding = maxOf(0, sInBytes - 1 - prependLen(prs).size - prependLen(DSI).size)
        return lvCat(DSI, prs, ByteArray(padding), ci, sid)
    }

    private fun isSquare(value: BigInteger): Boolean {
        val legendre = value.modPow(FIELD.subtract(BigInteger.ONE).shiftRight(1), FIELD)
        return legendre.signum() == 0 || legendre == BigInteger.ONE
    }

    /** RFC 9380 map_to_curve_elligator2 for curve25519 (Z = 2), returning the u-coordinate. */
    fun elligator2(fieldElement: BigInteger): BigInteger {
        var tv1 = BigInteger.valueOf(2).multiply(fieldElement).multiply(fieldElement).mod(FIELD)
        if (tv1 == FIELD.subtract(BigInteger.ONE)) tv1 = BigInteger.ZERO
        val x1 = CURVE_A.negate().multiply(BigInteger.ONE.add(tv1).modInverse(FIELD)).mod(FIELD)
        val gx1 = x1.pow(3).add(CURVE_A.multiply(x1).multiply(x1)).add(x1).mod(FIELD)
        return if (isSquare(gx1)) x1 else x1.negate().subtract(CURVE_A).mod(FIELD)
    }

    fun littleEndian(value: BigInteger): ByteArray {
        val big = value.toByteArray().dropWhile { it == 0.toByte() }.toByteArray()
        val out = ByteArray(32)
        for (index in big.indices) out[big.size - 1 - index] = big[index]
        return out
    }

    fun fromLittleEndian(bytes: ByteArray): BigInteger = BigInteger(1, bytes.reversedArray())

    fun calculateGenerator(code: String, sid: ByteArray, ci: ByteArray = TRANSFER_CI): ByteArray {
        val digest = MessageDigest.getInstance("SHA-512")
            .digest(generatorString(code.toByteArray(Charsets.US_ASCII), ci, sid))
            .copyOf(32)
        digest[31] = (digest[31].toInt() and 0x7f).toByte()
        return littleEndian(elligator2(fromLittleEndian(digest).mod(FIELD)))
    }

    /** scalar_mult_vfy: the shared u-coordinate, or all zeros for a low-order point. */
    fun x25519(scalar: ByteArray, point: ByteArray): ByteArray {
        val masked = point.copyOf(POINT_BYTES)
        masked[31] = (masked[31].toInt() and 0x7f).toByte()
        val result = ByteArray(POINT_BYTES)
        return if (X25519.calculateAgreement(scalar, 0, masked, 0, result, 0)) result else ByteArray(POINT_BYTES)
    }

    /** CPace ISK, initiator-responder transcript; the receiver starts. The transfer sends no associated data. */
    fun sessionKey(
        sid: ByteArray,
        shared: ByteArray,
        receiverPoint: ByteArray,
        senderPoint: ByteArray,
        receiverData: ByteArray = ByteArray(0),
        senderData: ByteArray = ByteArray(0)
    ): ByteArray {
        val transcript = lvCat(receiverPoint, receiverData) + lvCat(senderPoint, senderData)
        return MessageDigest.getInstance("SHA-512").digest(lvCat(DSI + "_ISK".toByteArray(Charsets.US_ASCII), sid, shared) + transcript)
    }

    private fun tag(key: ByteArray, label: ByteArray): ByteArray = Mac.getInstance("HmacSHA256").run {
        init(SecretKeySpec(key, "HmacSHA256"))
        doFinal(label)
    }

    fun senderTag(key: ByteArray): ByteArray = tag(key, SENDER_CONFIRMS)

    fun receiverTag(key: ByteArray): ByteArray = tag(key, RECEIVER_CONFIRMS)

    fun seal(key: ByteArray, sid: ByteArray, payload: ByteArray, nonce: ByteArray = randomBytes(NONCE_BYTES)): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(tag(key, VAULT_KEY), "AES"), GCMParameterSpec(128, nonce))
        cipher.updateAAD(MAGIC_V2 + sid)
        return nonce + cipher.doFinal(payload)
    }

    fun unseal(key: ByteArray, sid: ByteArray, sealed: ByteArray): ByteArray {
        if (sealed.size < SEAL_OVERHEAD) throw VaultException(VaultText.text("The vault file is damaged."))
        return try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(
                Cipher.DECRYPT_MODE,
                SecretKeySpec(tag(key, VAULT_KEY), "AES"),
                GCMParameterSpec(128, sealed, 0, NONCE_BYTES)
            )
            cipher.updateAAD(MAGIC_V2 + sid)
            cipher.doFinal(sealed, NONCE_BYTES, sealed.size - NONCE_BYTES)
        } catch (_: AEADBadTagException) {
            throw VaultException(VaultText.text("The vault file is damaged."))
        }
    }
}
