package app.localpassword

import java.io.File
import org.json.JSONArray
import org.json.JSONObject
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import org.junit.jupiter.api.io.TempDir

class FolderSyncTest {
    @TempDir
    lateinit var folder: File

    private val vectors = JSONObject(javaClass.getResourceAsStream("/sync_vectors.json")!!.reader().readText())

    private fun copyOf(data: JSONObject): DeviceCopy {
        val raw = JSONObject(data.toString()).put("format", FolderSync.FORMAT).put("version", FolderSync.VERSION)
        return FolderSync.decode(raw.toString().toByteArray())
    }

    private fun items(array: JSONArray): List<SavedPassword> = (0 until array.length()).map { Vault.entryOf(array.getJSONObject(it)) }

    private fun canonical(value: Any?): String = when (value) {
        is JSONObject -> value.keys().asSequence().sorted().joinToString(",", "{", "}") {
            JSONObject.quote(it) + ":" +
                canonical(value.opt(it))
        }

        is JSONArray -> (0 until value.length()).joinToString(",", "[", "]") { canonical(value.opt(it)) }

        is String -> JSONObject.quote(value)

        else -> value.toString()
    }

    @Test
    fun mergeMatchesTheSharedVectors() {
        val cases = vectors.getJSONArray("cases")
        assertTrue(cases.length() >= 10)
        for (index in 0 until cases.length()) {
            val case = cases.getJSONObject(index)
            val name = case.getString("name")
            val base = case.optJSONObject("base")?.let { copyOf(it) }
            val peers = case.getJSONArray("peers").let { array -> (0 until array.length()).map { copyOf(array.getJSONObject(it)) } }
            val forget = case.optJSONObject("forget")?.let { obj -> obj.keys().asSequence().associateWith { obj.getString(it) } }.orEmpty()
            val result = FolderSync.merge(
                items(case.getJSONArray("local")),
                base,
                peers,
                case.getString("device"),
                case.getString("now"),
                forget = forget
            )
            val expect = case.getJSONObject("expect")
            val actualItems = JSONArray().also { array -> result.items.forEach { array.put(Vault.entryJson(it)) } }
            assertEquals(canonical(expect.getJSONArray("items")), canonical(actualItems), name)
            val stamps = JSONObject().also { obj -> result.copy.entries.forEach { (key, value) -> obj.put(key, value.second) } }
            assertEquals(canonical(expect.getJSONObject("stamps")), canonical(stamps), name)
            assertEquals(canonical(expect.getJSONObject("deleted")), canonical(JSONObject(result.copy.deleted)), name)
            assertEquals(
                listOf(expect.getInt("added"), expect.getInt("updated"), expect.getInt("removed")),
                listOf(result.added, result.updated, result.removed),
                name
            )
            assertEquals(
                expect.getInt("conflicts") to expect.getInt("clamped"),
                result.conflicts to result.clamped,
                name
            )
            assertEquals(canonical(expect.getJSONObject("forgotten")), canonical(JSONObject(result.copy.forgotten)), name)
        }
    }

    @Test
    fun aRemovedDeviceIsDeletedEverywhereAndItsLoginsStay() {
        val key = opened()
        val computer = Device(listOf(SavedPassword(name = "Email", password = "one", modified = stamp(1))), "a".repeat(16), key)
        val oldPhone =
            Device(listOf(SavedPassword(name = "Only on the old phone", password = "x", modified = stamp(2))), "c".repeat(16), key)
        val newPhone = Device(emptyList(), "d".repeat(16), key)
        computer.sync(1)
        oldPhone.sync(3)
        newPhone.sync(4)
        assertEquals(2, computer.sync(5).devices)
        assertEquals("android", computer.last!!.peers.first().kind)

        val outcome = FolderSync.sync(
            DirectorySyncStore(folder),
            computer.settings,
            key,
            computer.items,
            stamp(6),
            forget = mapOf("c".repeat(16) to stamp(6))
        )
        computer.settings = outcome.settings
        outcome.items?.let { computer.items = it }
        assertFalse(File(folder, FolderSync.fileName("c".repeat(16))).exists())
        assertEquals(listOf("d".repeat(16)), outcome.peers.map { it.device })
        assertEquals(1, outcome.devices)
        assertNotNull(computer.entry("Only on the old phone"))
        assertEquals(1, newPhone.sync(7).devices)

        // Still in use: its next change brings it back.
        oldPhone.items = oldPhone.items + SavedPassword(name = "New", password = "y", modified = stamp(8))
        oldPhone.sync(9)
        assertEquals(2, computer.sync(10).devices)
    }

    @Test
    fun copiesRoundTripKindAndRemovalsAndIgnoreUnknownKinds() {
        val copy = DeviceCopy("a".repeat(16), stamp(1), emptyMap(), emptyMap(), "iphone", mapOf("c".repeat(16) to stamp(1)))
        val back = FolderSync.decode(FolderSync.encode(copy))
        assertEquals("iphone", back.kind)
        assertEquals(copy.forgotten, back.forgotten)
        assertEquals("", FolderSync.decode(FolderSync.encode(copy.copy(kind = "toaster"))).kind)
        assertFalse(String(FolderSync.encode(copy.copy(kind = "", forgotten = emptyMap()))).contains("forgotten"))
    }

