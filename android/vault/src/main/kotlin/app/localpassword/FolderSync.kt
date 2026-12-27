package app.localpassword

import java.io.File
import java.security.MessageDigest
import java.security.SecureRandom
import org.json.JSONArray
import org.json.JSONObject

/** Where this device syncs. Holds no passwords. */
data class SyncSettings(val folder: String = "", val device: String = "", val written: String = "")

/** One device's published state: its logins by name, and the ones removed recently. */
data class DeviceCopy(
    val device: String,
    val written: String,
    val entries: Map<String, StampedEntry>,
    val deleted: Map<RemovedLogin, Removal>,
    /** What kind of device wrote it ("android", "windows", ...; "" from older versions). */
    val kind: String = "",
    /** Devices removed with Manage devices: device ID to when it was removed. */
    val forgotten: Map<String, String> = emptyMap()
)

/** Another device whose copy a sync read: for Manage devices. */
data class PeerDevice(val device: String, val kind: String, val written: String)

/**
 * A merge's result. [conflicts] counts logins changed here that a change or removal elsewhere
 * replaced; [clamped] counts rows whose times were lowered to now + MAX_CLOCK_SKEW; [kept]
 * counts logins removed on one device and changed on another, so they were kept.
 */
data class SyncMerge(
    val items: List<SavedPassword>,
    val copy: DeviceCopy,
    val added: Int,
    val updated: Int,
    val removed: Int,
    val conflicts: Int = 0,
    val clamped: Int = 0,
    val kept: Int = 0
)

data class SyncOutcome(
    val items: List<SavedPassword>?,
    val settings: SyncSettings,
    val added: Int = 0,
    val updated: Int = 0,
    val removed: Int = 0,
    val devices: Int = 0,
    val otherPassphrase: Int = 0,
    val unreadable: Int = 0,
    val wrote: Boolean = false,
    val conflicts: Int = 0,
    val clamped: Int = 0,
    val kept: Int = 0,
    val peers: List<PeerDevice> = emptyList(),
    /** IDs of the devices whose files another passphrase sealed, for Manage devices. */
    val locked: List<String> = emptyList()
)

/** A new device's vault, made from the device copies in a sync folder. */
data class JoinResult(
    val opened: OpenVault,
    val items: List<SavedPassword>,
    val settings: SyncSettings,
    val devices: Int,
    val otherPassphrase: Int = 0
)

/** The shared folder: a plain directory in tests, a Storage Access Framework tree on Android. */
interface SyncStore {
    val available: Boolean

    /** File names directly in the folder. */
    fun names(): List<String>

    /** The file's bytes, or null when it is missing, unreadable, or larger than [limit]. */
    fun read(name: String, limit: Int): ByteArray?

    fun write(name: String, blob: ByteArray)

    fun delete(name: String)
}

class DirectorySyncStore(private val directory: File) : SyncStore {
    override val available: Boolean get() = directory.isDirectory

    override fun names(): List<String> = directory.list()?.toList().orEmpty()

    override fun read(name: String, limit: Int): ByteArray? {
        val file = File(directory, name)
        return try {
            if (!file.isFile || file.length() > limit) null else file.readBytes()
        } catch (_: java.io.IOException) {
            null
        }
    }

    override fun write(name: String, blob: ByteArray): Unit = synchronized(writing) {
        val temporary = File(directory, ".$name.tmp")
        temporary.outputStream().use { stream ->
            stream.write(blob)
            stream.fd.sync()
        }
        if (!temporary.renameTo(File(directory, name))) {
            temporary.delete()
            throw java.io.IOException("Could not replace $name")
        }
    }

    override fun delete(name: String) {
        File(directory, name).delete()
    }

    /**
     * Deletes every file here that [opened]'s key did not seal. For the private folder of Sync
     * over Wi-Fi, which only this app writes: such a file is from before a passphrase change, so
     * the old passphrase still opens it and this vault can no longer read it. Each device keeps
     * its own vault and sends its copy again once it uses the new passphrase. Returns false when
     * one could not be deleted.
     */
    fun deleteOtherKeys(opened: OpenVault): Boolean = synchronized(writing) {
        if (opened.recoveryWrap.isEmpty()) return true
        val files = directory.listFiles().orEmpty().filter { it.isFile }
        files.count { file ->
            when (startsLikeThisVault(file, opened)) {
                true -> false
                false -> !file.delete()
                null -> true
            }
        } == 0
    }

