package app.localpassword

import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.Semaphore
import java.util.concurrent.TimeUnit

/**
 * Sync over Wi-Fi: devices with the same vault swap their sync copies on the
 * local network. The protocol is in [WifiSyncProtocol]; this adds the network:
 * a TCP listener on this phone's local network address, an announcement through
 * a [WifiDiscovery], and the exchange of device copies with a private folder in
 * the app's storage. That folder is then merged exactly like a sync folder
 * ([FolderSync.sync]), by the caller.
 *
 * Only private and link-local addresses take part: a connection from or to any
 * other address is refused before a byte is read or sent. There is no server,
 * no relay and no internet address. The same as wifi_sync.py on the computer;
 * see docs/WIFI_SYNC.md.
 */
object WifiNetwork {
    const val ROUND_SECONDS = 30L
    const val READ_MILLIS = 15_000
    const val SESSION_MILLIS = 120_000L
    const val MAX_SESSIONS = 4

    /** True for addresses on the local network only: never an internet address. */
    fun isLocal(address: InetAddress, allowLoopback: Boolean = false): Boolean {
        val bytes = address.address.map { it.toInt() and 0xff }
        val v4 = when {
            bytes.size == 4 -> bytes
            bytes.size == 16 && bytes.subList(0, 10).all { it == 0 } && bytes[10] == 0xff && bytes[11] == 0xff -> bytes.subList(12, 16)
            else -> null
        }
        if (v4 != null) {
            val (a, b) = v4
            return a == 10 ||
                (a == 172 && b in 16..31) ||
                (a == 192 && b == 168) ||
                (a == 169 && b == 254) ||
                (allowLoopback && a == 127)
        }
        if (bytes.size != 16) return false
        return (bytes[0] == 0xfe && (bytes[1] and 0xc0) == 0x80) ||
            (bytes[0] and 0xfe) == 0xfc ||
            (allowLoopback && bytes.subList(0, 15).all { it == 0 } && bytes[15] == 1)
    }
}

/** Another device's announcement: where it listens, and its beacon. */
class WifiPeer(val address: InetAddress, val port: Int, val nonce: ByteArray, val tag: ByteArray) {
    val name: String get() = hex(nonce)
}

/** Announces this device and hears the others. The app has the real one (NsdManager). */
interface WifiDiscovery {
    /** Throws [IOException] when the system service is not there. */
    fun start(port: Int, txt: Map<String, String>, found: (WifiPeer) -> Unit, lost: (String) -> Unit)

    fun stop()
}

/** What the settings screen shows. */
data class WifiSyncStatus(val running: Boolean = false, val devices: Int = 0, val lastSync: Long = 0L, val problem: String = "")

/** The device copies in the private folder, with their written stamps. */
class WifiCopyStore(val directory: File, private val opened: OpenVault, val device: String) {
    private data class Cached(val modified: Long, val size: Long, val held: HeldCopy, val forgotten: Map<String, String>)

    private val cache = ConcurrentHashMap<String, Cached>()
    private val writeLock = Any()
    private var closed = false

    /** Keeps no more copies. An exchange still running when sync stops then saves nothing. */
    fun close() = synchronized(writeLock) { closed = true }

    /** Devices removed with Manage devices, from this device's own copy. */
    @Volatile
    var forgotten: Map<String, String> = emptyMap()
        private set

    /** Every readable copy here: this device's own and the other devices'. */
    fun held(): List<HeldCopy> {
        val names = directory.list()?.sorted().orEmpty()
        val out = mutableListOf<HeldCopy>()
        for (name in names) {
            if (!FolderSync.isDeviceFile(name)) continue
            val device = name.removePrefix("local-password-").removeSuffix(".lpsync")
            if (name != FolderSync.fileName(device)) continue
            val file = File(directory, name)
            val modified = file.lastModified()
            val size = file.length()
            var cached = cache[device]
            if (cached == null || cached.modified != modified || cached.size != size) {
                val blob = read(device) ?: continue
                val copy = WifiSyncProtocol.acceptCopy(blob, opened, device, null) ?: continue
                cached = Cached(modified, size, HeldCopy(device, copy.written, WifiSyncProtocol.sha256Hex(blob)), copy.forgotten)
                cache[device] = cached
            }
            if (device == this.device) forgotten = cached.forgotten
            out += cached.held
        }
        // A removed device's copy is not passed on, even before the next merge deletes it.
        return out.filterNot { isForgotten(it.device, it.written) }
    }

