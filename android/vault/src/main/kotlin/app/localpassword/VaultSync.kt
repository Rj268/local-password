package app.localpassword

import java.io.IOException
import java.io.InputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Send the encrypted vault to another device on the same network.
 * The pairing code is checked before any bytes are sent. The passphrase is not
 * part of this exchange.
 *
 * Both devices turn the pairing code into a shared key with CPace ([TransferPake]),
 * so the code never crosses the network and each connection allows one guess at it.
 * The vault is then sent encrypted with that key. Version 1 ("LPS1", the code in the
 * clear) is still accepted for one release, so 1.32 and earlier can take part.
 *
 * The receiving device lists every offer it hears and the user picks the one whose
 * address the sending device shows. It never sends the code to the first device
 * that answers, so a device that only pretends to offer a vault cannot collect it.
 */
object VaultSync {
    private val MAGIC = "LPS1".toByteArray(Charsets.US_ASCII)
    private const val CODE_LENGTH = 6
    const val UDP_PORT = 39221

    // About 6,000 entries with full notes and history. 1.31.10 and earlier stop at 1 MiB.
    const val MAX_VAULT_BYTES = 16 * 1024 * 1024
    private const val MAX_VAULT_MEGABYTES = MAX_VAULT_BYTES / (1024 * 1024)
    private const val OFFER_SECONDS = 120

    /** Listen this long after the first offer is heard, so the others show up too. */
    const val GATHER_MS = 2_000L

    /** More offers than this on one network are not worth listing. */
    const val MAX_FOUND_OFFERS = 16

    val NO_OFFERS: String
        get() = VaultText.text("No device is offering a vault.")

    /** A device offering a vault, as heard on this network. */
    data class FoundOffer(val host: String, val port: Int) {
        val address: String get() = "$host:$port"
    }

    fun tooLargeToSend(): String = VaultText.text(
        "This vault is larger than %1\$s MB, too large to send over the network. Use Export vault and copy the file to the other device instead.",
        MAX_VAULT_MEGABYTES
    )

    fun tooLargeToReceive(): String = VaultText.text(
        "The other device's vault is larger than %1\$s MB, too large to receive over the network. Use Export vault on that device and copy the file here instead.",
        MAX_VAULT_MEGABYTES
    )

    // Three guesses at a 6-digit code succeed with probability 3 in 1,000,000.
    const val MAX_WRONG_CODES = 3
    val TOO_MANY_WRONG_CODES: String
        get() = VaultText.text("Too many wrong pairing codes, so the offer stopped. Nothing was sent. Start a new offer to try again.")
    private val random = SecureRandom()

    fun newPairingCode(): String = buildString(CODE_LENGTH) {
        repeat(CODE_LENGTH) { append(random.nextInt(10)) }
    }

    fun normalizeCode(code: String): String {
        val digits = code.filter { it.isDigit() }
        if (digits.length != CODE_LENGTH) {
            throw VaultException(VaultText.text("The pairing code is 6 digits."))
        }
        return digits
    }

    fun lanAddresses(): List<String> = try {
        DatagramSocket().use { probe ->
            probe.connect(InetAddress.getByName("192.0.2.1"), 9)
            val address = probe.localAddress?.hostAddress ?: ""
            if (address.isNotEmpty() && !address.startsWith("127.")) listOf(address) else emptyList()
        }
    } catch (_: IOException) {
        emptyList()
    }

    class Offer(payload: ByteArray, code: String? = null, host: String? = null) {
        val payload: ByteArray = payload.copyOf()
        val code: String = if (code == null) newPairingCode() else normalizeCode(code)

        @Volatile var port: Int = 0

        @Volatile var sent: Boolean = false

        @Volatile var error: String = ""

        @Volatile var wrongCodes: Int = 0
            private set
        val addresses: List<String> = lanAddresses()

        /**
         * Listen only on this network's address, not on every interface. With no
         * route to find it, fall back to all interfaces so a network without a
         * gateway still works.
         */
        val host: String = host ?: addresses.firstOrNull() ?: "0.0.0.0"