    /** Null when the file cannot be read. */
    private fun startsLikeThisVault(file: File, opened: OpenVault): Boolean? {
        val start = ByteArray(Vault.sealedPrefix(opened).size)
        return try {
            file.inputStream().use { stream ->
                var have = 0
                while (have < start.size) {
                    val got = stream.read(start, have, start.size - have)
                    if (got < 0) return false
                    have += got
                }
            }
            Vault.sealedWith(opened, start)
        } catch (_: java.io.IOException) {
            null
        }
    }

    private companion object {
        /** A file half written is not recognizable yet, so nothing is deleted meanwhile. */
        val writing = Any()
    }
}

/**
 * Keeps the vault in step on several devices through a folder a sync app shares.
 * Each device writes only its own file; the one it wrote last time is the base
 * of the merge, in which each field of a login takes its newest value on its own.
 * These are the same rules as folder_sync.py on the computer, checked against the
 * same cases in sync_vectors.json. [LoginMerge] has the merge itself.
 */
object FolderSync {
    const val FORMAT = "local-password-sync"
    const val VERSION = 1

    /** Written instead of 1 only when a copy has a login with a passkey and no password. */
    const val PASSKEY_VERSION = 2

    /** Written when a copy holds a login with only a website code (docs/WEBSITE_CODES.md). */
    const val CODE_VERSION = 3
    const val MAX_SYNC_FILE = 32 * 1024 * 1024
    const val DELETION_DAYS = 180L
    const val MAX_CLOCK_SKEW_MINUTES = 10L
    const val MAX_DELETIONS = 5000

    /** Devices removed with Manage devices, kept in each copy so every device drops them. */
    const val MAX_FORGOTTEN = 256
    val DEVICE_KINDS = setOf("windows", "mac", "linux", "android", "iphone", "ipad")
    private val DEVICE_ID = Regex("[0-9a-f]{16}")
    private val STAMP = Regex("\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z")
    private val FILE_PATTERN = Regex("^local-password-([0-9a-f]{16})[^/\\\\]*\\.lpsync$")
    private val random = SecureRandom()

    fun fileName(device: String): String = "local-password-$device.lpsync"

    fun isDeviceFile(name: String): Boolean = FILE_PATTERN.matches(name)

    /** The device ID in a device file's name. */
    private fun deviceOf(name: String): String = name.removePrefix("local-password-").take(16)

    /** True when another device has written its file to the folder, so a new phone can join it. */
    fun hasDeviceFiles(store: SyncStore): Boolean = store.available && store.names().any { isDeviceFile(it) }

    fun newDeviceId(): String = ByteArray(8).also { random.nextBytes(it) }.joinToString("") { "%02x".format(it) }

    /** After the vault is replaced on purpose, merge without treating missing names as deleted. */
    fun forgetBase(settings: SyncSettings): SyncSettings = settings.copy(written = "")

    /** The removed devices every copy lists, with this device's new removals; never this device. */
    fun forgottenDevices(
        base: DeviceCopy?,
        peers: List<DeviceCopy>,
        device: String,
        now: String,
        forget: Map<String, String> = emptyMap()
    ): Map<String, String> {
        val ceiling = LoginMerge.ceiling(now)
        val floor = LoginMerge.floor(now)
        val merged = mutableMapOf<String, String>()
        for (source in listOf(base?.forgotten.orEmpty()) + peers.map { it.forgotten } + listOf(forget)) {
            for ((other, stamp) in source) {
                val bounded = minOf(stamp, ceiling)
                if (other != device && bounded >= floor && bounded > merged[other].orEmpty()) merged[other] = bounded
            }
        }
        return merged.entries
            .sortedWith(compareByDescending<Map.Entry<String, String>> { it.value }.thenByDescending { it.key })
            .take(MAX_FORGOTTEN)
            .associate { it.key to it.value }
    }

