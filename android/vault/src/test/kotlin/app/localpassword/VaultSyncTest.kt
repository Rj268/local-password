package app.localpassword

import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

class VaultSyncTest {
    @Test
    fun aPairingCodePullsTheVault() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            assertEquals("", offer.error)
            val got = VaultSync.receiveVault("12 34 56", "127.0.0.1:${offer.port}", 5_000)
            assertArrayEquals(payload, got)
            val deadline = System.nanoTime() + 2_000_000_000L
            while (!offer.sent && System.nanoTime() < deadline) Thread.sleep(10)
            assertTrue(offer.sent)
        } finally {
            offer.stop()
        }
    }

    @Test
    fun aThreeMegabyteVaultTransfers() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(3 * 1024 * 1024) { it.toByte() }
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            assertArrayEquals(payload, VaultSync.receiveVault("123456", "127.0.0.1:${offer.port}", 10_000))
        } finally {
            offer.stop()
        }
    }

    @Test
    fun anOversizedVaultIsRefusedAsTooLargeNotDamaged() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(VaultSync.MAX_VAULT_BYTES)
        val error = assertThrows<VaultException> { VaultSync.Offer(payload, "123456", host = "127.0.0.1") }
        assertTrue(error.message!!.contains("too large to send"))
        assertTrue(error.message!!.contains("16 MB"))
    }

    @Test
    fun receivingAnOversizedVaultSaysItIsTooLarge() {
        // A sender that knows the code, then announces more than the limit.
        java.net.ServerSocket(0, 2, java.net.InetAddress.getByName("127.0.0.1")).use { server ->
            val answer = Thread {
                server.accept().use { connection ->
                    val input = connection.getInputStream()
                    val hello = input.readNBytes(4 + TransferPake.SID_BYTES + TransferPake.POINT_BYTES)
                    val sid = hello.copyOfRange(4, 4 + TransferPake.SID_BYTES)
                    val receiverPoint = hello.copyOfRange(4 + TransferPake.SID_BYTES, hello.size)
                    val scalar = TransferPake.randomBytes(32)
                    val senderPoint = TransferPake.x25519(scalar, TransferPake.calculateGenerator("123456", sid))
                    val key = TransferPake.sessionKey(sid, TransferPake.x25519(scalar, receiverPoint), receiverPoint, senderPoint)
                    val output = connection.getOutputStream()
                    output.write("OK".toByteArray(Charsets.US_ASCII) + senderPoint + TransferPake.senderTag(key))
                    input.readNBytes(TransferPake.TAG_BYTES)
                    val length = VaultSync.MAX_VAULT_BYTES + TransferPake.SEAL_OVERHEAD + 1
                    output.write(
                        "OK".toByteArray(Charsets.US_ASCII) +
                            byteArrayOf((length ushr 24).toByte(), (length ushr 16).toByte(), (length ushr 8).toByte(), length.toByte())
                    )
                }
            }.also { it.start() }
            val error = assertThrows<VaultException> {
                VaultSync.receiveVault("123456", "127.0.0.1:${server.localPort}", 5_000)
            }
            assertTrue(error.message!!.contains("too large to receive"))
            answer.join(5_000)
        }
    }

    @Test
    fun anOfferTimesOutClosesItsPortAndItsCodeStopsWorking() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.offerMillis = 600
        offer.start()
        try {
            val port = offer.port
            val deadline = System.currentTimeMillis() + 5_000
            while (!offer.expired && System.currentTimeMillis() < deadline) Thread.sleep(10)
            assertTrue(offer.expired)
            assertFalse(offer.sent)
            assertEquals(VaultSync.offerTimedOut(), offer.error)
            assertThrows<VaultException> { VaultSync.receiveVault("123456", "127.0.0.1:$port", 2_000) }
        } finally {
            offer.stop()
        }
    }

    @Test
    fun aCancelledOfferIsNotReportedAsTimedOut() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.offerMillis = 600
        offer.start()
        offer.stop()
        Thread.sleep(800)
        assertFalse(offer.expired)
        assertEquals("", offer.error)
    }

    @Test
    fun aWrongCodeIsRefused() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            val error = assertThrows<VaultException> {
                VaultSync.receiveVault("000000", "127.0.0.1:${offer.port}", 5_000)
            }
            assertEquals("That pairing code was refused.", error.message)
            assertFalse(offer.sent)
        } finally {
            offer.stop()
        }
    }

    @Test
    fun theThirdWrongCodeStopsTheOffer() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            for (guess in listOf("000000", "111111", "222222")) {
                assertThrows<VaultException> {
                    VaultSync.receiveVault(guess, "127.0.0.1:${offer.port}", 5_000)
                }
            }
            assertEquals(VaultSync.MAX_WRONG_CODES, offer.wrongCodes)
            assertEquals(VaultSync.TOO_MANY_WRONG_CODES, offer.error)
            Thread.sleep(500)
            assertThrows<VaultException> {
                VaultSync.receiveVault("123456", "127.0.0.1:${offer.port}", 2_000)
            }
            assertFalse(offer.sent)
        } finally {
            offer.stop()
        }
    }

    @Test
    fun aTypoStillLeavesRoomForTheRightCode() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            for (guess in listOf("123465", "123546")) {
                assertThrows<VaultException> {
                    VaultSync.receiveVault(guess, "127.0.0.1:${offer.port}", 5_000)
                }
            }
            assertArrayEquals(payload, VaultSync.receiveVault("123456", "127.0.0.1:${offer.port}", 5_000))
            assertEquals("", offer.error)
        } finally {
            offer.stop()
        }
    }

    @Test
    fun aDroppedConnectionDoesNotEndTheOffer() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            val sid = ByteArray(TransferPake.SID_BYTES) { 1 }
            val point = TransferPake.x25519(ByteArray(32) { 2 }, TransferPake.calculateGenerator("000000", sid))
            val hello = TransferPake.MAGIC_V2 + sid + point
            for (said in listOf(ByteArray(0), hello.copyOf(1), hello.copyOf(30), hello)) {
                val connection = java.net.Socket("127.0.0.1", offer.port)
                connection.soTimeout = 5_000
                connection.getOutputStream().write(said)
                if (said === hello) {
                    // The sender's proof tells whether the guess was right, so dropping it now counts as one.
                    val proof = ByteArray(2 + TransferPake.POINT_BYTES + TransferPake.TAG_BYTES)
                    java.io.DataInputStream(connection.getInputStream()).readFully(proof)
                }
                // Close without the normal end, as when a device leaves the Wi-Fi.
                connection.setSoLinger(true, 0)
                connection.close()
            }
            assertArrayEquals(payload, VaultSync.receiveVault("123456", "127.0.0.1:${offer.port}", 5_000))
            assertEquals(1, offer.wrongCodes)
            assertEquals("", offer.error)
        } finally {
            offer.stop()
        }
    }

    @Test
    fun connectionsThatAreNotPairingAttemptsDoNotCount() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            repeat(5) {
                java.net.Socket("127.0.0.1", offer.port).use { probe ->
                    probe.soTimeout = 5_000
                    probe.getOutputStream().write("GET / HTTP".toByteArray(Charsets.US_ASCII))
                    val reply = ByteArray(2)
                    var read = 0
                    while (read < 2) {
                        val count = probe.getInputStream().read(reply, read, 2 - read)
                        if (count < 0) break
                        read += count
                    }
                    assertArrayEquals("NO".toByteArray(Charsets.US_ASCII), reply)
                    // A normal end, not a reset: on Windows a reset loses the NO before it is read.
                    assertEquals(-1, probe.getInputStream().read())
                }
            }
            assertEquals(0, offer.wrongCodes)
            assertArrayEquals(payload, VaultSync.receiveVault("123456", "127.0.0.1:${offer.port}", 5_000))
        } finally {
            offer.stop()
        }
    }

    @Test
    fun theSameVaultMergesAndADifferentVaultDoesNot() {
        val blob = javaClass.getResourceAsStream("/computer.vault")!!.readBytes()
        val opened = Vault.open("correct horse", blob)
        val resealed = Vault.seal(opened, opened.items + SavedPassword("Mail", "second"))
        val read = Vault.itemsFromSameVault(resealed, opened)
        assertEquals(listOf("Email", "Router", "Mail"), read?.map { it.name })
        val (other, _) = Vault.create(
            "another-secret",
            "alpha bravo charlie delta echo foxtrot golf hotel",
            listOf(SavedPassword("Bank", "horse"))
        )
        assertNull(Vault.itemsFromSameVault(other, opened))
    }

    @Test
    fun aDifferentPasswordForTheSameNameIsKeptBesideIt() {
        val local = listOf(SavedPassword("Email", "alpha"), SavedPassword("Bank", "one"))
        val incoming = listOf(
            SavedPassword("Email", "alpha"),
            SavedPassword("Bank", "two"),
            SavedPassword("Mail", "three")
        )
        val (merged, splits) = Vault.mergeSaved(local, incoming)
        assertEquals(1, splits)
        assertEquals(listOf("Email", "Bank", "Bank (other device)", "Mail"), merged.map { it.name })
        assertEquals("two", merged[2].password)
    }

    private fun freeUdpPort(): Int = java.net.DatagramSocket(0, java.net.InetAddress.getLoopbackAddress()).use { it.localPort }

    private fun beacon(magic: String, offerPort: Int?): ByteArray {
        val head = magic.toByteArray(Charsets.US_ASCII)
        return if (offerPort == null) head else head + byteArrayOf((offerPort ushr 8).toByte(), (offerPort and 0xff).toByte())
    }

    private fun send(port: Int, packets: List<ByteArray>) {
        java.net.DatagramSocket().use { sender ->
            for (packet in packets) {
                sender.send(java.net.DatagramPacket(packet, packet.size, java.net.InetAddress.getLoopbackAddress(), port))
            }
        }
    }

    private fun findInBackground(port: Int, timeoutMs: Long, gatherMs: Long): Pair<Thread, MutableList<VaultSync.FoundOffer>> {
        val result = java.util.Collections.synchronizedList(mutableListOf<VaultSync.FoundOffer>())
        val listener = Thread { result += VaultSync.findOffers(timeoutMs, gatherMs, port) }
        listener.start()
        Thread.sleep(200)
        return listener to result
    }

    @Test
    fun everyDistinctOfferIsListedInTheOrderHeard() {
        val port = freeUdpPort()
        val (listener, result) = findInBackground(port, 5_000, 500)
        send(
            port,
            listOf(
                beacon("LPS1", 4100),
                beacon("nope", 4200),
                beacon("LPS1", null),
                beacon("LPS1", 0),
                beacon("LPS1", 4100),
                beacon("LPS1", 4300)
            )
        )
        listener.join(5_000)
        assertFalse(listener.isAlive)
        assertEquals(listOf("127.0.0.1:4100", "127.0.0.1:4300"), result.map { it.address })
    }

    @Test
    fun listeningStopsSoonAfterTheFirstOffer() {
        val port = freeUdpPort()
        val started = System.nanoTime()
        val (listener, result) = findInBackground(port, 30_000, 300)
        send(port, listOf(beacon("LPS1", 5000)))
        listener.join(5_000)
        assertTrue(System.nanoTime() - started < 5_000_000_000L)
        assertEquals(listOf(VaultSync.FoundOffer("127.0.0.1", 5000)), result.toList())
    }

    @Test
    fun noOfferGivesAnEmptyList() {
        assertEquals(emptyList<VaultSync.FoundOffer>(), VaultSync.findOffers(300, port = freeUdpPort()))
    }

    @Test
    fun theListIsCapped() {
        val port = freeUdpPort()
        val (listener, result) = findInBackground(port, 5_000, 2_000)
        send(port, (0 until 40).map { beacon("LPS1", 6000 + it) })
        listener.join(5_000)
        assertEquals(VaultSync.MAX_FOUND_OFFERS, result.size)
    }

    @Test
    fun receivingNeedsAnAddress() {
        val error = assertThrows<VaultException> { VaultSync.receiveVault("123456", "", 1_000) }
        assertTrue(error.message!!.contains("needs a port"))
    }

    @Test
    fun theOfferListensOnlyOnItsAddress() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456", host = "127.0.0.1")
        offer.start()
        try {
            assertEquals("127.0.0.1", offer.host)
            assertArrayEquals(payload, VaultSync.receiveVault("123456", "127.0.0.1:${offer.port}", 5_000))
        } finally {
            offer.stop()
        }
    }

    @Test
    fun withoutAnAddressTheOfferListensOnEveryInterface() {
        val payload = "LPV2".toByteArray(Charsets.US_ASCII) + ByteArray(60)
        val offer = VaultSync.Offer(payload, "123456")
        assertEquals(offer.addresses.firstOrNull() ?: "0.0.0.0", offer.host)
    }
}
