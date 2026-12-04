package app.localpassword

import java.io.InputStream
import java.math.BigInteger
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.Collections
import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

/** Wi-Fi transfer version 2, against the cases tests/test_vault_sync.py also checks on the desktop. */
class VaultSyncPakeTest {
    private val vectors = JSONObject(javaClass.getResourceAsStream("/transfer_vectors.json")!!.reader().readText())
    private val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60) { it.toByte() }

    private fun objects(list: JSONArray) = (0 until list.length()).map { list.getJSONObject(it) }

    private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

    private fun unhex(text: String) = ByteArray(text.length / 2) { text.substring(it * 2, it * 2 + 2).toInt(16).toByte() }

    private fun readExact(input: InputStream, size: Int): ByteArray {
        val bytes = input.readNBytes(size)
        assertEquals(size, bytes.size)
        return bytes
    }

    @Test
    fun exchangesMatchTheDesktop() {
        assertEquals(vectors.getString("ci"), String(TransferPake.TRANSFER_CI, Charsets.US_ASCII))
        for (case in objects(vectors.getJSONArray("exchanges"))) {
            val code = case.getString("code")
            val sid = unhex(case.getString("sid"))
            assertEquals(
                case.getString("generator_string"),
                hex(TransferPake.generatorString(code.toByteArray(Charsets.US_ASCII), TransferPake.TRANSFER_CI, sid))
            )
            val generator = TransferPake.calculateGenerator(code, sid)
            assertEquals(case.getString("generator"), hex(generator), code)
            val receiverScalar = unhex(case.getString("receiver_scalar"))
            val receiver = TransferPake.x25519(receiverScalar, generator)
            val sender = TransferPake.x25519(unhex(case.getString("sender_scalar")), generator)
            assertEquals(case.getString("receiver_point"), hex(receiver))
            assertEquals(case.getString("sender_point"), hex(sender))
            val shared = TransferPake.x25519(receiverScalar, sender)
            assertEquals(case.getString("shared"), hex(shared))
            val key = TransferPake.sessionKey(sid, shared, receiver, sender)
            assertEquals(case.getString("session_key"), hex(key))
            assertEquals(case.getString("sender_tag"), hex(TransferPake.senderTag(key)))
            assertEquals(case.getString("receiver_tag"), hex(TransferPake.receiverTag(key)))
            val sealed = TransferPake.seal(key, sid, unhex(case.getString("payload")), unhex(case.getString("nonce")))
            assertEquals(case.getString("sealed"), hex(sealed))
            assertEquals(case.getString("payload"), hex(TransferPake.unseal(key, sid, sealed)))
        }
    }

    @Test
    fun theDraftsOwnVectors() {
        val draft = vectors.getJSONObject("draft")
        val sid = unhex(draft.getString("sid"))
        val ci = unhex(draft.getString("ci"))
        val prs = draft.getString("prs")
        assertEquals(draft.getString("generator_string"), hex(TransferPake.generatorString(prs.toByteArray(Charsets.US_ASCII), ci, sid)))
        val generator = TransferPake.calculateGenerator(prs, sid, ci)
        assertEquals(draft.getString("generator"), hex(generator))
        val ya = unhex(draft.getString("ya"))
        val yb = unhex(draft.getString("yb"))
        val receiver = TransferPake.x25519(ya, generator)
        val sender = TransferPake.x25519(yb, generator)
        assertEquals(draft.getString("Ya"), hex(receiver))
        assertEquals(draft.getString("Yb"), hex(sender))
        val shared = TransferPake.x25519(ya, sender)
        assertEquals(draft.getString("K"), hex(shared))
        assertArrayEquals(shared, TransferPake.x25519(yb, receiver))
        val key = TransferPake.sessionKey(sid, shared, receiver, sender, unhex(draft.getString("ada")), unhex(draft.getString("adb")))
        assertEquals(draft.getString("isk_ir"), hex(key))
        val scalar = unhex(draft.getString("low_order_scalar"))
        for (case in objects(draft.getJSONArray("low_order"))) {
            assertEquals(case.getString("q"), hex(TransferPake.x25519(scalar, unhex(case.getString("u")))), case.getString("u"))
        }
    }

    @Test
    fun elligator2MatchesTheDesktop() {
        for (case in objects(vectors.getJSONArray("elligator2"))) {
            val element = TransferPake.fromLittleEndian(unhex(case.getString("field_element")))
            assertEquals(case.getString("u"), hex(TransferPake.littleEndian(TransferPake.elligator2(element))))
        }
    }

    @Test
    fun lowOrderPointsGiveNoSharedKey() {
        val list = vectors.getJSONArray("low_order_points")
        for (index in 0 until list.length()) {
            assertArrayEquals(ByteArray(32), TransferPake.x25519(ByteArray(32) { 0x11 }, unhex(list.getString(index))))
        }
    }

    @Test
    fun aTamperedVaultIsRefused() {
        val key = ByteArray(64) { 7 }
        val sid = ByteArray(16) { 3 }
        val sealed = TransferPake.seal(key, sid, payload)
        sealed[sealed.size - 1] = (sealed[sealed.size - 1].toInt() xor 1).toByte()
        assertThrows<VaultException> { TransferPake.unseal(key, sid, sealed) }
    }

    @Test
    fun littleEndianRoundTripsLargeValues() {
        val value = BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(20))
        assertEquals(value, TransferPake.fromLittleEndian(TransferPake.littleEndian(value)))
        assertEquals(BigInteger.ZERO, TransferPake.fromLittleEndian(TransferPake.littleEndian(BigInteger.ZERO)))
    }

    @Test
    fun aVersion1SenderIsReachedByFallingBackAndTheFirstTryHidesTheCode() {
        val heard = Collections.synchronizedList(mutableListOf<ByteArray>())
        ServerSocket(0, 2, InetAddress.getByName("127.0.0.1")).use { server ->
            val sender = Thread {
                repeat(2) {
                    server.accept().use { connection ->
                        val first = connection.getInputStream().readNBytes(10)
                        if (first.copyOfRange(0, 4).contentEquals("LPS2".toByteArray(Charsets.US_ASCII))) {
                            heard += first + connection.getInputStream().readNBytes(42)
                            connection.getOutputStream().write("NO".toByteArray(Charsets.US_ASCII))
                        } else {
                            heard += first
                            val length = payload.size
                            connection.getOutputStream().write(
                                "OK".toByteArray(Charsets.US_ASCII) +
                                    byteArrayOf(0, 0, (length ushr 8).toByte(), length.toByte()) + payload
                            )
                        }
                    }
                }
            }.also { it.start() }
            assertArrayEquals(payload, VaultSync.receiveVault("123456", "127.0.0.1:${server.localPort}", 5_000))
            sender.join(5_000)
        }
        assertEquals(listOf("LPS2", "LPS1"), heard.map { String(it.copyOfRange(0, 4), Charsets.US_ASCII) })
        assertFalse(String(heard[0], Charsets.ISO_8859_1).contains("123456"))
        assertEquals("LPS1123456", String(heard[1], Charsets.US_ASCII))
    }

    @Test
    fun aVersion1ReceiverStillGetsTheVault() {
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            Socket("127.0.0.1", offer.port).use { connection ->
                connection.soTimeout = 5_000
                connection.getOutputStream().write("LPS1123456".toByteArray(Charsets.US_ASCII))
                val input = connection.getInputStream()
                assertEquals("OK", String(readExact(input, 2), Charsets.US_ASCII))
                val length = BigInteger(1, readExact(input, 4)).toInt()
                assertArrayEquals(payload, readExact(input, length))
            }
        } finally {
            offer.stop()
        }
    }

    @Test
    fun leavingAfterTheSendersAnswerCountsAsAGuess() {
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            val sid = ByteArray(16) { 1 }
            val point = TransferPake.x25519(ByteArray(32) { 2 }, TransferPake.calculateGenerator("000000", sid))
            repeat(VaultSync.MAX_WRONG_CODES) { attempt ->
                Socket("127.0.0.1", offer.port).use { connection ->
                    connection.soTimeout = 5_000
                    connection.getOutputStream().write("LPS2".toByteArray(Charsets.US_ASCII) + sid + point)
                    assertEquals("OK", String(readExact(connection.getInputStream(), 2), Charsets.US_ASCII))
                    readExact(connection.getInputStream(), 64)
                }
                val deadline = System.nanoTime() + 2_000_000_000L
                while (offer.wrongCodes <= attempt && System.nanoTime() < deadline) Thread.sleep(10)
            }
            assertEquals(VaultSync.MAX_WRONG_CODES, offer.wrongCodes)
            assertEquals(VaultSync.TOO_MANY_WRONG_CODES, offer.error)
            assertFalse(offer.sent)
        } finally {
            offer.stop()
        }
    }

    @Test
    fun aLowOrderPointCountsAsAGuess() {
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            Socket("127.0.0.1", offer.port).use { connection ->
                connection.soTimeout = 5_000
                connection.getOutputStream().write("LPS2".toByteArray(Charsets.US_ASCII) + ByteArray(16) { 1 } + ByteArray(32))
                assertEquals("NO", String(readExact(connection.getInputStream(), 2), Charsets.US_ASCII))
            }
            assertEquals(1, offer.wrongCodes)
            assertTrue(offer.error.isEmpty())
        } finally {
            offer.stop()
        }
    }
}