    /** A copy written no later than its device was removed. A newer one brings the device back. */
    fun isForgotten(copy: DeviceCopy, forgotten: Map<String, String>): Boolean {
        val removed = forgotten[copy.device] ?: return false
        return copy.written <= removed
    }

    /**
     * Merge this device's list with the other devices' copies. Devices removed with Manage
     * devices ([forget], or listed in any copy) go into this device's copy; their copies are
     * still merged this once, so nothing only they held is lost.
     */
    fun merge(
        local: List<SavedPassword>,
        base: DeviceCopy?,
        peers: List<DeviceCopy>,
        device: String,
        now: String,
        kind: String = "",
        forget: Map<String, String> = emptyMap()
    ): SyncMerge = LoginMerge.merge(local, base, peers, device, now, kind, forgottenDevices(base, peers, device, now, forget))

    private fun versionFor(copy: DeviceCopy): Int = when (SignIn.fileLevel(copy.entries.values.map { it.entry })) {
        SignIn.CODE_ONLY -> CODE_VERSION
        SignIn.PASSKEY_ONLY -> PASSKEY_VERSION
        else -> VERSION
    }

    private fun putTimes(row: JSONObject, times: FieldTimes?) {
        if (times == null) return
        row.put("others", times.others)
        if (times.known.isEmpty()) return
        row.put("fields", JSONObject().also { fields -> times.known.toSortedMap().forEach { (name, time) -> fields.put(name, time) } })
    }

    /** The ids, unless they are only the one that the name and creation time give. */
    private fun putIds(row: JSONObject, name: String, created: String, ids: List<String>) {
        if (ids.any { it != LoginMerge.defaultId(name, created) }) row.put("ids", JSONArray(ids))
    }

    fun encode(copy: DeviceCopy): ByteArray {
        val entries = JSONArray()
        for ((entry, changed, times, ids) in copy.entries.values) {
            val row = JSONObject().put("changed", changed).put("entry", entry)
            putTimes(row, times)
            putIds(row, entry.getString("name"), entry.optString("created"), ids)
            entries.put(row)
        }
        val deleted = JSONArray()
        for ((login, removal) in copy.deleted) {
            val row = JSONObject().put("name", login.name).put("deleted", removal.time)
            if (login.created.isNotEmpty()) row.put("created", login.created)
            if (removal.renamed) row.put("renamed", true)
            putTimes(row, removal.seen)
            putIds(row, login.name, login.created, removal.ids)
            deleted.put(row)
        }
        val payload = JSONObject()
            .put("format", FORMAT)
            .put("version", versionFor(copy))
            .put("device", copy.device)
            .put("written", copy.written)
            .put("entries", entries)
            .put("deleted", deleted)
        // Optional fields, like the times and ids above: older versions ignore them.
        if (copy.kind.isNotEmpty()) payload.put("kind", copy.kind)
        if (copy.forgotten.isNotEmpty()) {
            val forgotten = JSONArray()
            for ((other, removed) in copy.forgotten) forgotten.put(JSONObject().put("device", other).put("forgotten", removed))
            payload.put("forgotten", forgotten)
        }
        return payload.toString().toByteArray(Charsets.UTF_8)
    }

    /** The times in a stored row; null in a row from 1.39.0 or earlier. */
    private fun timesOf(row: JSONObject): FieldTimes? {
        if (!row.has("others")) return null
        val damaged = VaultText.text("A synced copy is damaged.")
        val others = row.opt("others") as? String ?: throw VaultException(damaged)
        val fields = (if (row.has("fields")) row.opt("fields") else JSONObject()) as? JSONObject ?: throw VaultException(damaged)
        return FieldTimes(
            others,
            fields.keys().asSequence().associateWith { fields.opt(it) as? String ?: throw VaultException(damaged) }
        )
    }

    private fun idsOf(row: JSONObject): List<String> {
        if (!row.has("ids")) return emptyList()
        val damaged = VaultText.text("A synced copy is damaged.")
        val ids = row.opt("ids") as? JSONArray ?: throw VaultException(damaged)
        return LoginMerge.sortedIds((0 until ids.length()).map { ids.opt(it) as? String ?: throw VaultException(damaged) })
    }

