package app.localpassword

import java.io.ByteArrayInputStream
import java.io.EOFException
import java.security.MessageDigest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

/** Sync over Wi-Fi protocol, against the cases tests/test_wifi_sync_protocol.py also checks. */
class WifiSyncProtocolTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/wifi_sync_vectors.json")!!.reader().readText())
    private val p = WifiSyncProtocol

    private fun objects(list: JSONArray) = (0 until list.length()).map { list.getJSONObject(it) }

    private fun strings(list: JSONArray) = (0 until list.length()).map { list.getString(it) }

    private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

    private fun unhex(text: String) = ByteArray(text.length / 2) { text.substring(it * 2, it * 2 + 2).toInt(16).toByte() }

    private fun pattern(length: Int) = ByteArray(length) { (it % 251).toByte() }

    private fun reader(data: ByteArray): Pair<(Int) -> ByteArray, ByteArrayInputStream> {
        val input = ByteArrayInputStream(data)
        val read: (Int) -> ByteArray = { size ->
            val bytes = input.readNBytes(size)
            if (bytes.size != size) throw EOFException()
            bytes
        }
        return read to input
    }

    private fun held(row: JSONObject) = HeldCopy(row.getString("device"), row.getString("written"), row.getString("sha256"))

    private fun pair(psk: ByteArray, otherPsk: ByteArray = psk): Pair<WifiSyncProtocol.Transport, WifiSyncProtocol.Transport> {
        val initiator = WifiSyncProtocol.Handshake(true, psk)
        val responder = WifiSyncProtocol.Handshake(false, otherPsk)
        responder.readMessage(initiator.writeMessage())
        initiator.readMessage(responder.writeMessage())
        return initiator.transport() to responder.transport()
    }

    @Test
    fun constants() {
        assertEquals(vectors.getString("protocol_name"), String(p.PROTOCOL_NAME, Charsets.US_ASCII))
        assertEquals(vectors.getString("prologue"), hex(p.PROLOGUE))
        assertEquals(vectors.getString("sync_key_info"), hex(p.SYNC_KEY_INFO))
        assertEquals(vectors.getInt("max_chunk"), p.MAX_CHUNK)
    }

    @Test
    fun noiseReferenceVector() {
        val ref = vectors.getJSONObject("noise_reference")
        val prologue = unhex(ref.getString("prologue"))
        val psk = unhex(ref.getString("psk"))
        val initiator = WifiSyncProtocol.Handshake(true, psk, prologue, unhex(ref.getString("init_ephemeral")))
        val responder = WifiSyncProtocol.Handshake(false, psk, prologue, unhex(ref.getString("resp_ephemeral")))
        val messages = ref.getJSONArray("messages")
        val (p0, c0) = strings(messages.getJSONArray(0))
        val (p1, c1) = strings(messages.getJSONArray(1))
        assertEquals(c0, hex(initiator.writeMessage(unhex(p0))))
        assertEquals(p0, hex(responder.readMessage(unhex(c0))))
        assertEquals(c1, hex(responder.writeMessage(unhex(p1))))
        assertEquals(p1, hex(initiator.readMessage(unhex(c1))))
        assertEquals(ref.getString("handshake_hash"), hex(initiator.handshakeHash))
        assertEquals(ref.getString("handshake_hash"), hex(responder.handshakeHash))
        val sides = listOf(initiator.transport(), responder.transport())
        for (index in 2 until messages.length()) {
            val (payload, ciphertext) = strings(messages.getJSONArray(index))
            val turn = index % 2
            assertEquals(ciphertext, hex(sides[turn].sealMessage(unhex(payload))))
            assertEquals(payload, hex(sides[1 - turn].openMessage(unhex(ciphertext))))
        }
    }

    @Test
    fun syncKeysAndBeacons() {
        for (row in objects(vectors.getJSONArray("sync_keys"))) {
            assertEquals(
                row.getString("sync_key"),
                hex(p.syncKey(unhex(row.getString("vault_key")), unhex(row.getString("sealed_prefix"))))
            )
        }
        for (row in objects(vectors.getJSONArray("beacons"))) {
            val key = unhex(row.getString("sync_key"))
            val nonce = unhex(row.getString("nonce"))
            assertEquals(row.getString("tag"), hex(p.beaconTag(key, nonce)))
            assertTrue(p.beaconMatches(key, nonce, unhex(row.getString("tag"))))
            assertFalse(p.beaconMatches(ByteArray(32), nonce, unhex(row.getString("tag"))))
        }
    }

    @Test
    fun sessions() {
        for (case in objects(vectors.getJSONArray("sessions"))) {
            val psk = unhex(case.getString("psk"))
            val initiator = WifiSyncProtocol.Handshake(true, psk, ephemeral = unhex(case.getString("init_ephemeral")))
            val responder = WifiSyncProtocol.Handshake(false, psk, ephemeral = unhex(case.getString("resp_ephemeral")))
            val message1 = initiator.writeMessage()
            assertEquals(case.getString("message1"), hex(message1))
            assertEquals(0, responder.readMessage(message1).size)
            val message2 = responder.writeMessage()
            assertEquals(case.getString("message2"), hex(message2))
            assertEquals(0, initiator.readMessage(message2).size)
            assertEquals(case.getString("handshake_hash"), hex(initiator.handshakeHash))
            val sides = mapOf("initiator" to initiator.transport(), "responder" to responder.transport())
            for (row in objects(case.getJSONArray("records"))) {
                val from = row.getString("from")
                val sender = sides.getValue(from)
                val receiver = sides.getValue(if (from == "initiator") "responder" else "initiator")
                val kind = row.getInt("kind")
                val body = if (row.has("body")) unhex(row.getString("body")) else pattern(row.getInt("pattern_length"))
                val frames = sender.sealRecord(kind, body)
                if (row.has("frames")) {
                    assertEquals(row.getString("frames"), hex(frames))
                } else {
                    assertEquals(row.getInt("frames_length"), frames.size)
                    assertEquals(row.getString("frames_sha256"), hex(MessageDigest.getInstance("SHA-256").digest(frames)))
                }
                val (read, input) = reader(frames)
                val (gotKind, gotBody) = receiver.openRecord(read)
                assertEquals(kind, gotKind)
                assertArrayEquals(body, gotBody)
                assertEquals(0, input.available())
            }
        }
    }

    @Test
    fun wanted() {
        for (case in objects(vectors.getJSONArray("wanted"))) {
            val mine = objects(case.getJSONArray("mine")).map(::held)
            val theirs = objects(case.getJSONArray("theirs")).map(::held)
            assertEquals(strings(case.getJSONArray("want")), p.wanted(mine, theirs, case.getString("own")), case.getString("about"))
        }
    }

    @Test
    fun inventoriesAndWants() {
        val inventories = vectors.getJSONObject("inventories")
        for (case in objects(inventories.getJSONArray("valid"))) {
            val expected = objects(case.getJSONArray("copies")).map(::held)
            assertEquals(expected, p.decodeInventory(case.getString("body").toByteArray()))
            assertEquals(expected, p.decodeInventory(p.encodeInventory(expected)))
        }
        for (body in strings(inventories.getJSONArray("invalid"))) {
            assertThrows<WifiSyncProtocolException>(body) { p.decodeInventory(body.toByteArray()) }
        }
        val wants = vectors.getJSONObject("wants")
        val offered = objects(wants.getJSONArray("offered")).map(::held)
        for (case in objects(wants.getJSONArray("valid"))) {
            assertEquals(strings(case.getJSONArray("want")), p.decodeWant(case.getString("body").toByteArray(), offered))
        }
        for (body in strings(wants.getJSONArray("invalid"))) {
            assertThrows<WifiSyncProtocolException>(body) { p.decodeWant(body.toByteArray(), offered) }
        }
        assertEquals(listOf("b".repeat(16)), p.decodeWant(p.encodeWant(listOf("b".repeat(16))), offered))
    }

    @Test
    fun aDeviceWithoutTheVaultFailsTheFirstMessage() {
        val initiator = WifiSyncProtocol.Handshake(true, ByteArray(32) { 1 })
        val responder = WifiSyncProtocol.Handshake(false, ByteArray(32) { 2 })
        assertThrows<WifiSyncProtocolException> { responder.readMessage(initiator.writeMessage()) }
    }

    @Test
    fun tamperedCutAndReorderedRecordsAreRefused() {
        var (sender, receiver) = pair(ByteArray(32) { 7 })
        val frames = sender.sealRecord(p.RECORD_COPY, ByteArray(100000))
        frames[10] = (frames[10].toInt() xor 1).toByte()
        assertThrows<WifiSyncProtocolException> { receiver.openRecord(reader(frames).first) }
        pair(ByteArray(32) { 7 }).let { (s, r) ->
            sender = s
            receiver = r
        }
        val whole = sender.sealRecord(p.RECORD_COPY, ByteArray(100000))
        assertThrows<EOFException> { receiver.openRecord(reader(whole.copyOf(whole.size - 5)).first) }
        val (s2, r2) = pair(ByteArray(32) { 8 })
        val first = s2.sealRecord(p.RECORD_INVENTORY, "{}".toByteArray())
        val second = s2.sealRecord(p.RECORD_WANT, "{}".toByteArray())
        assertThrows<WifiSyncProtocolException> { r2.openRecord(reader(second + first).first) }
    }

    @Test
    fun oversizedRecords() {
        val (sender, receiver) = pair(ByteArray(32) { 9 })
        assertThrows<IllegalArgumentException> { sender.sealRecord(p.RECORD_INVENTORY, ByteArray(p.MAX_LIST_BYTES + 1)) }
        assertThrows<IllegalArgumentException> { sender.sealRecord(p.RECORD_DONE, byteArrayOf(1)) }
        val header = byteArrayOf(p.RECORD_COPY.toByte()) + java.nio.ByteBuffer.allocate(4).putInt(p.MAX_COPY_BYTES + 1).array()
        val forged = sender.sealMessage(header)
        val framed = byteArrayOf((forged.size ushr 8).toByte(), forged.size.toByte()) + forged
        assertThrows<WifiSyncProtocolException> { receiver.openRecord(reader(framed).first) }
    }

    @Test
    fun initiatorChoiceIsOneSided() {
        val a = byteArrayOf(0x7f) + ByteArray(15)
        val b = byteArrayOf(0x80.toByte()) + ByteArray(15)
        assertTrue(p.initiates(a, b))
        assertFalse(p.initiates(b, a))
    }

    @Test
    fun acceptCopyRules() {
        val opened = Vault.create("shared-passphrase", "one two three four five six seven eight", emptyList(), n = 1 shl 14).second
        val other = Vault.create("another-passphrase", "one two three four five six seven eight", emptyList(), n = 1 shl 14).second
        val device = "b".repeat(16)
        fun blob(written: String, key: OpenVault = opened) =
            Vault.sealBytes(key, FolderSync.encode(DeviceCopy(device, written, emptyMap(), emptyMap())))
        val first = blob("2026-12-01T10:00:00Z")
        assertEquals("2026-12-01T10:00:00Z", p.acceptCopy(first, opened, device, null)?.written)
        assertNull(p.acceptCopy(first, opened, "c".repeat(16), null))
        assertNull(p.acceptCopy(blob("2026-12-01T10:00:00Z", other), opened, device, null))
        val current = HeldCopy(device, "2026-12-01T10:00:00Z", p.sha256Hex(first))
        assertNull(p.acceptCopy(first, opened, device, current))
        assertNotNull(p.acceptCopy(blob("2026-12-01T10:00:01Z"), opened, device, current))
        val tampered = first.copyOf().also { it[it.size - 1] = (it[it.size - 1].toInt() xor 1).toByte() }
        assertNull(p.acceptCopy(tampered, opened, device, null))
        val key = p.syncKey(opened)
        assertArrayEquals(key, p.syncKey(opened))
        assertNotEquals(hex(key), hex(p.syncKey(other)))
    }
}