    fun isForgotten(device: String, written: String): Boolean {
        val removed = forgotten[device] ?: return false
        return device != this.device && written <= removed
    }

    fun read(device: String): ByteArray? = DirectorySyncStore(directory).read(FolderSync.fileName(device), WifiSyncProtocol.MAX_COPY_BYTES)

    /** The bytes of a copy that was offered; empty when it changed or went since. */
    fun offer(device: String, held: List<HeldCopy>): ByteArray {
        val blob = read(device)
        val expected = held.firstOrNull { it.device == device }
        if (blob == null || expected == null || WifiSyncProtocol.sha256Hex(blob) != expected.sha256) return ByteArray(0)
        return blob
    }

    /** Keeps a received copy when it is this vault's, the device's and newer. Never this device's own. */
    fun take(device: String, blob: ByteArray): Boolean {
        if (device == this.device || blob.isEmpty()) return false
        val current = held().firstOrNull { it.device == device }
        val copy = WifiSyncProtocol.acceptCopy(blob, opened, device, current) ?: return false
        if (isForgotten(device, copy.written)) return false
        synchronized(writeLock) {
            if (closed) return false
            directory.mkdirs()
            DirectorySyncStore(directory).write(FolderSync.fileName(device), blob)
        }
        return true
    }
}

/** One exchange with another device, in the order docs/WIFI_SYNC.md gives. */
object WifiSession {
    private class Connection(socket: Socket, private val deadline: Long) {
        private val input: InputStream = socket.getInputStream()
        private val output: OutputStream = socket.getOutputStream()

        fun readExact(size: Int): ByteArray {
            val buffer = ByteArray(size)
            var have = 0
            while (have < size) {
                if (System.currentTimeMillis() > deadline) throw SocketTimeoutException()
                val got = input.read(buffer, have, size - have)
                if (got < 0) throw IOException("The other device closed the connection.")
                have += got
            }
            return buffer
        }

        fun send(data: ByteArray) {
            if (System.currentTimeMillis() > deadline) throw SocketTimeoutException()
            output.write(data)
            output.flush()
        }

        fun sendHandshake(message: ByteArray) = send(byteArrayOf((message.size shr 8).toByte(), message.size.toByte()) + message)

        fun readHandshake(): ByteArray {
            val size = readExact(2).let { ((it[0].toInt() and 0xff) shl 8) or (it[1].toInt() and 0xff) }
            return readExact(size)
        }
    }