    @Test
    fun opensAndMergesACopyWrittenByTheComputer() {
        val blob = javaClass.getResourceAsStream("/computer.lpsync")!!.readBytes()
        val (opened, raw) = Vault.openSealed("correct horse battery", blob)
        val copy = FolderSync.decode(raw)
        assertEquals("c0ffee00c0ffee00", copy.device)
        assertEquals(listOf("Email", "Router"), copy.entries.keys.toList())
        assertEquals(mapOf("Old site" to "2026-11-25T09:00:00Z"), copy.deleted)
        assertEquals("2026-11-20T10:00:00Z", copy.entries["Email"]!!.second)
        assertTrue(Vault.sameKeyBytes(blob, opened)!!.contentEquals(raw))
        assertNotNull(Vault.openSealed("ONE two three four five six seven eight", blob))

        File(folder, "local-password-c0ffee00c0ffee00.lpsync").writeBytes(blob)
        val local = listOf(SavedPassword(name = "Old site", password = "x", modified = "2026-11-01T00:00:00Z"))
        val outcome = FolderSync.sync(
            DirectorySyncStore(folder),
            SyncSettings(device = "a".repeat(16)),
            opened,
            local,
            "2026-11-30T13:00:00Z"
        )
        val merged = outcome.items!!
        assertEquals(listOf("Email", "Router"), merged.map { it.name })
        assertEquals("router-\u00e9-secret", merged[1].password)
        assertEquals("JBSWY3DPEHPK3PXP", merged[1].extras["totp"])
        assertEquals("mail-secret-1", merged[0].history.single().password)
        assertEquals(1, outcome.devices)
        assertTrue(File(folder, FolderSync.fileName("a".repeat(16))).isFile)
    }

    private inner class Device(var items: List<SavedPassword>, device: String, val opened: OpenVault) {
        var settings = SyncSettings(device = device)
        var last: SyncOutcome? = null

        fun sync(second: Int): SyncOutcome {
            val outcome = FolderSync.sync(DirectorySyncStore(folder), settings, opened, items, stamp(second))
            settings = outcome.settings
            outcome.items?.let { items = it }
            last = outcome
            return outcome
        }

        fun entry(name: String) = items.firstOrNull { it.name == name }
    }

    private fun stamp(second: Int): String = "2026-12-01T00:%02d:%02dZ".format(second / 60, second % 60)

    private fun opened(passphrase: String = "shared passphrase"): OpenVault =
        Vault.create(passphrase, "one two three four five six seven eight", emptyList()).second

    @Test
    fun twoDevicesExchangeAddsEditsAndDeletions() {
        val key = opened()
        val start = listOf(
            SavedPassword(name = "Email", password = "one", modified = stamp(1)),
            SavedPassword(name = "Bank", password = "bank", modified = stamp(1))
        )
        val a = Device(start, "a".repeat(16), key)
        val b = Device(start, "b".repeat(16), key)
        a.sync(10)
        b.sync(11)

        a.items = a.items + SavedPassword(name = "Shop", password = "shop", modified = stamp(20))
        a.sync(21)
        assertEquals(1, b.sync(22).added)
        assertEquals("shop", b.entry("Shop")!!.password)

        b.items = b.items.map { if (it.name == "Email") it.copy(password = "two", modified = stamp(30)) else it }
        b.sync(31)
        a.sync(32)
        assertEquals("two", a.entry("Email")!!.password)
        assertEquals("one", a.entry("Email")!!.history.first().password)

        a.items = a.items.filter { it.name != "Bank" }
        a.sync(40)
        assertEquals(1, b.sync(41).removed)
        assertNull(b.entry("Bank"))

        assertFalse(a.sync(50).wrote)
        assertFalse(b.sync(51).wrote)
        assertEquals(
            a.items.map {
                it.name to it.password
            }.sortedBy { it.first },
            b.items.map { it.name to it.password }.sortedBy { it.first }
        )
    }

    @Test
    fun copiesWithAnotherPassphraseOrHalfCopiedAreSkipped() {
        val key = opened()
        val other = opened("another passphrase")
        Device(listOf(SavedPassword(name = "Secret", password = "x")), "d".repeat(16), other).sync(1)
        val half = Device(listOf(SavedPassword(name = "Shop", password = "s")), "e".repeat(16), key)
        half.sync(2)
        val file = File(folder, FolderSync.fileName("e".repeat(16)))
        val whole = file.readBytes()
        file.writeBytes(whole.copyOf(whole.size / 2))

        val a = Device(emptyList(), "a".repeat(16), key)
        val outcome = a.sync(10)
        assertEquals(1, outcome.otherPassphrase)
        assertEquals(1, outcome.unreadable)
        assertNull(a.entry("Secret"))
        assertNull(a.entry("Shop"))

        file.writeBytes(whole)
        a.sync(11)
        assertEquals("s", a.entry("Shop")!!.password)

        val found = FolderSync.unlockOtherCopy(DirectorySyncStore(folder), a.settings, key, "another passphrase")
        assertTrue(found!!.dek.contentEquals(other.dek))
        assertNull(FolderSync.unlockOtherCopy(DirectorySyncStore(folder), a.settings, key, "wrong passphrase"))
    }