    fun decode(raw: ByteArray): DeviceCopy {
        val damaged = VaultText.text("A synced copy is damaged.")
        val data = try {
            JSONObject(raw.toString(Charsets.UTF_8))
        } catch (_: Exception) {
            throw VaultException(damaged)
        }
        if (data.optString("format") != FORMAT) throw VaultException(damaged)
        if (data.opt("version") !in setOf<Any>(VERSION, PASSKEY_VERSION, CODE_VERSION)) {
            throw VaultException(VaultText.text("A synced copy was made by a newer version of Local Password. Update this device."))
        }
        val device = data.opt("device") as? String ?: throw VaultException(damaged)
        val written = data.opt("written") as? String ?: throw VaultException(damaged)
        val rows = data.opt("entries") as? JSONArray ?: throw VaultException(damaged)
        val gone = data.opt("deleted") as? JSONArray ?: throw VaultException(damaged)
        val entries = linkedMapOf<String, StampedEntry>()
        for (index in 0 until rows.length()) {
            val row = rows.opt(index) as? JSONObject ?: throw VaultException(damaged)
            val changed = row.opt("changed") as? String ?: throw VaultException(damaged)
            val entry = row.opt("entry") as? JSONObject ?: throw VaultException(damaged)
            val item = try {
                Vault.entryOf(entry)
            } catch (_: Exception) {
                throw VaultException(damaged)
            }
            val stored = StampedEntry(Vault.entryJson(item), changed, timesOf(row), idsOf(row))
            if (item.name !in entries) entries[item.name] = stored
        }
        val deleted = linkedMapOf<RemovedLogin, Removal>()
        for (index in 0 until gone.length()) {
            val row = gone.opt(index) as? JSONObject ?: throw VaultException(damaged)
            val name = row.opt("name") as? String ?: throw VaultException(damaged)
            val time = row.opt("deleted") as? String ?: throw VaultException(damaged)
            val created = (if (row.has("created")) row.opt("created") else "") as? String ?: throw VaultException(damaged)
            val login = RemovedLogin(name, created)
            val seen = timesOf(row)
            val ids = idsOf(row).ifEmpty { if (seen == null) emptyList() else listOf(LoginMerge.defaultId(name, created)) }
            deleted[login] = LoginMerge.newerRemoval(deleted[login], Removal(time, seen, ids, row.opt("renamed") == true))
        }
        val kind = (data.opt("kind") as? String)?.takeIf { it in DEVICE_KINDS }.orEmpty()
        val forgotten = mutableMapOf<String, String>()
        val removedRows = data.opt("forgotten") ?: JSONArray()
        if (removedRows !is JSONArray) throw VaultException(damaged)
        for (index in 0 until removedRows.length()) {
            val row = removedRows.opt(index) as? JSONObject ?: throw VaultException(damaged)
            val other = row.opt("device") as? String ?: throw VaultException(damaged)
            val removed = row.opt("forgotten") as? String ?: throw VaultException(damaged)
            if (DEVICE_ID.matches(other) && STAMP.matches(removed)) forgotten[other] = maxOf(forgotten[other].orEmpty(), removed)
        }
        return DeviceCopy(device, written, entries, deleted, kind, forgotten)
    }

