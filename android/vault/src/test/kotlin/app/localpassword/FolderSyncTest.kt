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

    private fun copyOf(data: JSONObject): DeviceCopy {
        val raw = JSONObject(data.toString()).put("format", FolderSync.FORMAT).put("version", FolderSync.CODE_VERSION)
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

    private fun checkVectors(file: String, atLeast: Int) {
        val cases = JSONObject(javaClass.getResourceAsStream("/$file")!!.reader().readText()).getJSONArray("cases")
        assertTrue(cases.length() >= atLeast)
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
            val written = JSONObject(FolderSync.encode(result.copy).toString(Charsets.UTF_8))
            val rows = expect.getJSONArray("entries")
            assertEquals(canonical(rows), canonical(written.getJSONArray("entries")), name)
            assertEquals(canonical(expect.getJSONArray("deleted")), canonical(written.getJSONArray("deleted")), name)
            assertEquals(
                (0 until rows.length()).map { canonical(rows.getJSONObject(it).getJSONObject("entry")) },
                result.items.map { canonical(Vault.entryJson(it)) },
                name
            )
            val counts = mapOf(
                "added" to result.added,
                "updated" to result.updated,
                "removed" to result.removed,
                "conflicts" to result.conflicts,
                "clamped" to result.clamped,
                "kept" to result.kept
            )
            assertEquals(counts.mapValues { expect.getInt(it.key) }, counts, name)
            assertEquals(canonical(expect.getJSONObject("forgotten")), canonical(JSONObject(result.copy.forgotten)), name)
        }
    }

    @Test
    fun mergeMatchesTheSharedVectors() = checkVectors("sync_vectors.json", 50)

    @Test
    fun mergeMatchesTheRandomVectors() = checkVectors("sync_random_vectors.json", 40)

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
        assertEquals(mapOf(RemovedLogin("Old site") to Removal("2026-11-25T09:00:00Z")), copy.deleted)
        assertEquals("2026-11-20T10:00:00Z", copy.entries["Email"]!!.changed)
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

    private inner class Device(var items: List<SavedPassword>, device: String, var opened: OpenVault, val shared: File = folder) {
        var settings = SyncSettings(device = device)
        var last: SyncOutcome? = null

        fun sync(second: Int): SyncOutcome {
            val outcome = FolderSync.sync(DirectorySyncStore(shared), settings, opened, items, stamp(second))
            settings = outcome.settings
            outcome.items?.let { items = it }
            last = outcome
            return outcome
        }

        fun entry(name: String) = items.firstOrNull { it.name == name }

        /** Like the app's screens: an edit moves modified, and a new password puts the old one in the history. */
        fun edit(name: String, second: Int, change: (SavedPassword) -> SavedPassword) {
            items = items.map { item ->
                if (item.name != name) return@map item
                val next = change(item).copy(modified = stamp(second))
                if (next.password == item.password) {
                    next
                } else {
                    next.copy(history = (listOf(PasswordRevision(item.password, stamp(second))) + item.history).take(5))
                }
            }
        }

        fun remove(name: String): SavedPassword = entry(name)!!.also { gone -> items = items - gone }

        /** What the app does with this device's copy when its passphrase changes. */
        fun changeKey(new: OpenVault) {
            settings = FolderSync.resealOwnCopy(DirectorySyncStore(shared), settings, opened, new)
            opened = new
        }
    }

    /** Enough syncs for every change to reach every device. */
    private fun settle(second: Int, vararg devices: Device) {
        for (round in 0 until 3) for ((index, device) in devices.withIndex()) device.sync(second + round * devices.size + index)
    }

    private fun login(name: String, password: String, second: Int = 0, username: String = "") =
        SavedPassword(name = name, password = password, username = username, created = stamp(second), modified = stamp(second))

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

    /** The password changed on one device, and then something else on one that had not synced yet. */
    @Test
    fun anotherChangeNeverBringsAnOldPasswordBack() {
        val key = opened()
        val used = JSONObject().put("credential_id", "YQ").put("rp_id", "bank.example").put("algorithm", -7).put("private_key", "eA")
        fun passkeys(lastUsed: String?) =
            mapOf("passkeys" to JSONArray().put(JSONObject(used.toString()).also { if (lastUsed != null) it.put("last_used", lastUsed) }))
        val changes = mapOf<String, Device.() -> Unit>(
            "a star" to { items = items.map { it.copy(favorite = true) } },
            "the archive" to { items = items.map { it.copy(archived = true) } },
            "a note" to { edit("Bank", 40) { it.copy(notes = "n") } },
            "a website code" to { edit("Bank", 40) { it.copy(extras = it.extras + (Totp.KEY to "JBSWY3DPEHPK3PXP")) } },
            "a new name" to { edit("Bank", 40) { it.copy(name = "Credit union") } },
            "a passkey sign-in" to { items = items.map { it.copy(extras = passkeys(stamp(40))) } }
        )
        for ((what, change) in changes) {
            val shared = File(folder, what).apply { mkdir() }
            val start = listOf(login("Bank", "bank-one", username = "me").copy(extras = passkeys(null)))
            val here = Device(start, "a".repeat(16), key, shared)
            val there = Device(start, "b".repeat(16), key, shared)
            settle(10, here, there)
            there.edit("Bank", 30) { it.copy(password = "bank-two") }
            there.sync(31)
            here.change()
            val changed = Vault.entryJson(here.items.single())
            settle(50, here, there)
            for (device in listOf(here, there)) {
                val item = device.items.single()
                assertEquals("bank-two", item.password, what)
                assertEquals(listOf("bank-one"), item.history.map { it.password }, what)
                val entry = Vault.entryJson(item)
                for (field in listOf("name", "favorite", "archived", "notes", Totp.KEY, "passkeys")) {
                    assertEquals(canonical(changed.opt(field)), canonical(entry.opt(field)), "$what: $field")
                }
            }
        }
    }

    @Test
    fun aDeletionDoesNotTakeAnUnseenPasswordAlong() {
        val key = opened()
        val start = listOf(login("Email", "email-one"), login("Bank", "bank-one"))
        val a = Device(start, "a".repeat(16), key)
        val b = Device(start, "b".repeat(16), key)
        settle(10, a, b)
        b.edit("Bank", 30) { it.copy(password = "bank-two") }
        b.sync(31)
        a.remove("Bank")
        assertEquals(1, a.sync(40).kept)
        settle(50, a, b)
        for (device in listOf(a, b)) assertEquals("bank-two", device.entry("Bank")!!.password)
        // Removed again, now that this device has the new password.
        val gone = a.remove("Bank")
        assertEquals(0, a.sync(60).kept)
        settle(70, a, b)
        for (device in listOf(a, b)) assertEquals(listOf("Email"), device.items.map { it.name })
        // Undo after the removal has synced.
        a.items = a.items + gone
        assertEquals(0, a.sync(80).removed)
        settle(90, a, b)
        for (device in listOf(a, b)) assertEquals(setOf("Email", "Bank"), device.items.map { it.name }.toSet())
    }

    @Test
    fun renamesAndTwoAccountsUnderOneNameLoseNothing() {
        val key = opened()
        val start = listOf(login("Bank", "bank-one"))
        val a = Device(start, "a".repeat(16), key)
        val b = Device(start, "b".repeat(16), key)
        settle(10, a, b)
        a.edit("Bank", 20) { it.copy(name = "Credit union") }
        b.edit("Bank", 25) { it.copy(name = "My bank") }
        a.items = a.items + login("Shop", "for-ann", 20, "ann")
        b.items = b.items + login("Shop", "for-bob", 25, "bob")
        a.sync(30)
        settle(40, a, b)
        for (device in listOf(a, b)) {
            assertEquals(
                mapOf("My bank" to "bank-one", "Shop" to "for-ann", "Shop (2)" to "for-bob"),
                device.items.associate { it.name to it.password }
            )
        }
    }

    @Test
    fun aCopyWithMalformedTimesIsDamaged() {
        val copy = FolderSync.merge(listOf(login("Email", "email-one")), null, emptyList(), "e".repeat(16), stamp(1)).copy
        val removed = JSONObject().put("name", "Bank").put("deleted", stamp(1)).put("created", stamp(0)).put("others", stamp(0))
        val good = JSONObject(FolderSync.encode(copy).toString(Charsets.UTF_8)).put("deleted", JSONArray().put(removed))
        val back = FolderSync.decode(good.toString().toByteArray())
        assertEquals(copy.entries.getValue("Email").times, back.entries.getValue("Email").times)
        assertEquals(listOf("${stamp(0)} Bank"), back.deleted.getValue(RemovedLogin("Bank", stamp(0))).ids)
        val broken = listOf(
            Triple("entries", "others", 5),
            Triple("entries", "fields", JSONArray()),
            Triple("entries", "fields", JSONObject().put("url", 5)),
            Triple("entries", "ids", "x"),
            Triple("entries", "ids", JSONArray().put(5)),
            Triple("deleted", "created", 5),
            Triple("deleted", "others", JSONObject.NULL),
            Triple("deleted", "ids", JSONObject())
        )
        for ((part, name, value) in broken) {
            val bad = JSONObject(good.toString())
            bad.getJSONArray(part).getJSONObject(0).put(name, value)
            val error = assertThrows<VaultException>("$part $name $value") { FolderSync.decode(bad.toString().toByteArray()) }
            assertTrue(error.message!!.contains("damaged"))
        }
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
    fun aLoginRemovedBeforeAPassphraseChangeStaysRemoved() {
        val old = opened()
        val start = listOf(login("Email", "email-one"), login("Bank", "bank-one"))
        val a = Device(start, "a".repeat(16), old)
        val b = Device(start, "b".repeat(16), old)
        settle(10, a, b)
        a.remove("Bank")
        a.sync(20)
        // b has not synced since. a changes its passphrase, and b takes the new one over.
        val changed = opened("changed passphrase")
        a.changeKey(changed)
        assertNull(Vault.sameKeyBytes(File(folder, FolderSync.fileName("a".repeat(16))).readBytes(), old))
        assertEquals(1, a.sync(30).otherPassphrase)
        b.changeKey(FolderSync.unlockOtherCopy(DirectorySyncStore(folder), b.settings, old, "changed passphrase")!!)
        settle(40, a, b)
        for (device in listOf(a, b)) assertEquals(listOf("Email"), device.items.map { it.name })
        assertEquals(listOf("a".repeat(16), "b".repeat(16)), listOf(a, b).map { it.settings.device })
        assertEquals(0, a.last!!.otherPassphrase)
    }

    @Test
    fun aCopyThatIsNotThisDevicesLastOneIsNotSealedAgain() {
        val old = opened()
        val a = Device(listOf(login("Email", "email-one")), "a".repeat(16), old)
        a.sync(1)
        val file = File(folder, FolderSync.fileName("a".repeat(16)))
        val before = file.readBytes()
        val store = DirectorySyncStore(folder)
        val changed = opened("changed passphrase")
        for (settings in listOf(a.settings.copy(written = ""), a.settings.copy(written = "0".repeat(64)), a.settings.copy(device = ""))) {
            assertEquals(settings, FolderSync.resealOwnCopy(store, settings, old, changed))
        }
        assertEquals(a.settings, FolderSync.resealOwnCopy(store, a.settings, changed, changed), "sealed with another key")
        assertTrue(before.contentEquals(file.readBytes()))
    }

    @Test
    fun aFileOnlyTheOldPassphraseOpensIsListedAndCanBeRemoved() {
        val old = opened()
        val changed = opened("changed passphrase")
        Device(listOf(login("Lost", "x")), "d".repeat(16), old).sync(1)
        val conflicted = File(folder, "local-password-${"d".repeat(16)}.sync-conflict-1.lpsync")
        File(folder, FolderSync.fileName("d".repeat(16))).copyTo(conflicted)
        val a = Device(listOf(login("Email", "email-one")), "a".repeat(16), changed)
        val b = Device(listOf(login("Email", "email-one")), "b".repeat(16), changed)
        settle(10, a, b)
        assertEquals(2, a.last!!.otherPassphrase)
        assertEquals(listOf("d".repeat(16)), a.last!!.locked)

        val store = DirectorySyncStore(folder)
        assertTrue(FolderSync.removeLockedFiles(store, "b".repeat(16), changed), "a file this vault opens is never removed")
        assertTrue(FolderSync.removeLockedFiles(store, "d".repeat(16), changed))
        assertEquals(setOf("a", "b").map { FolderSync.fileName(it.repeat(16)) }.toSet(), store.names().toSet())
        a.sync(20)
        assertEquals(emptyList<String>(), a.last!!.locked)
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
