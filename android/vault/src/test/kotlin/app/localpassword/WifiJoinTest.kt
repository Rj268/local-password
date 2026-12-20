package app.localpassword

import java.net.InetAddress
import java.security.SecureRandom
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** Join over Wi-Fi on this computer, the same cases as tests/test_wifi_join.py. */
class WifiJoinTest {
    private val running = mutableListOf<WifiJoin.DeviceOffer>()

    /** An in-memory stand-in for Bonjour. Port 0 only listens, as the real one does. */
    private class Bus(val host: String = "127.0.0.1") {
        val announced = mutableListOf<Pair<WifiPeer, Map<String, String>>>()
        val listeners = mutableListOf<(WifiPeer) -> Unit>()
        val ports = mutableListOf<Int>()

        inner class Member : WifiDiscovery {
            private var mine: WifiPeer? = null
            private var listener: ((WifiPeer) -> Unit)? = null

            override fun start(port: Int, txt: Map<String, String>, found: (WifiPeer) -> Unit, lost: (String) -> Unit) {
                synchronized(this@Bus) {
                    ports += port
                    if (port != 0) {
                        val peer = WifiPeer(InetAddress.getByName(host), port, unhex(txt.getValue("n")), unhex(txt.getValue("t")))
                        mine = peer
                        announced += peer to txt
                        listeners.forEach { it(peer) }
                    }
                    listener = found
                    listeners += found
                    announced.forEach { (peer, _) -> if (peer !== mine) found(peer) }
                }
            }

            override fun stop() {
                synchronized(this@Bus) {
                    announced.removeAll { it.first === mine }
                    listener?.let { listeners -= it }
                }
            }
        }

        private fun unhex(text: String) = ByteArray(text.length / 2) { text.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
    }

    private fun payload(): ByteArray = "LPV2".toByteArray() + ByteArray(200).also { SecureRandom().nextBytes(it) }

    private fun offer(bus: Bus, payload: ByteArray): WifiJoin.DeviceOffer =
        WifiJoin.DeviceOffer(payload, bus.Member(), host = "127.0.0.1").also {
            it.start()
            running += it
        }

    private fun join(bus: Bus, code: String) = WifiJoin.joinVault(code, { bus.Member() }, lookMs = 3_000, allowLoopback = true)

    @AfterEach
    fun cleanUp() {
        running.forEach { it.stop() }
    }

    @Test
    fun theCodeAloneBringsTheVault() {
        val bus = Bus()
        val vault = payload()
        val waiting = offer(bus, vault)
        assertTrue(waiting.announced)
        assertArrayEquals(vault, join(bus, waiting.code))
        assertTrue(waiting.sent)
    }

    @Test
    fun aWrongCodeCountsAsOneWrongCode() {
        val bus = Bus()
        val waiting = offer(bus, payload())
        val wrong = if (waiting.code == "000000") "111111" else "000000"
        assertThrows(VaultException::class.java) { join(bus, wrong) }
        assertEquals(1, waiting.offer.wrongCodes)
        assertFalse(waiting.sent)
    }

    @Test
    fun withTwoOffersTheCodePicksItsOwn() {
        val bus = Bus()
        val first = offer(bus, payload())
        val secondVault = payload()
        var second = offer(bus, secondVault)
        while (second.code == first.code) {
            second.stop()
            second = offer(bus, secondVault)
        }
        assertArrayEquals(secondVault, join(bus, second.code))
        assertFalse(first.sent)
    }

    @Test
    fun nothingWaitingSaysSo() {
        val problem = assertThrows(VaultException::class.java) {
            WifiJoin.joinVault("123456", { Bus().Member() }, lookMs = 300, allowLoopback = true)
        }
        assertEquals(WifiJoin.noDeviceFound(), problem.message)
    }

    @Test
    fun aBadCodeIsRefusedBeforeLooking() {
        var looked = false
        assertThrows(VaultException::class.java) {
            WifiJoin.joinVault("12ab", {
                looked = true
                Bus().Member()
            })
        }
        assertFalse(looked)
    }

    @Test
    fun theAnnouncementSaysNothingAboutTheVault() {
        val bus = Bus()
        offer(bus, payload())
        val txt = bus.announced.single().second
        assertEquals(setOf("n", "t"), txt.keys)
        assertEquals("00".repeat(WifiSyncProtocol.BEACON_TAG_BYTES), txt.getValue("t"))
        assertEquals(WifiSyncProtocol.BEACON_NONCE_BYTES * 2, txt.getValue("n").length)
        assertTrue(WifiJoin.announcement().getValue("n") != WifiJoin.announcement().getValue("n"))
    }

    @Test
    fun theNewDeviceOnlyListens() {
        val bus = Bus()
        val waiting = offer(bus, payload())
        join(bus, waiting.code)
        assertEquals(listOf(waiting.offer.port, 0), bus.ports)
    }

    @Test
    fun offersOutsideTheLocalNetworkAreIgnored() {
        val bus = Bus(host = "8.8.8.8")
        offer(bus, payload())
        val found = WifiJoin.findDevices(bus.Member(), lookMs = 300, allowLoopback = true)
        assertTrue(found.isEmpty())
    }

    @Test
    fun aTypedAddressNeedsNoDiscovery() {
        val bus = Bus()
        val vault = payload()
        val waiting = offer(bus, vault)
        var looked = false
        val blob = WifiJoin.joinVault(waiting.code, {
            looked = true
            bus.Member()
        }, address = "127.0.0.1:${waiting.offer.port}")
        assertArrayEquals(vault, blob)
        assertFalse(looked)
    }

    @Test
    fun joinUsesItsOwnServiceType() {
        assertEquals("_lpjoin._tcp", WifiSyncProtocol.JOIN_SERVICE_TYPE)
        assertTrue(WifiSyncProtocol.JOIN_SERVICE_TYPE != WifiSyncProtocol.SERVICE_TYPE)
    }
}