    /**
     * Merge with every device's copy in [store], then publish this device's copy.
     * The returned items are null when nothing changed here. Copies sealed with
     * another passphrase are counted, not read.
     */
    fun sync(
        store: SyncStore,
        settings: SyncSettings,
        opened: OpenVault,
        local: List<SavedPassword>,
        now: String = Vault.utcNow(),
        forget: Map<String, String> = emptyMap(),
        kind: String = "android"
    ): SyncOutcome {
        if (opened.recoveryWrap.isEmpty()) {
            throw VaultException(VaultText.text("Unlock the vault and add a recovery key before syncing it."))
        }
        if (!store.available) {
            throw VaultException(
                VaultText.text("The sync folder is missing. Check that the sync app is running, or choose the folder again.")
            )
        }
        var device = settings.device.ifEmpty { newDeviceId() }
        var ownName = fileName(device)
        val names = store.names().sorted()
        val ownBlob = if (ownName in names) store.read(ownName, MAX_SYNC_FILE) else null
        var base: DeviceCopy? = null
        var collided = false
        if (ownBlob != null) {
            if (settings.written.isNotEmpty() && sha256(ownBlob) == settings.written) {
                base = try {
                    Vault.sameKeyBytes(ownBlob, opened)?.let { decode(it) }
                } catch (_: VaultException) {
                    null
                }
            } else {
                // Not the file this device last wrote: read it as a peer under a new name.
                collided = true
            }
        }
        val stale = if (collided) ownName else null
        var staleMerged = false
        if (collided) {
            device = newDeviceId()
            ownName = fileName(device)
        }

        val peers = mutableListOf<DeviceCopy>()
        val peerNames = mutableListOf<String>()
        val locked = mutableListOf<String>() // One for each file, so a device can be in it twice.
        var unreadable = 0
        for (name in names) {
            if (!isDeviceFile(name) || name == ownName) continue
            val blob = store.read(name, MAX_SYNC_FILE)
            if (blob == null) {
                unreadable++
                continue
            }
            val raw = try {
                Vault.sameKeyBytes(blob, opened)
            } catch (_: VaultException) {
                unreadable++
                continue
            }
            if (raw == null) {
                locked += deviceOf(name)
                continue
            }
            try {
                peers.add(decode(raw))
                peerNames.add(name)
            } catch (_: VaultException) {
                unreadable++
                continue
            }
            if (name == stale) staleMerged = true
        }

        val forgotten = forgottenDevices(base, peers, device, now, forget)
        val dropped = peerNames.filterIndexed { index, name -> name != stale && isForgotten(peers[index], forgotten) }
        val keptPeers = peers.filterNot { isForgotten(it, forgotten) }
        val result = merge(local, base, peers, device, now, kind, forget)
        val changedHere = result.added > 0 || result.updated > 0 || result.removed > 0
        val publish = base == null ||
            !encode(result.copy.copy(written = "")).contentEquals(encode(base.copy(written = "")))
        var written = if (collided) "" else settings.written
        if (publish) {
            val blob = Vault.sealBytes(opened, encode(result.copy))
            store.write(ownName, blob)
            written = sha256(blob)
        }
        for (name in (if (stale != null && staleMerged) listOf(stale) else emptyList()) + dropped) {
            try {
                store.delete(name)
            } catch (_: Exception) {
            }
        }
        return SyncOutcome(
            items = if (changedHere) result.items else null,
            settings = SyncSettings(settings.folder, device, written),
            added = result.added,
            updated = result.updated,
            removed = result.removed,
            devices = keptPeers.map { it.device }.toSet().size,
            otherPassphrase = locked.size,
            unreadable = unreadable,
            wrote = publish,
            conflicts = result.conflicts,
            clamped = result.clamped,
            kept = result.kept,
            peers = peerDevices(keptPeers),
            locked = locked.distinct()
        )
    }

    /** One row per device, with its newest copy (a sync app can leave conflicted copies). */
    fun peerDevices(peers: List<DeviceCopy>): List<PeerDevice> {
        val newest = mutableMapOf<String, DeviceCopy>()
        for (peer in peers) {
            val current = newest[peer.device]
            if (current == null || peer.written > current.written) newest[peer.device] = peer
        }
        return newest.values
            .sortedWith(compareByDescending<DeviceCopy> { it.written }.thenByDescending { it.device })
            .map { PeerDevice(it.device, it.kind, it.written) }
    }

