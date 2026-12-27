package app.localpassword

import java.io.File
import java.net.InetAddress
import java.nio.file.Files
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** Sync over Wi-Fi between devices on this computer, the same cases as tests/test_wifi_sync.py. */
class WifiSyncTest {
    private val recovery = "one two three four five six seven eight"
    private val shared = Vault.create("shared-passphrase", recovery, emptyList(), n = 1 shl 14).second
    private val loopback: InetAddress = InetAddress.getByName("127.0.0.1")
    private val running = mutableListOf<WifiSync>()
    private val folders = mutableListOf<File>()

    /** An in-memory stand-in for Bonjour: every member hears every other one. */
    private class Bus {
        val members = mutableListOf<Member>()

        inner class Member : WifiDiscovery {
            var found: ((WifiPeer) -> Unit)? = null
            var peer: WifiPeer? = null

            override fun start(port: Int, txt: Map<String, String>, found: (WifiPeer) -> Unit, lost: (String) -> Unit) {
                val me = WifiPeer(InetAddress.getByName("127.0.0.1"), port, unhex(txt.getValue("n")), unhex(txt.getValue("t")))
                synchronized(members) {
                    this.found = found
                    peer = me
                    for (other in members) {
                        other.peer?.let(found)
                        other.found?.invoke(me)
                    }
                    members += this
                }
            }

            override fun stop() {
                synchronized(members) { members -= this }
            }
        }

        private fun unhex(text: String) = ByteArray(text.length / 2) { text.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
    }

    private inner class Device(val name: String, var items: List<SavedPassword>, val opened: OpenVault = shared) {
        val folder: File = Files.createTempDirectory("wifi-$name").toFile().also { folders += it }
        var settings = SyncSettings(folder.path, FolderSync.newDeviceId(), "")
        val received = java.util.concurrent.LinkedBlockingQueue<Int>()

        fun merge(second: Int): SyncOutcome {
            val outcome = FolderSync.sync(
                DirectorySyncStore(folder),
                settings,
                opened,
                items,
                now = "2026-12-01T01:00:%02dZ".format(second)
            )
            settings = outcome.settings
            outcome.items?.let { items = it }
            return outcome
        }

        fun service(bus: Bus): WifiSync = WifiSync(folder, opened, settings.device, bus.Member(), { received.offer(it) }, loopback).also {
            running += it
        }
    }

    @AfterEach
    fun cleanUp() {
        running.forEach { it.stop() }
        folders.forEach { it.deleteRecursively() }
    }

    private fun waitFor(condition: () -> Boolean) {
        val deadline = System.currentTimeMillis() + 15_000
        while (!condition() && System.currentTimeMillis() < deadline) Thread.sleep(50)
    }

    private fun copies(device: Device) = device.folder.list().orEmpty().count { FolderSync.isDeviceFile(it) }

    @Test
    fun afterAPassphraseChangeNoCopyOpensWithTheOldOne() {
        val phone = Device("phone", listOf(SavedPassword("Bank", "bank-secret")))
        val laptop = Device("laptop", listOf(SavedPassword("Mail", "mail-secret")))
        phone.merge(1)
        laptop.merge(1)
        val theirs = FolderSync.fileName(laptop.settings.device)
        File(laptop.folder, theirs).copyTo(File(phone.folder, theirs))
        phone.merge(2)
        val store = DirectorySyncStore(phone.folder)
        assertTrue(store.deleteOtherKeys(shared))
        assertEquals(2, copies(phone), "copies this vault's key opens stay")

        File(phone.folder, ".$theirs.tmp").writeText("half a copy")
        val changed = Vault.create("changed-passphrase", recovery, phone.items, n = 1 shl 14).second
        val moved = FolderSync.resealOwnCopy(store, phone.settings, shared, changed)
        assertTrue(store.deleteOtherKeys(changed))
        val own = FolderSync.fileName(phone.settings.device)
        assertEquals(listOf(own), phone.folder.list()?.toList())
        assertThrows(VaultException::class.java) { Vault.openSealed("shared-passphrase", File(phone.folder, own).readBytes()) }

        // The next sync goes on from this phone's own copy, under the same name.
        val next = FolderSync.sync(store, moved, changed, phone.items, now = "2026-12-01T01:00:09Z")
        assertEquals(phone.settings.device, next.settings.device)
        assertFalse(next.wrote, "nothing changed, so the resealed copy stands")
    }

    @Test
    fun anExchangeStillRunningWhenSyncStopsSavesNothing() {
        val phone = Device("phone", emptyList())
        val laptop = Device("laptop", listOf(SavedPassword("Mail", "mail-secret")))
        laptop.merge(1)
        val device = laptop.settings.device
        val blob = File(laptop.folder, FolderSync.fileName(device)).readBytes()
        val service = phone.service(Bus())
        service.start()
        service.stop()
        assertFalse(service.store.take(device, blob))
        assertEquals(0, copies(phone))
        assertTrue(WifiCopyStore(phone.folder, shared, phone.settings.device).take(device, blob))
    }