    /**
     * Returns how many new copies were kept. Throws [WifiSyncProtocolException] or
     * [IOException] when the exchange fails; nothing half-received is kept, since
     * each copy is checked on its own.
     */
    fun run(socket: Socket, initiator: Boolean, key: ByteArray, store: WifiCopyStore): Int {
        socket.soTimeout = WifiNetwork.READ_MILLIS
        val conn = Connection(socket, System.currentTimeMillis() + WifiNetwork.SESSION_MILLIS)
        val handshake = WifiSyncProtocol.Handshake(initiator, key)
        if (initiator) {
            conn.sendHandshake(handshake.writeMessage())
            handshake.readMessage(conn.readHandshake())
        } else {
            handshake.readMessage(conn.readHandshake())
            conn.sendHandshake(handshake.writeMessage())
        }
        val link = handshake.transport()

        fun expect(kind: Int): ByteArray {
            val (got, body) = link.openRecord(conn::readExact)
            if (got != kind) throw WifiSyncProtocolException("The other device sent records out of order.")
            return body
        }

        fun receiveCopies(wanted: List<String>): Int {
            var kept = 0
            for (device in wanted) {
                if (store.take(device, expect(WifiSyncProtocol.RECORD_COPY))) kept++
            }
            expect(WifiSyncProtocol.RECORD_DONE)
            return kept
        }

        fun sendCopies(devices: List<String>, held: List<HeldCopy>) {
            for (device in devices) conn.send(link.sealRecord(WifiSyncProtocol.RECORD_COPY, store.offer(device, held)))
            conn.send(link.sealRecord(WifiSyncProtocol.RECORD_DONE, ByteArray(0)))
        }

        val mine = store.held()

        // Removed devices' old copies are not asked for. A newer copy brings the device back.
        fun listed(theirs: List<HeldCopy>): List<HeldCopy> = theirs.filterNot { store.isForgotten(it.device, it.written) }

        if (initiator) {
            conn.send(link.sealRecord(WifiSyncProtocol.RECORD_INVENTORY, WifiSyncProtocol.encodeInventory(mine)))
            val theirs = WifiSyncProtocol.decodeInventory(expect(WifiSyncProtocol.RECORD_INVENTORY))
            val asked = WifiSyncProtocol.decodeWant(expect(WifiSyncProtocol.RECORD_WANT), mine)
            val wanted = WifiSyncProtocol.wanted(mine, listed(theirs), store.device)
            conn.send(link.sealRecord(WifiSyncProtocol.RECORD_WANT, WifiSyncProtocol.encodeWant(wanted)))
            sendCopies(asked, mine)
            return receiveCopies(wanted)
        }
        // The responder sends nothing until the initiator's first record has opened.
        val theirs = WifiSyncProtocol.decodeInventory(expect(WifiSyncProtocol.RECORD_INVENTORY))
        val wanted = WifiSyncProtocol.wanted(mine, listed(theirs), store.device)
        conn.send(link.sealRecord(WifiSyncProtocol.RECORD_INVENTORY, WifiSyncProtocol.encodeInventory(mine)))
        conn.send(link.sealRecord(WifiSyncProtocol.RECORD_WANT, WifiSyncProtocol.encodeWant(wanted)))
        val asked = WifiSyncProtocol.decodeWant(expect(WifiSyncProtocol.RECORD_WANT), mine)
        val kept = receiveCopies(wanted)
        sendCopies(asked, mine)
        return kept
    }
}