        private val stop = AtomicBoolean(false)
        private var thread: Thread? = null
        private var tcp: ServerSocket? = null
        private var udp: DatagramSocket? = null

        init {
            val magic = if (payload.size >= 3) payload.copyOfRange(0, 3) else ByteArray(0)
            if (!magic.contentEquals("LPV".toByteArray(Charsets.US_ASCII))) {
                throw VaultException(VaultText.text("The vault file is damaged."))
            }
            if (payload.size > MAX_VAULT_BYTES) throw VaultException(tooLargeToSend())
        }

        fun start() {
            thread = Thread(this::serve, "vault-offer").also {
                it.isDaemon = true
                it.start()
            }
            val deadline = System.nanoTime() + 2_000_000_000L
            while (port == 0 && error.isEmpty() && System.nanoTime() < deadline) {
                Thread.sleep(10)
            }
            if (port == 0 && error.isEmpty()) {
                error = VaultText.text("Could not offer the vault on this network.")
            }
        }

        fun stop() {
            stop.set(true)
            try {
                tcp?.close()
            } catch (_: IOException) {
            }
            try {
                udp?.close()
            } catch (_: IOException) {
            }
            thread?.join(2_000)
        }

        fun where(): String {
            if (addresses.isNotEmpty()) {
                return addresses.joinToString(", ") { "$it:$port" }
            }
            if (port != 0) return VaultText.text("port %1\$s", port)
            return ""
        }

        private fun serve() {
            val server = ServerSocket()
            try {
                server.reuseAddress = true
                server.bind(InetSocketAddress(host, 0))
                server.soTimeout = 200
                tcp = server
                // Beacons leave from the same address, which receivers connect back to.
                val beacon = DatagramSocket(InetSocketAddress(host, 0))
                beacon.broadcast = true
                udp = beacon
                // Set last: start() returns once the port is known, so both sockets are ready.
                port = server.localPort
                val deadline = System.nanoTime() + OFFER_SECONDS * 1_000_000_000L
                var nextBeacon = 0L
                while (!stop.get() && System.nanoTime() < deadline && !sent) {
                    val now = System.nanoTime()
                    if (now >= nextBeacon) {
                        sendBeacon()
                        nextBeacon = now + 400_000_000L
                    }
                    try {
                        val connection = server.accept()
                        try {
                            handle(connection)
                        } finally {
                            closePolitely(connection)
                        }
                    } catch (_: SocketTimeoutException) {
                    } catch (_: IOException) {
                        if (!stop.get()) error = VaultText.text("Could not offer the vault on this network.")
                        break
                    }
                }
            } catch (_: IOException) {
                if (!stop.get() && error.isEmpty()) {
                    error = VaultText.text("Could not offer the vault on this network.")
                }
            } finally {
                try {
                    server.close()
                } catch (_: IOException) {
                }
                try {
                    udp?.close()
                } catch (_: IOException) {
                }
            }
        }

        private fun sendBeacon() {
            val socket = udp ?: return
            if (port == 0) return
            val packet = ByteArray(6)
            MAGIC.copyInto(packet)
            packet[4] = (port ushr 8).toByte()
            packet[5] = (port and 0xff).toByte()
            try {
                socket.send(DatagramPacket(packet, packet.size, InetAddress.getByName("255.255.255.255"), UDP_PORT))
            } catch (_: IOException) {
            }
        }

        private fun wrongCode() {
            val count = wrongCodes + 1
            // Set the error before the count, so anyone who sees the third wrong code also sees why the offer stopped.
            if (count >= MAX_WRONG_CODES) {
                error = TOO_MANY_WRONG_CODES
                stop.set(true)
            }
            wrongCodes = count
        }