    @Test
    fun twoDevicesSwapCopiesAndMerge() {
        val bus = Bus()
        val phone = Device("phone", listOf(SavedPassword("Bank", "bank-secret")))
        val laptop = Device("laptop", listOf(SavedPassword("Mail", "mail-secret")))
        phone.merge(1)
        laptop.merge(2)
        phone.service(bus).start()
        laptop.service(bus).start()
        waitFor { copies(phone) == 2 && copies(laptop) == 2 }
        assertEquals(2, copies(phone))
        assertEquals(2, copies(laptop))
        phone.merge(3)
        laptop.merge(4)
        assertEquals(listOf("Bank", "Mail"), phone.items.map { it.name }.sorted())
        assertEquals(listOf("Bank", "Mail"), laptop.items.map { it.name }.sorted())
        waitFor { running.all { it.status().devices == 1 } }
        assertTrue(running.all { it.status().devices == 1 && it.status().running })
    }

    @Test
    fun aDeviceRelaysAnotherDevicesCopy() {
        val bus = Bus()
        val first = Device("first", listOf(SavedPassword("Bank", "bank-secret")))
        val hub = Device("hub", emptyList())
        first.merge(1)
        hub.merge(2)
        first.service(bus).start()
        hub.service(bus).start()
        waitFor { copies(hub) == 2 }
        running.forEach { it.stop() }
        running.clear()
        val late = Device("late", emptyList())
        late.merge(3)
        val second = Bus()
        hub.service(second).start()
        late.service(second).start()
        waitFor { copies(late) == 3 }
        assertEquals(3, copies(late))
        late.merge(4)
        assertEquals(listOf("Bank"), late.items.map { it.name })
    }

    @Test
    fun anotherVaultIsIgnored() {
        val bus = Bus()
        val other = Vault.create("another-passphrase", recovery, emptyList(), n = 1 shl 14).second
        val mine = Device("mine", listOf(SavedPassword("Bank", "bank-secret")))
        val theirs = Device("theirs", listOf(SavedPassword("Mail", "mail-secret")), other)
        mine.merge(1)
        theirs.merge(2)
        mine.service(bus).start()
        theirs.service(bus).start()
        Thread.sleep(1_500)
        assertEquals(1, copies(mine))
        assertEquals(1, copies(theirs))
        assertTrue(running.all { it.status().devices == 0 })
    }

    @Test
    fun aStrangerWhoConnectsGetsNothing() {
        val mine = Device("mine", listOf(SavedPassword("Bank", "bank-secret")))
        mine.merge(1)
        val service = mine.service(Bus())
        service.start()
        val stranger = Vault.create("stranger-passphrase", recovery, emptyList(), n = 1 shl 14).second
        val strangerFolder = Files.createTempDirectory("stranger").toFile().also { folders += it }
        val store = WifiCopyStore(strangerFolder, stranger, FolderSync.newDeviceId())
        val socket = java.net.Socket(loopback, service.port)
        val failed = runCatching { WifiSession.run(socket, true, WifiSyncProtocol.syncKey(stranger), store) }.isFailure
        socket.close()
        assertTrue(failed)
        assertEquals(0, strangerFolder.list().orEmpty().size)
        assertEquals(0, service.status().devices)
    }

    @Test
    fun onlyLocalAddresses() {
        fun local(text: String, loop: Boolean = false) = WifiNetwork.isLocal(InetAddress.getByName(text), loop)
        for (address in listOf(
            "10.1.2.3",
            "172.16.0.1",
            "172.31.255.255",
            "192.168.1.20",
            "169.254.3.4",
            "fe80::1",
            "fd12::1",
            "::ffff:192.168.1.2"
        )) {
            assertTrue(local(address), address)
        }
        val internet = listOf("8.8.8.8", "172.32.0.1", "100.64.0.1", "1.1.1.1", "2001:4860::8888", "::ffff:8.8.8.8", "0.0.0.0")
        for (address in internet + listOf("127.0.0.1", "::1")) {
            assertFalse(local(address), address)
        }
        assertTrue(local("127.0.0.1", loop = true))
        assertTrue(local("::1", loop = true))
    }

    @Test
    fun stopWipesTheKey() {
        val mine = Device("mine", emptyList())
        mine.merge(1)
        val service = mine.service(Bus())
        service.start()
        service.stop()
        assertTrue(service.key.all { it == 0.toByte() })
        assertFalse(service.status().running)
    }
}