/** Sync over Wi-Fi while the vault is unlocked and the app is open. */
class WifiSync(
    directory: File,
    opened: OpenVault,
    device: String,
    private val discovery: WifiDiscovery,
    private val received: (Int) -> Unit = {},
    host: InetAddress? = null
) {
    val store = WifiCopyStore(directory, opened, device)

    /** Same key as the vault it was started with: a changed passphrase means a restart. */
    val key: ByteArray = WifiSyncProtocol.syncKey(opened)
    private val loopback = host != null && host.isLoopbackAddress
    private var host: InetAddress? = host
    private val nonce = WifiSyncProtocol.newBeaconNonce()
    private val peers = ConcurrentHashMap<String, WifiPeer>()
    private val syncedWith = ConcurrentHashMap<String, Long>()
    private val busy = ConcurrentHashMap.newKeySet<String>()
    private val sessions = Semaphore(WifiNetwork.MAX_SESSIONS)
    private val wake = LinkedBlockingQueue<Boolean>()

    @Volatile private var stopped = false

    @Volatile private var server: ServerSocket? = null

    @Volatile var problem: String = ""
        private set

    var port: Int = 0
        private set

    fun start() {
        directory().mkdirs()
        val address = host ?: VaultSync.lanAddresses().firstOrNull()?.let { literal(it) }
        if (address == null || !WifiNetwork.isLocal(address, loopback)) {
            problem = "no-network"
            return
        }
        host = address
        val listener = try {
            ServerSocket(0, 8, address)
        } catch (_: IOException) {
            problem = "no-network"
            return
        }
        server = listener
        port = listener.localPort
        val txt = mapOf("n" to hex(nonce), "t" to hex(WifiSyncProtocol.beaconTag(key, nonce)))
        try {
            discovery.start(port, txt, ::found, ::lost)
        } catch (_: IOException) {
            problem = "no-discovery"
        }
        Thread(::acceptLoop, "wifi-sync-accept").apply { isDaemon = true }.start()
        Thread(::roundLoop, "wifi-sync-rounds").apply { isDaemon = true }.start()
    }

    fun stop() {
        stopped = true
        wake.offer(true)
        store.close()
        try {
            discovery.stop()
        } catch (_: IOException) {
        } catch (_: RuntimeException) {
        }
        try {
            server?.close()
        } catch (_: IOException) {
        }
        key.fill(0)
    }

    /** Runs a round now, after a change here. */
    fun poke() {
        wake.offer(true)
    }

    fun status(): WifiSyncStatus {
        val now = System.currentTimeMillis()
        val times = syncedWith.values.toList()
        return WifiSyncStatus(
            running = server != null && !stopped,
            devices = times.count { now - it < 10 * 60 * 1000L },
            lastSync = times.maxOrNull() ?: 0L,
            problem = problem
        )
    }

    private fun directory(): File = store.directory

    /** The phone's own address, written as digits: getByName looks nothing up for these. */
    private fun literal(address: String): InetAddress? =
        if (address.isNotEmpty() && address.all { it.isDigit() || it == '.' }) InetAddress.getByName(address) else null

    private fun found(peer: WifiPeer) {
        if (stopped || peer.nonce.contentEquals(nonce) || !WifiNetwork.isLocal(peer.address, loopback)) return
        if (!WifiSyncProtocol.beaconMatches(key, peer.nonce, peer.tag)) return // Another vault, or someone else's device.
        peers[peer.name] = peer
        if (WifiSyncProtocol.initiates(nonce, peer.nonce)) wake.offer(true)
    }

    private fun lost(name: String) {
        peers.remove(name)
    }

    private fun acceptLoop() {
        val listener = server ?: return
        while (!stopped) {
            val socket = try {
                listener.accept()
            } catch (_: IOException) {
                return
            }
            if (!WifiNetwork.isLocal(socket.inetAddress, loopback) || !sessions.tryAcquire()) {
                close(socket)
                continue
            }
            Thread({
                try {
                    session(socket, initiator = false, address = socket.inetAddress.hostAddress.orEmpty())
                } finally {
                    sessions.release()
                }
            }, "wifi-sync-serve").apply { isDaemon = true }.start()
        }
    }

    private fun roundLoop() {
        while (!stopped) {
            val poked = try {
                wake.poll(WifiNetwork.ROUND_SECONDS, TimeUnit.SECONDS) != null
            } catch (_: InterruptedException) {
                return
            }
            wake.clear()
            if (stopped) return
            for (peer in peers.values.toList()) {
                // On a timer only the device whose nonce sorts first connects; after a
                // change here, connect anyway so the change goes out at once.
                if (poked || WifiSyncProtocol.initiates(nonce, peer.nonce)) connect(peer)
            }
        }
    }

    private fun connect(peer: WifiPeer) {
        if (!busy.add(peer.name)) return
        try {
            val socket = Socket()
            try {
                socket.bind(InetSocketAddress(host, 0))
                socket.connect(InetSocketAddress(peer.address, peer.port), WifiNetwork.READ_MILLIS)
            } catch (_: IOException) {
                close(socket)
                return
            }
            session(socket, initiator = true, address = peer.address.hostAddress.orEmpty())
        } finally {
            busy.remove(peer.name)
        }
    }

    private fun session(socket: Socket, initiator: Boolean, address: String) {
        if (stopped) {
            close(socket)
            return
        }
        val kept = try {
            WifiSession.run(socket, initiator, key, store)
        } catch (_: Exception) {
            // A failed exchange (a stranger, a dropped connection, a damaged list)
            // keeps nothing half-received and must never take the app down.
            return
        } finally {
            close(socket)
        }
        syncedWith[address] = System.currentTimeMillis()
        if (kept > 0) received(kept)
    }

    private fun close(socket: Socket) {
        try {
            socket.close()
        } catch (_: IOException) {
        }
    }
}

private fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }
