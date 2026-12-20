package app.localpassword

import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.AEADBadTagException
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.bouncycastle.math.ec.rfc7748.X25519
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** The other device broke the protocol, or does not hold this vault. */
class WifiSyncProtocolException(message: String) : Exception(message)

/** A device copy this device holds: when it was written and its SHA-256. */
data class HeldCopy(val device: String, val written: String, val sha256: String)

/**
 * Sync over Wi-Fi, protocol only: keys, handshake, records and the copy exchange
 * rules. No sockets. Matches wifi_sync_protocol.py; wifi_sync_vectors.json holds
 * the shared test cases. See docs/WIFI_SYNC.md.
 *
 * Handshake: Noise NNpsk0 with X25519, AES-GCM and SHA-256, the sync key as the
 * pre-shared key. Records: one type byte, a 4-byte big-endian body length and the
 * body, cut into Noise transport messages of at most 65535 bytes, each sent after
 * a 2-byte big-endian length.
 */
object WifiSyncProtocol {
    val PROTOCOL_NAME = "Noise_NNpsk0_25519_AESGCM_SHA256".toByteArray(Charsets.US_ASCII)
    val PROLOGUE = "LocalPassword Wi-Fi sync v1".toByteArray(Charsets.US_ASCII)
    val SYNC_KEY_INFO = "LocalPassword Wi-Fi sync v1".toByteArray(Charsets.US_ASCII)
    private val BEACON_LABEL = "beacon".toByteArray(Charsets.US_ASCII)
    const val SERVICE_TYPE = "_localpassword._tcp"

    // Join over Wi-Fi: a device waiting to add another one (Add a device) announces this type.
    const val JOIN_SERVICE_TYPE = "_lpjoin._tcp"
    const val BEACON_NONCE_BYTES = 16
    const val BEACON_TAG_BYTES = 16
    const val KEY_BYTES = 32
    const val TAG_OVERHEAD = 16
    const val MAX_MESSAGE = 65535
    const val MAX_CHUNK = MAX_MESSAGE - TAG_OVERHEAD
    const val HEADER_BYTES = 5

    const val RECORD_INVENTORY = 1
    const val RECORD_WANT = 2
    const val RECORD_COPY = 3
    const val RECORD_DONE = 4