        private fun handle(connection: Socket) {
            connection.soTimeout = 5_000
            val magic = readExact(connection.getInputStream(), 4)
            if (magic != null && magic.contentEquals(TransferPake.MAGIC_V2)) {
                handleV2(connection)
                return
            }
            val rest = if (magic != null && magic.contentEquals(MAGIC)) readExact(connection.getInputStream(), CODE_LENGTH) else null
            if (rest == null) {
                connection.getOutputStream().write(NO)
                return
            }
            // Version 1, for 1.32 and earlier: the code arrives in the clear. Drop in 1.37.0.
            if (!MessageDigest.isEqual(rest, code.toByteArray(Charsets.US_ASCII))) {
                wrongCode()
                connection.getOutputStream().write(NO)
                return
            }
            val output = connection.getOutputStream()
            output.write(OK)
            output.write(lengthBytes(payload.size))
            output.write(payload)
            output.flush()
            sent = true
        }

        private fun handleV2(connection: Socket) {
            val input = connection.getInputStream()
            val output = connection.getOutputStream()
            val hello = readExact(input, TransferPake.SID_BYTES + TransferPake.POINT_BYTES) ?: run {
                output.write(NO)
                return
            }
            val sid = hello.copyOfRange(0, TransferPake.SID_BYTES)
            val receiverPoint = hello.copyOfRange(TransferPake.SID_BYTES, hello.size)
            val scalar = TransferPake.randomBytes(32)
            val senderPoint = TransferPake.x25519(scalar, TransferPake.calculateGenerator(code, sid))
            val shared = TransferPake.x25519(scalar, receiverPoint)
            if (shared.contentEquals(ByteArray(TransferPake.POINT_BYTES))) {
                wrongCode()
                output.write(NO)
                return
            }
            val key = TransferPake.sessionKey(sid, shared, receiverPoint, senderPoint)
            output.write(OK + senderPoint + TransferPake.senderTag(key))
            output.flush()
            // Any exchange that does not end with the receiver's confirmation was a guess at the code.
            val confirmation = readExact(input, TransferPake.TAG_BYTES)
            if (confirmation == null || !MessageDigest.isEqual(confirmation, TransferPake.receiverTag(key))) {
                wrongCode()
                try {
                    output.write(NO)
                } catch (_: IOException) {
                }
                return
            }
            val sealed = TransferPake.seal(key, sid, payload)
            output.write(OK + lengthBytes(sealed.size) + sealed)
            output.flush()
            sent = true
        }
    }

    private class OlderSender : Exception()

    private val OK = "OK".toByteArray(Charsets.US_ASCII)
    private val NO = "NO".toByteArray(Charsets.US_ASCII)

    private fun lengthBytes(length: Int) = byteArrayOf(
        (length ushr 24).toByte(),
        (length ushr 16).toByte(),
        (length ushr 8).toByte(),
        length.toByte()
    )

    /**
     * Every device offering a vault on this network, in the order heard. Waits up to
     * [timeoutMs] for the first offer, then listens [gatherMs] more. Nothing is sent
     * to any of them: the user picks one by its address.
     */
    fun findOffers(
        timeoutMs: Long = 60_000,
        gatherMs: Long = GATHER_MS,
        port: Int = UDP_PORT,
        stop: AtomicBoolean? = null
    ): List<FoundOffer> {
        val udp = DatagramSocket(null)
        try {
            udp.reuseAddress = true
            udp.bind(InetSocketAddress(port))
        } catch (_: IOException) {
            udp.close()
            throw VaultException(VaultText.text("Could not listen for the other device."))
        }
        udp.soTimeout = 200
        val found = mutableListOf<FoundOffer>()
        var deadline = System.nanoTime() + timeoutMs * 1_000_000L
        try {
            val buffer = ByteArray(32)
            while (System.nanoTime() < deadline && found.size < MAX_FOUND_OFFERS && stop?.get() != true) {
                val packet = DatagramPacket(buffer, buffer.size)
                try {
                    udp.receive(packet)
                } catch (_: SocketTimeoutException) {
                    continue
                }
                if (packet.length < 6) continue
                val data = packet.data
                if (!data.copyOfRange(0, 4).contentEquals(MAGIC)) continue
                val offerPort = ((data[4].toInt() and 0xff) shl 8) or (data[5].toInt() and 0xff)
                val host = packet.address?.hostAddress ?: continue
                val offer = FoundOffer(host, offerPort)
                if (offerPort == 0 || offer in found) continue
                if (found.isEmpty()) deadline = minOf(deadline, System.nanoTime() + gatherMs * 1_000_000L)
                found += offer
            }
        } finally {
            udp.close()
        }
        return found
    }

