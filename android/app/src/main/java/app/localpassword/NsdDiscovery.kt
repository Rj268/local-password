package app.localpassword

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import java.io.IOException
import java.net.Inet4Address
import java.net.InetAddress
import java.security.SecureRandom
import java.util.concurrent.ConcurrentHashMap

/**
 * Sync over Wi-Fi discovery through Android's own network service discovery
 * (Bonjour on the local network). Announces a random name with the beacon in its
 * TXT record, and hands [WifiSync] the other announcements it resolves. Nothing
 * here leaves the local network. Join over Wi-Fi uses its own [serviceType]; a start
 * with port 0 only listens and announces nothing.
 */
class NsdDiscovery(context: Context, private val serviceType: String = WifiSyncProtocol.SERVICE_TYPE) : WifiDiscovery {
    private val nsd: NsdManager? = context.applicationContext.getSystemService(NsdManager::class.java)
    private val names = ConcurrentHashMap<String, String>()
    private val waiting = ArrayDeque<NsdServiceInfo>()
    private var resolving = false
    private var registration: NsdManager.RegistrationListener? = null
    private var browsing: NsdManager.DiscoveryListener? = null

    @Volatile private var stopped = false

    @Volatile private var own = "lp-" + ByteArray(6).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }
    private var found: (WifiPeer) -> Unit = {}
    private var lost: (String) -> Unit = {}

    override fun start(port: Int, txt: Map<String, String>, found: (WifiPeer) -> Unit, lost: (String) -> Unit) {
        val manager = nsd ?: throw IOException()
        this.found = found
        this.lost = lost
        val info = NsdServiceInfo().apply {
            serviceName = own
            serviceType = this@NsdDiscovery.serviceType
            setPort(port)
            for ((key, value) in txt) setAttribute(key, value)
        }
        val registered = object : NsdManager.RegistrationListener {
            override fun onServiceRegistered(info: NsdServiceInfo) {
                own = info.serviceName
            }

            override fun onRegistrationFailed(info: NsdServiceInfo, error: Int) {}

            override fun onServiceUnregistered(info: NsdServiceInfo) {}

            override fun onUnregistrationFailed(info: NsdServiceInfo, error: Int) {}
        }
        val browser = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(info: NsdServiceInfo) {
                if (!stopped && info.serviceName != own) queue(info)
            }

            override fun onServiceLost(info: NsdServiceInfo) {
                names.remove(info.serviceName)?.let { this@NsdDiscovery.lost(it) }
            }

            override fun onDiscoveryStarted(serviceType: String) {}

            override fun onDiscoveryStopped(serviceType: String) {}

            override fun onStartDiscoveryFailed(serviceType: String, error: Int) {}

            override fun onStopDiscoveryFailed(serviceType: String, error: Int) {}
        }
        try {
            if (port != 0) {
                manager.registerService(info, NsdManager.PROTOCOL_DNS_SD, registered)
                registration = registered
            }
            manager.discoverServices(serviceType, NsdManager.PROTOCOL_DNS_SD, browser)
            browsing = browser
        } catch (exc: RuntimeException) {
            stop()
            throw IOException(exc)
        }
    }

    override fun stop() {
        stopped = true
        val manager = nsd ?: return
        registration?.let {
            try {
                manager.unregisterService(it)
            } catch (_: RuntimeException) {
            }
        }
        browsing?.let {
            try {
                manager.stopServiceDiscovery(it)
            } catch (_: RuntimeException) {
            }
        }
        registration = null
        browsing = null
        synchronized(waiting) { waiting.clear() }
    }

    // Older Android versions resolve one service at a time, so requests wait their turn.
    private fun queue(info: NsdServiceInfo) {
        synchronized(waiting) {
            waiting.addLast(info)
            if (resolving) return
            resolving = true
        }
        next()
    }

    private fun next() {
        val info = synchronized(waiting) {
            val head = waiting.removeFirstOrNull()
            if (head == null || stopped) {
                resolving = false
                return
            }
            head
        }
        val manager = nsd ?: return
        val listener = object : NsdManager.ResolveListener {
            override fun onServiceResolved(resolved: NsdServiceInfo) {
                announce(resolved)
                next()
            }

            override fun onResolveFailed(info: NsdServiceInfo, error: Int) {
                next()
            }
        }
        try {
            @Suppress("DEPRECATION")
            manager.resolveService(info, listener)
        } catch (_: RuntimeException) {
            next()
        }
    }

    private fun announce(info: NsdServiceInfo) {
        if (stopped) return
        val nonce = field(info, "n", WifiSyncProtocol.BEACON_NONCE_BYTES) ?: return
        val tag = field(info, "t", WifiSyncProtocol.BEACON_TAG_BYTES) ?: return
        val address = address(info) ?: return
        val peer = WifiPeer(address, info.port, nonce, tag)
        names[info.serviceName] = peer.name
        found(peer)
    }

    private fun address(info: NsdServiceInfo): InetAddress? {
        val all = if (android.os.Build.VERSION.SDK_INT >= 34) {
            info.hostAddresses
        } else {
            @Suppress("DEPRECATION")
            listOfNotNull(info.host)
        }
        // The listener is on this phone's IPv4 address, so peers are reached the same way.
        return all.firstOrNull { it is Inet4Address && WifiNetwork.isLocal(it) }
    }

    private fun field(info: NsdServiceInfo, key: String, size: Int): ByteArray? {
        val text = info.attributes[key]?.toString(Charsets.US_ASCII) ?: return null
        if (text.length != size * 2 || !text.all { it in '0'..'9' || it in 'a'..'f' }) return null
        return ByteArray(size) { text.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
    }
}