    const val MAX_COPY_BYTES = 16 * 1024 * 1024
    const val MAX_LIST_BYTES = 256 * 1024
    const val MAX_DEVICES = 256
    private val LIMITS = mapOf(
        RECORD_INVENTORY to MAX_LIST_BYTES,
        RECORD_WANT to MAX_LIST_BYTES,
        RECORD_COPY to MAX_COPY_BYTES,
        RECORD_DONE to 0
    )
    private val DEVICE = Regex("[0-9a-f]{16}")
    private val SHA256 = Regex("[0-9a-f]{64}")
    private val STAMP = Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]{1,6})?Z")
    private const val DAMAGED = "A list from the other device is damaged."
    private val random = SecureRandom()

    fun randomBytes(size: Int): ByteArray = ByteArray(size).also { random.nextBytes(it) }

    internal fun hmac(key: ByteArray, data: ByteArray): ByteArray = Mac.getInstance("HmacSHA256").run {
        init(SecretKeySpec(key, "HmacSHA256"))
        doFinal(data)
    }

    private fun sha256(data: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(data)

    fun sha256Hex(blob: ByteArray): String = sha256(blob).joinToString("") { "%02x".format(it) }

    /** HKDF-SHA256 (RFC 5869) of the vault key, salted with the vault's envelope prefix. */
    fun syncKey(vaultKey: ByteArray, sealedPrefix: ByteArray): ByteArray {
        require(vaultKey.size == KEY_BYTES) { "The vault key must be 32 bytes." }
        val prk = hmac(sha256(sealedPrefix), vaultKey)
        return hmac(prk, SYNC_KEY_INFO + byteArrayOf(1))
    }

    /** The sync key of an unlocked vault. */
    fun syncKey(opened: OpenVault): ByteArray {
        if (opened.recoveryWrap.isEmpty()) {
            throw VaultException(
                VaultText.text("Unlock the vault and add a recovery key before syncing it.")
            )
        }
        return syncKey(opened.dek, Vault.sealedPrefix(opened))
    }

    fun beaconTag(key: ByteArray, nonce: ByteArray): ByteArray {
        require(nonce.size == BEACON_NONCE_BYTES) { "A beacon nonce is 16 bytes." }
        return hmac(key, BEACON_LABEL + nonce).copyOf(BEACON_TAG_BYTES)
    }

    fun beaconMatches(key: ByteArray, nonce: ByteArray, tag: ByteArray): Boolean =
        nonce.size == BEACON_NONCE_BYTES && MessageDigest.isEqual(beaconTag(key, nonce), tag)

    fun newBeaconNonce(): ByteArray = randomBytes(BEACON_NONCE_BYTES)

    /** The device whose beacon nonce sorts first (as unsigned bytes) connects; the other listens. */
    fun initiates(own: ByteArray, peer: ByteArray): Boolean {
        for (index in 0 until minOf(own.size, peer.size)) {
            val a = own[index].toInt() and 0xff
            val b = peer[index].toInt() and 0xff
            if (a != b) return a < b
        }
        return own.size < peer.size
    }

    internal fun hkdf(chainingKey: ByteArray, ikm: ByteArray, outputs: Int): List<ByteArray> {
        val temp = hmac(chainingKey, ikm)
        val out = mutableListOf(hmac(temp, byteArrayOf(1)))
        for (index in 2..outputs) out += hmac(temp, out.last() + byteArrayOf(index.toByte()))
        return out
    }

    class CipherState(private val key: ByteArray? = null) {
        private var counter = 0L

        private fun nonce(): ByteArray = ByteBuffer.allocate(12).putInt(0).putLong(counter).array()

        private fun cipher(mode: Int, ad: ByteArray): Cipher {
            if (counter == -1L) throw WifiSyncProtocolException("Too many messages.")
            return Cipher.getInstance("AES/GCM/NoPadding").apply {
                init(mode, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce()))
                updateAAD(ad)
            }
        }

        fun encrypt(ad: ByteArray, plaintext: ByteArray): ByteArray {
            if (key == null) return plaintext
            val sealed = cipher(Cipher.ENCRYPT_MODE, ad).doFinal(plaintext)
            counter += 1
            return sealed
        }

        fun decrypt(ad: ByteArray, ciphertext: ByteArray): ByteArray {
            if (key == null) return ciphertext
            val plain = try {
                cipher(Cipher.DECRYPT_MODE, ad).doFinal(ciphertext)
            } catch (_: AEADBadTagException) {
                throw WifiSyncProtocolException("The other device does not hold this vault.")
            }
            counter += 1
            return plain
        }
    }

    private class SymmetricState {
        var h: ByteArray = if (PROTOCOL_NAME.size ==
            32
        ) {
            PROTOCOL_NAME.copyOf()
        } else {
            MessageDigest.getInstance("SHA-256").digest(PROTOCOL_NAME)
        }
        var ck: ByteArray = h.copyOf()
        var cipher = CipherState()

        fun mixHash(data: ByteArray) {
            h = MessageDigest.getInstance("SHA-256").digest(h + data)
        }

        fun mixKey(ikm: ByteArray) {
            val (next, key) = hkdf(ck, ikm, 2)
            ck = next
            cipher = CipherState(key)
        }

        fun mixKeyAndHash(ikm: ByteArray) {
            val (next, tempH, key) = hkdf(ck, ikm, 3)
            ck = next
            mixHash(tempH)
            cipher = CipherState(key)
        }

        fun encryptAndHash(plaintext: ByteArray): ByteArray = cipher.encrypt(h, plaintext).also { mixHash(it) }

        fun decryptAndHash(ciphertext: ByteArray): ByteArray = cipher.decrypt(h, ciphertext).also { mixHash(ciphertext) }

        fun split(): Pair<CipherState, CipherState> {
            val (first, second) = hkdf(ck, ByteArray(0), 2)
            return CipherState(first) to CipherState(second)
        }
    }

    private fun publicKey(private: ByteArray): ByteArray = ByteArray(32).also { X25519.scalarMultBase(private, 0, it, 0) }

    private fun dh(private: ByteArray, public: ByteArray): ByteArray {
        val masked = public.copyOf(32)
        masked[31] = (masked[31].toInt() and 0x7f).toByte()
        val out = ByteArray(32)
        if (!X25519.calculateAgreement(private, 0, masked, 0, out, 0)) {
            throw WifiSyncProtocolException("The other device sent a bad key.")
        }
        return out
    }

    /** One side of NNpsk0: the initiator writes message 1, the responder message 2. */
    class Handshake(
        private val initiator: Boolean,
        private val psk: ByteArray,
        prologue: ByteArray = PROLOGUE,
        ephemeral: ByteArray? = null
    ) {
        private val state = SymmetricState()
        private val ephemeralKey = ephemeral?.copyOf() ?: randomBytes(32)
        private var remote: ByteArray? = null
        private var step = 0

        init {
            require(psk.size == KEY_BYTES) { "The pre-shared key must be 32 bytes." }
            state.mixHash(prologue)
        }

        val finished: Boolean get() = step == 2
        val handshakeHash: ByteArray get() = state.h.copyOf()

        private fun writeE(): ByteArray = publicKey(ephemeralKey).also {
            state.mixHash(it)
            state.mixKey(it)
        }

        private fun readE(message: ByteArray): ByteArray {
            if (message.size < 32) throw WifiSyncProtocolException("The handshake was cut short.")
            val e = message.copyOf(32)
            remote = e
            state.mixHash(e)
            state.mixKey(e)
            return message.copyOfRange(32, message.size)
        }

        fun writeMessage(payload: ByteArray = ByteArray(0)): ByteArray {
            val out = when {
                initiator && step == 0 -> {
                    state.mixKeyAndHash(psk)
                    writeE()
                }

                !initiator && step == 1 -> writeE().also { state.mixKey(dh(ephemeralKey, remote!!)) }

                else -> throw WifiSyncProtocolException("Out of turn.")
            }
            step += 1
            return out + state.encryptAndHash(payload)
        }

        fun readMessage(message: ByteArray): ByteArray {
            if (message.size > MAX_MESSAGE) throw WifiSyncProtocolException("The handshake is too long.")
            val rest = when {
                !initiator && step == 0 -> {
                    state.mixKeyAndHash(psk)
                    readE(message)
                }

                initiator && step == 1 -> readE(message).also { state.mixKey(dh(ephemeralKey, remote!!)) }

                else -> throw WifiSyncProtocolException("Out of turn.")
            }
            step += 1
            return state.decryptAndHash(rest)
        }

        fun transport(): Transport {
            if (!finished) throw WifiSyncProtocolException("The handshake is not finished.")
            val (first, second) = state.split()
            return if (initiator) Transport(first, second) else Transport(second, first)
        }
    }

    class Transport(private val send: CipherState, private val receive: CipherState) {
        fun sealMessage(plaintext: ByteArray): ByteArray = send.encrypt(ByteArray(0), plaintext)

        fun openMessage(ciphertext: ByteArray): ByteArray = receive.decrypt(ByteArray(0), ciphertext)

        /** The frames for one record: each a 2-byte length and a Noise transport message. */
        fun sealRecord(kind: Int, body: ByteArray): ByteArray {
            val limit = LIMITS[kind]
            require(limit != null && body.size <= limit) { "Record too large." }
            val plain = byteArrayOf(kind.toByte()) + ByteBuffer.allocate(4).putInt(body.size).array() + body
            val frames = ByteArrayOutputStream()
            var start = 0
            while (start < plain.size) {
                val sealed = sealMessage(plain.copyOfRange(start, minOf(plain.size, start + MAX_CHUNK)))
                frames.write(sealed.size ushr 8)
                frames.write(sealed.size and 0xff)
                frames.write(sealed)
                start += MAX_CHUNK
            }
            return frames.toByteArray()
        }

        private fun readFrame(readExact: (Int) -> ByteArray): ByteArray {
            val head = readExact(2)
            val size = ((head[0].toInt() and 0xff) shl 8) or (head[1].toInt() and 0xff)
            if (size < TAG_OVERHEAD) throw WifiSyncProtocolException("A message is too short.")
            return openMessage(readExact(size))
        }

        /** Read one record. readExact(n) returns exactly n bytes or throws. */
        fun openRecord(readExact: (Int) -> ByteArray): Pair<Int, ByteArray> {
            val first = readFrame(readExact)
            if (first.size < HEADER_BYTES) throw WifiSyncProtocolException("A record is too short.")
            val kind = first[0].toInt() and 0xff
            val length = ByteBuffer.wrap(first, 1, 4).int.toLong() and 0xffffffffL
            val limit = LIMITS[kind]
            if (limit == null || length > limit) throw WifiSyncProtocolException("A record is too large or of an unknown kind.")
            val total = HEADER_BYTES + length.toInt()
            val plain = ByteArrayOutputStream(total)
            plain.write(first)
            while (plain.size() < total) {
                if (plain.size() % MAX_CHUNK != 0) throw WifiSyncProtocolException("A record was cut short.")
                plain.write(readFrame(readExact))
            }
            if (plain.size() != total) throw WifiSyncProtocolException("A record has extra bytes.")
            val bytes = plain.toByteArray()
            return kind to bytes.copyOfRange(HEADER_BYTES, bytes.size)
        }
    }

    fun encodeInventory(copies: List<HeldCopy>): ByteArray {
        val rows = JSONArray()
        for (copy in copies.sortedBy { it.device }) {
            rows.put(JSONObject().put("device", copy.device).put("written", copy.written).put("sha256", copy.sha256))
        }
        return JSONObject().put("v", 1).put("copies", rows).toString().toByteArray(Charsets.UTF_8)
    }

    private fun json(body: ByteArray): JSONObject {
        val data = try {
            val text = Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(body)).toString()
            JSONObject(text)
        } catch (_: JSONException) {
            throw WifiSyncProtocolException(DAMAGED)
        } catch (_: java.nio.charset.CharacterCodingException) {
            throw WifiSyncProtocolException(DAMAGED)
        }
        val version = data.opt("v")
        if (version !is Int || version != 1) throw WifiSyncProtocolException("The other device runs a different version of Wi-Fi sync.")
        return data
    }

    fun decodeInventory(body: ByteArray): List<HeldCopy> {
        val rows = json(body).opt("copies") as? JSONArray ?: throw WifiSyncProtocolException(DAMAGED)
        if (rows.length() > MAX_DEVICES) throw WifiSyncProtocolException(DAMAGED)
        val held = LinkedHashMap<String, HeldCopy>()
        for (index in 0 until rows.length()) {
            val row = rows.opt(index) as? JSONObject ?: throw WifiSyncProtocolException(DAMAGED)
            val device = row.opt("device") as? String
            val written = row.opt("written") as? String
            val digest = row.opt("sha256") as? String
            if (device == null || !DEVICE.matches(device) || written == null || !STAMP.matches(written) ||
                digest == null || !SHA256.matches(digest) || device in held
            ) {
                throw WifiSyncProtocolException(DAMAGED)
            }
            held[device] = HeldCopy(device, written, digest)
        }
        return held.values.toList()
    }

    fun encodeWant(devices: List<String>): ByteArray {
        val rows = JSONArray()
        for (device in devices.sorted()) rows.put(device)
        return JSONObject().put("v", 1).put("want", rows).toString().toByteArray(Charsets.UTF_8)
    }

    /** The devices the other side asked for; each must be one this side offered. */
    fun decodeWant(body: ByteArray, offered: List<HeldCopy>): List<String> {
        val rows = json(body).opt("want") as? JSONArray ?: throw WifiSyncProtocolException(DAMAGED)
        if (rows.length() > MAX_DEVICES) throw WifiSyncProtocolException(DAMAGED)
        val names = offered.map { it.device }.toSet()
        val out = mutableListOf<String>()
        for (index in 0 until rows.length()) {
            val device = rows.opt(index) as? String ?: throw WifiSyncProtocolException(DAMAGED)
            if (device in out) throw WifiSyncProtocolException(DAMAGED)
            if (device !in names) throw WifiSyncProtocolException("The other device asked for a copy that was not offered.")
            out += device
        }
        return out
    }

    /**
     * Copies to ask for: devices this side lacks, or holds an older copy of. This
     * device's own copy is never taken from another; it is the only writer of it.
     */
    fun wanted(mine: List<HeldCopy>, theirs: List<HeldCopy>, ownDevice: String): List<String> {
        val have = mine.associateBy { it.device }
        return theirs.filter { copy ->
            if (copy.device == ownDevice) return@filter false
            val current = have[copy.device]
            current == null || (copy.written > current.written && copy.sha256 != current.sha256)
        }.map { it.device }.sorted()
    }

    /** The DeviceCopy in a received blob, or null when it must be dropped. */
    fun acceptCopy(blob: ByteArray, opened: OpenVault, device: String, current: HeldCopy?): DeviceCopy? {
        if (blob.size > MAX_COPY_BYTES) return null
        val copy = try {
            Vault.sameKeyBytes(blob, opened)?.let { FolderSync.decode(it) }
        } catch (_: VaultException) {
            null
        } ?: return null
        if (copy.device != device || !STAMP.matches(copy.written)) return null
        if (current != null && copy.written <= current.written) return null
        return copy
    }
}