    /** Pulls a vault from the device at [address], which the user picked or typed. */
    fun receiveVault(code: String, address: String, timeoutMs: Long = 90_000): ByteArray {
        val pairing = normalizeCode(code)
        val deadline = System.nanoTime() + timeoutMs * 1_000_000L
        val (host, port) = splitAddress(address)
        return try {
            pullV2(host, port, pairing, deadline)
        } catch (_: OlderSender) {
            // 1.32 and earlier answer version 2 with NO before any pairing step. Drop in 1.37.0.
            pull(host, port, pairing, deadline)
        }
    }

    private fun connect(host: String, port: Int, deadline: Long): Socket {
        val remaining = ((deadline - System.nanoTime()) / 1_000_000L).coerceAtLeast(1_000)
        val connection = Socket()
        try {
            connection.connect(InetSocketAddress(host, port), remaining.coerceAtMost(5_000).toInt())
            connection.soTimeout = remaining.coerceAtMost(10_000).toInt()
        } catch (_: IOException) {
            connection.close()
            throw VaultException(VaultText.text("Could not reach the other device."))
        }
        return connection
    }

    private fun readLength(input: InputStream, overhead: Int): Int {
        val lengthBytes = readExact(input, 4)
            ?: throw VaultException(VaultText.text("The other device closed the connection."))
        val length = ((lengthBytes[0].toInt() and 0xff) shl 24) or
            ((lengthBytes[1].toInt() and 0xff) shl 16) or
            ((lengthBytes[2].toInt() and 0xff) shl 8) or
            (lengthBytes[3].toInt() and 0xff)
        // A length above 2 GiB reads as negative.
        if (length < 0 || length > MAX_VAULT_BYTES + overhead) throw VaultException(tooLargeToReceive())
        if (length < 48 + overhead) throw VaultException(VaultText.text("The vault file is damaged."))
        return length
    }

    private fun pullV2(host: String, port: Int, code: String, deadline: Long): ByteArray {
        val connection = connect(host, port, deadline)
        try {
            val input = connection.getInputStream()
            val output = connection.getOutputStream()
            val sid = TransferPake.randomBytes(TransferPake.SID_BYTES)
            val scalar = TransferPake.randomBytes(32)
            val receiverPoint = TransferPake.x25519(scalar, TransferPake.calculateGenerator(code, sid))
            output.write(TransferPake.MAGIC_V2 + sid + receiverPoint)
            output.flush()
            // An older sender closes after the first 10 bytes, which can reset the connection.
            val marker = try {
                readExact(input, 2)
            } catch (_: IOException) {
                null
            }
            if (marker == null || marker.contentEquals(NO)) throw OlderSender()
            val answer = (if (marker.contentEquals(OK)) readExact(input, TransferPake.POINT_BYTES + TransferPake.TAG_BYTES) else null)
                ?: throw VaultException(VaultText.text("The other device closed the connection."))
            val senderPoint = answer.copyOfRange(0, TransferPake.POINT_BYTES)
            val senderTag = answer.copyOfRange(TransferPake.POINT_BYTES, answer.size)
            val shared = TransferPake.x25519(scalar, senderPoint)
            val key = TransferPake.sessionKey(sid, shared, receiverPoint, senderPoint)
            if (shared.contentEquals(ByteArray(TransferPake.POINT_BYTES)) ||
                !MessageDigest.isEqual(senderTag, TransferPake.senderTag(key))
            ) {
                // Tell the sender, and wait until it has counted the wrong code.
                output.write(ByteArray(TransferPake.TAG_BYTES))
                output.flush()
                readExact(input, 2)
                throw VaultException(VaultText.text("That pairing code was refused."))
            }
            output.write(TransferPake.receiverTag(key))
            output.flush()
            val result = readExact(input, 2)
            if (result == null || !result.contentEquals(OK)) {
                throw VaultException(VaultText.text("That pairing code was refused."))
            }
            val sealed = readExact(input, readLength(input, TransferPake.SEAL_OVERHEAD))
                ?: throw VaultException(VaultText.text("The vault file is damaged."))
            val blob = TransferPake.unseal(key, sid, sealed)
            if (blob.size < 3 || !blob.copyOfRange(0, 3).contentEquals("LPV".toByteArray(Charsets.US_ASCII))) {
                throw VaultException(VaultText.text("The vault file is damaged."))
            }
            return blob
        } catch (exc: VaultException) {
            throw exc
        } catch (exc: OlderSender) {
            throw exc
        } catch (_: IOException) {
            throw VaultException(VaultText.text("The other device closed the connection."))
        } finally {
            connection.close()
        }
    }