    /**
     * Opens the vault the other devices share in [store] with its passphrase or recovery key,
     * for a device that has no vault yet. The first device copy that [secret] opens gives the
     * key, so this device uses the same passphrase and recovery key as the others; every copy
     * sealed with that key is merged into the items returned. Writes nothing: the caller saves
     * the vault and stores the settings, and the next sync publishes this device's copy.
     * Throws [VaultException] when no copy opens. folder_sync.join_folder does the same.
     */
    fun join(store: SyncStore, folder: String, secret: String, now: String = Vault.utcNow()): JoinResult {
        if (!store.available) {
            throw VaultException(
                VaultText.text("The sync folder is missing. Check that the sync app is running, or choose the folder again.")
            )
        }
        val names = store.names().sorted().filter { isDeviceFile(it) }
        var opened: OpenVault? = null
        for (name in names) {
            val blob = store.read(name, MAX_SYNC_FILE) ?: continue
            try {
                val (found, raw) = Vault.openSealed(secret, blob)
                decode(raw)
                opened = found
                break
            } catch (_: VaultException) {
                continue
            }
        }
        if (opened == null) {
            throw VaultException(
                if (names.isEmpty()) {
                    VaultText.text("No other device has synced to this folder yet.")
                } else {
                    VaultText.text("That passphrase or recovery key did not open the files in this folder.")
                }
            )
        }
        val peers = mutableListOf<DeviceCopy>()
        var otherPassphrase = 0
        for (name in names) {
            val blob = store.read(name, MAX_SYNC_FILE) ?: continue
            val raw = try {
                Vault.sameKeyBytes(blob, opened)
            } catch (_: VaultException) {
                continue
            }
            if (raw == null) {
                otherPassphrase++
                continue
            }
            try {
                peers.add(decode(raw))
            } catch (_: VaultException) {
                continue
            }
        }
        val device = newDeviceId()
        val result = merge(emptyList(), null, peers, device, now)
        return JoinResult(
            opened.copy(items = result.items),
            result.items,
            SyncSettings(folder, device, ""),
            peers.size,
            otherPassphrase
        )
    }

    /**
     * Seals this device's copy with the vault's new key, and returns the settings to store. For a
     * passphrase change: the old passphrase then no longer opens the copy, and the next sync still
     * knows what this device last published, so a login removed here before the change stays
     * removed. When it cannot be done the settings come back unchanged, and the next sync writes
     * the copy again from the vault. folder_sync.reseal_own_copy does the same.
     */
    fun resealOwnCopy(store: SyncStore, settings: SyncSettings, old: OpenVault, new: OpenVault): SyncSettings {
        if (settings.device.isEmpty() || settings.written.isEmpty()) return settings
        val name = fileName(settings.device)
        val blob = store.read(name, MAX_SYNC_FILE) ?: return settings
        if (sha256(blob) != settings.written) return settings
        return try {
            val raw = Vault.sameKeyBytes(blob, old) ?: return settings
            val sealed = Vault.sealBytes(new, raw)
            store.write(name, sealed)
            settings.copy(written = sha256(sealed))
        } catch (_: VaultException) {
            settings
        } catch (_: java.io.IOException) {
            settings
        }
    }

    /**
     * Deletes [device]'s files in the folder that this vault's key does not open. For Manage
     * devices: after a passphrase change, a device no longer in use leaves a file that the old
     * passphrase still opens. Returns false when one could not be deleted.
     */
    fun removeLockedFiles(store: SyncStore, device: String, opened: OpenVault): Boolean {
        val locked = store.names().filter { name ->
            isDeviceFile(name) && deviceOf(name) == device &&
                store.read(name, MAX_SYNC_FILE)?.let { !Vault.sealedWith(opened, it) } == true
        }
        for (name in locked) store.delete(name)
        val left = store.names()
        return locked.none { it in left }
    }

    /** Key material of a device copy that [secret] opens but this vault's key does not. */
    fun unlockOtherCopy(store: SyncStore, settings: SyncSettings, opened: OpenVault, secret: String): OpenVault? {
        for (name in store.names().sorted()) {
            if (!isDeviceFile(name) || name == fileName(settings.device)) continue
            val blob = store.read(name, MAX_SYNC_FILE) ?: continue
            val sameKey = try {
                Vault.sameKeyBytes(blob, opened)
            } catch (_: VaultException) {
                continue
            }
            if (sameKey != null) continue
            try {
                val (other, raw) = Vault.openSealed(secret, blob)
                decode(raw)
                return other
            } catch (_: VaultException) {
                continue
            }
        }
        return null
    }

    private fun sha256(blob: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(blob).joinToString("") { "%02x".format(it) }
}
