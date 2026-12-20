package app.localpassword

import java.io.IOException
import java.security.SecureRandom
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Join over Wi-Fi: give a new device this vault with a 6-digit code and no address to type.
 * The same exchange as wifi_join.py on the desktop.
 *
 * The device with the vault chooses Add a device. It offers the encrypted vault with
 * [VaultSync.Offer] (CPace on the code, then the vault sealed with the resulting key) and
 * announces the offer as [WifiSyncProtocol.JOIN_SERVICE_TYPE]. The announcement holds only
 * a random name, the port and a random value: nothing about the vault or the person.
 *
 * The new device chooses Join my other devices, then Over Wi-Fi, and types the code. It
 * listens for those announcements (it announces nothing itself) and presents the code to
 * each offer it hears. The code never crosses the network; three wrong codes stop an offer.
 * The vault is kept only once its passphrase or recovery key opens it on the new device.
 */
object WifiJoin {
    const val LOOK_MS = 10_000L
    const val GATHER_MS = 1_500L
    const val MAX_OFFERS = 8

    fun noDeviceFound(): String = VaultText.text(
        "No device is waiting to add this one. On a device that has your vault, choose Add a device, keep it open, and check that both devices are on the same Wi-Fi."
    )

    fun cannotLook(): String = VaultText.text(
        "This device cannot look for others on the network. Use Receive vault and type the address instead."
    )

    /** A TXT record for an offer: a fresh random value and an empty tag, so it says nothing about the vault. */
    fun announcement(): Map<String, String> {
        val nonce = ByteArray(WifiSyncProtocol.BEACON_NONCE_BYTES).also { SecureRandom().nextBytes(it) }
        return mapOf(
            "n" to nonce.joinToString("") { "%02x".format(it) },
            "t" to "00".repeat(WifiSyncProtocol.BEACON_TAG_BYTES)
        )
    }

    /** Add a device: offer the encrypted vault until a new device presents the code. */
    class DeviceOffer(payload: ByteArray, private val discovery: WifiDiscovery, host: String? = null) {
        val offer = VaultSync.Offer(payload, host = host)

        @Volatile var announced = false
            private set
        val code: String get() = offer.code
        val sent: Boolean get() = offer.sent
        val error: String get() = offer.error
        val expired: Boolean get() = offer.expired

        fun where(): String = offer.where()

        fun start() {
            offer.start()
            if (offer.error.isNotEmpty() || offer.port == 0) {
                throw VaultException(offer.error.ifEmpty { VaultText.text("Could not offer the vault on this network.") })
            }
            announced = try {
                discovery.start(offer.port, announcement(), {}, {})
                true
            } catch (_: IOException) {
                // Still reachable by its address through Receive vault.
                false
            }
        }

        fun stop() {
            try {
                discovery.stop()
            } catch (_: IOException) {
            }
            offer.stop()
        }
    }

    /** Every device announcing Add a device on this network, in the order heard. */
    fun findDevices(
        discovery: WifiDiscovery,
        lookMs: Long = LOOK_MS,
        gatherMs: Long = GATHER_MS,
        stop: AtomicBoolean? = null,
        allowLoopback: Boolean = false
    ): List<VaultSync.FoundOffer> {
        val found = mutableListOf<VaultSync.FoundOffer>()
        val lock = Object()
        var heard = false
        discovery.start(0, emptyMap(), { peer ->
            if (WifiNetwork.isLocal(peer.address, allowLoopback)) {
                val host = peer.address.hostAddress ?: return@start
                val offer = VaultSync.FoundOffer(host, peer.port)
                synchronized(lock) {
                    if (found.size < MAX_OFFERS && offer !in found) found += offer
                    heard = true
                }
            }
        }, {})
        try {
            var deadline = System.nanoTime() + lookMs * 1_000_000L
            while (System.nanoTime() < deadline && stop?.get() != true) {
                val now = synchronized(lock) { heard.also { heard = false } }
                if (now) deadline = minOf(deadline, System.nanoTime() + gatherMs * 1_000_000L)
                Thread.sleep(100)
            }
        } finally {
            try {
                discovery.stop()
            } catch (_: IOException) {
            }
        }
        return synchronized(lock) { found.toList() }
    }

    /** The encrypted vault from the device that shows this code. Throws [VaultException] with a message. */
    fun joinVault(
        code: String,
        discovery: () -> WifiDiscovery,
        address: String = "",
        lookMs: Long = LOOK_MS,
        stop: AtomicBoolean? = null,
        allowLoopback: Boolean = false
    ): ByteArray {
        val pairing = VaultSync.normalizeCode(code)
        if (address.isNotBlank()) return VaultSync.receiveVault(pairing, address.trim())
        val offers = try {
            findDevices(discovery(), lookMs, stop = stop, allowLoopback = allowLoopback)
        } catch (_: IOException) {
            throw VaultException(cannotLook())
        }
        if (offers.isEmpty()) throw VaultException(noDeviceFound())
        var problem: VaultException? = null
        for (offer in offers) {
            try {
                return VaultSync.receiveVault(pairing, offer.address)
            } catch (exc: VaultException) {
                problem = exc
            }
        }
        throw problem ?: VaultException(noDeviceFound())
    }
}