    private fun pull(host: String, port: Int, code: String, deadline: Long): ByteArray {
        val connection = connect(host, port, deadline)
        try {
            connection.getOutputStream().write(MAGIC + code.toByteArray(Charsets.US_ASCII))
            connection.getOutputStream().flush()
            val marker = readExact(connection.getInputStream(), 2)
            if (marker == null || !marker.contentEquals(OK)) {
                throw VaultException(VaultText.text("That pairing code was refused."))
            }
            val length = readLength(connection.getInputStream(), 0)
            val blob = readExact(connection.getInputStream(), length)
                ?: throw VaultException(VaultText.text("The vault file is damaged."))
            val magic = blob.copyOfRange(0, 3)
            if (!magic.contentEquals("LPV".toByteArray(Charsets.US_ASCII))) {
                throw VaultException(VaultText.text("The vault file is damaged."))
            }
            return blob
        } catch (exc: VaultException) {
            throw exc
        } catch (_: IOException) {
            throw VaultException(VaultText.text("Could not reach the other device."))
        } finally {
            connection.close()
        }
    }

    private fun splitAddress(address: String): Pair<String, Int> {
        val text = address.trim()
        val split = text.lastIndexOf(':')
        if (split <= 0 || split == text.lastIndex) {
            throw VaultException(VaultText.text("The other device's address needs a port, such as 192.168.1.20:12345."))
        }
        val host = text.substring(0, split)
        val port = text.substring(split + 1).toIntOrNull()
        if (host.isEmpty() || port == null || port < 1 || port > 65535) {
            throw VaultException(VaultText.text("The other device's address needs a port, such as 192.168.1.20:12345."))
        }
        return host to port
    }

    /**
     * Closes a connection so that the answer already sent still arrives. Closing a socket while
     * the other side's bytes are still unread resets the connection, and Windows then throws away
     * an answer such as NO before the receiver reads it. So stop sending, read and drop what is
     * left (for at most a second and 64 KiB), and only then close. The desktop app does the same.
     */
    private fun closePolitely(connection: Socket) {
        try {
            connection.shutdownOutput()
            connection.soTimeout = 200
            val input = connection.getInputStream()
            val buffer = ByteArray(4_096)
            val deadline = System.nanoTime() + 1_000_000_000L
            var drained = 0
            while (System.nanoTime() < deadline && drained < 65_536) {
                val read = input.read(buffer)
                if (read < 0) break
                drained += read
            }
        } catch (_: IOException) {
        } finally {
            try {
                connection.close()
            } catch (_: IOException) {
            }
        }
    }

    private fun readExact(input: InputStream, size: Int): ByteArray? {
        val buffer = ByteArray(size)
        var offset = 0
        while (offset < size) {
            val count = try {
                input.read(buffer, offset, size - offset)
            } catch (_: SocketTimeoutException) {
                return null
            }
            if (count < 0) return null
            offset += count
        }
        return buffer
    }
}