    @Test
    fun aReplacedVaultMergesAndASharedDeviceNameSplits() {
        val key = opened()
        val start = listOf(SavedPassword(name = "Email", password = "one"), SavedPassword(name = "Bank", password = "b"))
        val a = Device(start, "a".repeat(16), key)
        val b = Device(start, "b".repeat(16), key)
        a.sync(1)
        b.sync(2)

        a.items = listOf(a.entry("Email")!!)
        a.settings = FolderSync.forgetBase(a.settings)
        val outcome = a.sync(3)
        assertEquals(0, outcome.removed)
        assertEquals(setOf("Email", "Bank"), a.items.map { it.name }.toSet())
        assertNotEquals("a".repeat(16), a.settings.device)
        assertFalse(File(folder, FolderSync.fileName("a".repeat(16))).exists())
        assertEquals(2, folder.list()!!.count { FolderSync.isDeviceFile(it) })
    }

    @Test
    fun aPhoneWithNoVaultJoinsTheOtherDevices() {
        val key = opened()
        val a = Device(listOf(SavedPassword(name = "Email", password = "e", modified = stamp(1))), "a".repeat(16), key)
        val b = Device(listOf(SavedPassword(name = "Bank", password = "b", modified = stamp(2))), "b".repeat(16), key)
        a.sync(1)
        b.sync(2)
        a.sync(3)
        Device(listOf(SavedPassword(name = "Secret", password = "x")), "d".repeat(16), opened("another passphrase")).sync(4)
        File(folder, FolderSync.fileName("e".repeat(16))).writeBytes("LPV2".toByteArray() + ByteArray(40))

        val empty = File(folder, "empty").apply { mkdir() }
        assertFalse(FolderSync.hasDeviceFiles(DirectorySyncStore(empty)))
        assertFalse(FolderSync.hasDeviceFiles(DirectorySyncStore(File(folder, "missing"))))
        assertTrue(FolderSync.hasDeviceFiles(DirectorySyncStore(folder)))
        val none = assertThrows<VaultException> { FolderSync.join(DirectorySyncStore(empty), "tree", "shared passphrase") }
        assertTrue(none.message!!.contains("No other device has synced"))
        val wrong = assertThrows<VaultException> { FolderSync.join(DirectorySyncStore(folder), "tree", "wrong passphrase") }
        assertTrue(wrong.message!!.contains("did not open the files"))

        for (secret in listOf("shared passphrase", "  ONE two three four five six seven EIGHT ")) {
            val joined = FolderSync.join(DirectorySyncStore(folder), "tree", secret, stamp(10))
            assertTrue(joined.opened.dek.contentEquals(key.dek))
            assertTrue(joined.opened.passphraseWrap.contentEquals(key.passphraseWrap))
            assertEquals(listOf("Bank", "Email"), joined.items.map { it.name }.sorted())
            assertEquals(2, joined.devices)
            // The other passphrase's file, and the damaged one, whose header matches no key here (as in sync).
            assertEquals(2, joined.otherPassphrase)
            assertEquals("tree", joined.settings.folder)
            assertEquals("", joined.settings.written)
            assertTrue(Regex("[0-9a-f]{16}").matches(joined.settings.device))
        }

        val joined = FolderSync.join(DirectorySyncStore(folder), "tree", "shared passphrase", stamp(10))
        val shop = SavedPassword(name = "Shop", password = "s", modified = stamp(11))
        val c = Device(joined.items + shop, joined.settings.device, joined.opened)
        assertEquals(0, c.sync(11).removed)
        a.sync(12)
        assertEquals(listOf("Bank", "Email", "Shop"), a.items.map { it.name }.sorted())
    }

    @Test
    fun refusesWithoutARecoveryKeyOrFolderAndRejectsNewerCopies() {
        val missing = DirectorySyncStore(File(folder, "gone"))
        assertThrows<VaultException> { FolderSync.sync(missing, SyncSettings(), opened(), emptyList()) }
        val raw = String(
            FolderSync.encode(DeviceCopy("f".repeat(16), stamp(1), emptyMap(), emptyMap()))
        ).replace("\"version\":1", "\"version\":4")
        val error = assertThrows<VaultException> { FolderSync.decode(raw.toByteArray()) }
        assertTrue(error.message!!.contains("newer version"))
        assertTrue(FolderSync.isDeviceFile("local-password-0123456789abcdef.sync-conflict-20261201-120000-ABC.lpsync"))
        assertFalse(FolderSync.isDeviceFile("local-password-0123.lpsync"))
        assertFalse(FolderSync.isDeviceFile(".local-password-0123456789abcdef.lpsync.tmp"))
    }
}
