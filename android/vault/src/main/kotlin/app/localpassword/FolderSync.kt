package app.localpassword

import java.io.File
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Instant
import java.time.temporal.ChronoUnit
import org.json.JSONArray
import org.json.JSONObject

/** Where this device syncs. Holds no passwords. */
data class SyncSettings(val folder: String = "", val device: String = "", val written: String = "")

/** One device's published state: name to (entry JSON, stamp), and deletions. */
data class DeviceCopy(
    val device: String,
    val written: String,
    val entries: Map<String, Pair<JSONObject, String>>,
    val deleted: Map<String, String>,
    /** What kind of device wrote it ("android", "windows", ...; "" from older versions). */
    val kind: String = "",
    /** Devices removed with Manage devices: device ID to when it was removed. */
    val forgotten: Map<String, String> = emptyMap()
)

/** Another device whose copy a sync read: for Manage devices. */
data class PeerDevice(val device: String, val kind: String, val written: String)

/**
 * A merge's result. [conflicts] counts names edited here since the last sync that a newer
 * edit or deletion elsewhere replaced; [clamped] counts stamps lowered to now + MAX_CLOCK_SKEW.
 */
data class SyncMerge(
    val items: List<SavedPassword>,
    val copy: DeviceCopy,
    val added: Int,
    val updated: Int,
    val removed: Int,
    val conflicts: Int = 0,
    val clamped: Int = 0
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
    val peers: List<PeerDevice> = emptyList()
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

    override fun write(name: String, blob: ByteArray) {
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
}

/**
 * Keeps the vault in step on several devices through a folder a sync app shares.
 * Each device writes only its own file; the one it wrote last time is the base
 * of a three-way merge. These are the same rules as folder_sync.py on the
 * computer, checked against the same cases in sync_vectors.json.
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
    private const val MAX_HISTORY = 5
    private val FILE_PATTERN = Regex("^local-password-([0-9a-f]{16})[^/\\\\]*\\.lpsync$")
    private val KNOWN = setOf(
        "name", "password", "username", "url", "notes", "category", "favorite", "archived",
        "created", "modified", "last_used", "history"
    )
    private val random = SecureRandom()

    fun fileName(device: String): String = "local-password-$device.lpsync"

    fun isDeviceFile(name: String): Boolean = FILE_PATTERN.matches(name)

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
        val ceiling = Instant.parse(now).plus(MAX_CLOCK_SKEW_MINUTES, ChronoUnit.MINUTES).toString()
        val floor = Instant.parse(now).minus(DELETION_DAYS, ChronoUnit.DAYS).toString()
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
    ): SyncMerge {
        val forgotten = forgottenDevices(base, peers, device, now, forget)
        val baseEntries = base?.entries.orEmpty()
        // A stamp later than this clock plus MAX_CLOCK_SKEW is read, and published, as that
        // bound, so a device whose clock runs ahead cannot win every later edit.
        val ceiling = Instant.parse(now).plus(MAX_CLOCK_SKEW_MINUTES, ChronoUnit.MINUTES).toString()
        var clamped = 0

        fun bound(stamp: String): String {
            if (stamp <= ceiling) return stamp
            clamped += 1
            return ceiling
        }

        val deleted = base?.deleted.orEmpty().mapValues { bound(it.value) }.toMutableMap()
        val ours = linkedMapOf<String, Pair<JSONObject, String>>()
        val localJson = linkedMapOf<String, JSONObject>()
        val edited = mutableSetOf<String>()
        for (item in local) {
            val entry = Vault.entryJson(item)
            val name = entry.getString("name")
            localJson[name] = entry
            val previous = baseEntries[name]
            val stamp = if (previous != null && same(previous.first, entry)) {
                bound(previous.second)
            } else {
                edited.add(name)
                if (previous != null) now else bound(item.modified.ifEmpty { item.created })
            }
            ours[name] = entry to stamp
        }
        for (name in baseEntries.keys) {
            if (name !in ours) deleted[name] = maxOf(deleted[name].orEmpty(), now)
        }

        val versions = linkedMapOf<String, MutableList<Pair<JSONObject, String>>>()
        for ((name, version) in ours) versions.getOrPut(name) { mutableListOf() }.add(version)
        for (peer in peers) {
            for ((name, version) in peer.entries) {
                versions.getOrPut(name) { mutableListOf() }.add(version.first to bound(version.second))
            }
            for ((name, stamped) in peer.deleted) {
                val whenDeleted = bound(stamped)
                if (whenDeleted > deleted[name].orEmpty()) deleted[name] = whenDeleted
            }
        }

        val items = mutableListOf<SavedPassword>()
        val published = linkedMapOf<String, Pair<JSONObject, String>>()
        val ranking = compareByDescending<Pair<JSONObject, String>> { it.second }
            .then { left, right -> compareBytes(tiebreak(right.first), tiebreak(left.first)) }
        var conflicts = 0
        for ((name, found) in versions) {
            val ranked = found.sortedWith(ranking)
            val (winnerJson, stamp) = ranked.first()
            val deletedAt = deleted[name]
            if (deletedAt != null && deletedAt >= stamp) {
                if (name in edited) conflicts += 1
                continue
            }
            if (name in edited && !same(winnerJson, localJson.getValue(name))) conflicts += 1
            val winner = Vault.entryOf(winnerJson)
            val losers = ranked.drop(1).map { Vault.entryOf(it.first) }
            val lastUsed = (listOf(winner.lastUsed) + losers.map { it.lastUsed }).max()
            val extras = Passkeys.withMerged(winner.extras, ranked.map { Passkeys.extrasOf(it.first) })
            // Its last passkeys were deleted on different devices: nothing is left to sign in with.
            if (winner.password.isEmpty() && !SignIn.needsNoPassword(extras)) continue
            val merged = winner.copy(history = mergeHistory(winner, losers, stamp), lastUsed = lastUsed, extras = extras)
            items.add(merged)
            published[name] = Vault.entryJson(merged) to stamp
        }

        // Two devices can each create a name that differs only in letter case. Rename the same
        // one every device would, publish it under the new name, and mark the old name deleted
        // so the other devices drop it instead of renaming again.
        val unique = Vault.distinctNames(items)
        for ((before, after) in items.zip(unique)) {
            if (before.name != after.name) {
                published.remove(before.name)
                published[after.name] = Vault.entryJson(after) to now
                deleted[before.name] = maxOf(deleted[before.name].orEmpty(), now)
            }
        }
        items.clear()
        items.addAll(unique)

        val floor = Instant.parse(now).minus(DELETION_DAYS, ChronoUnit.DAYS).toString()
        val kept = deleted.entries
            .filter { it.value >= floor && it.key !in published }
            .sortedWith(compareByDescending<Map.Entry<String, String>> { it.value }.thenByDescending { it.key })
            .take(MAX_DELETIONS)
            .associate { it.key to it.value }

        val names = published.keys
        val added = names.count { it !in localJson }
        val removed = localJson.keys.count { it !in names }
        val updated = published.count { (name, version) ->
            val mine = localJson[name] ?: return@count false
            !same(version.first, mine) || version.first.optString("last_used") != mine.optString("last_used")
        }
        return SyncMerge(items, DeviceCopy(device, now, published, kept, kind, forgotten), added, updated, removed, conflicts, clamped)
    }

    private fun versionFor(copy: DeviceCopy): Int = when (SignIn.fileLevel(copy.entries.values.map { it.first })) {
        SignIn.CODE_ONLY -> CODE_VERSION
        SignIn.PASSKEY_ONLY -> PASSKEY_VERSION
        else -> VERSION
    }

    fun encode(copy: DeviceCopy): ByteArray {
        val entries = JSONArray()
        for ((entry, stamp) in copy.entries.values) {
            entries.put(JSONObject().put("changed", stamp).put("entry", entry))
        }
        val deleted = JSONArray()
        for ((name, whenDeleted) in copy.deleted) {
            deleted.put(JSONObject().put("name", name).put("deleted", whenDeleted))
        }
        val payload = JSONObject()
            .put("format", FORMAT)
            .put("version", versionFor(copy))
            .put("device", copy.device)
            .put("written", copy.written)
            .put("entries", entries)
            .put("deleted", deleted)
        // Optional fields: older versions ignore them.
        if (copy.kind.isNotEmpty()) payload.put("kind", copy.kind)
        if (copy.forgotten.isNotEmpty()) {
            val forgotten = JSONArray()
            for ((other, removed) in copy.forgotten) forgotten.put(JSONObject().put("device", other).put("forgotten", removed))
            payload.put("forgotten", forgotten)
        }
        return payload.toString().toByteArray(Charsets.UTF_8)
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
        val entries = linkedMapOf<String, Pair<JSONObject, String>>()
        for (index in 0 until rows.length()) {
            val row = rows.opt(index) as? JSONObject ?: throw VaultException(damaged)
            val changed = row.opt("changed") as? String ?: throw VaultException(damaged)
            val entry = row.opt("entry") as? JSONObject ?: throw VaultException(damaged)
            val item = try {
                Vault.entryOf(entry)
            } catch (_: Exception) {
                throw VaultException(damaged)
            }
            if (item.name !in entries) entries[item.name] = Vault.entryJson(item) to changed
        }
        val deleted = mutableMapOf<String, String>()
        for (index in 0 until gone.length()) {
            val row = gone.opt(index) as? JSONObject ?: throw VaultException(damaged)
            val name = row.opt("name") as? String ?: throw VaultException(damaged)
            val whenDeleted = row.opt("deleted") as? String ?: throw VaultException(damaged)
            deleted[name] = maxOf(deleted[name].orEmpty(), whenDeleted)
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
        var otherPassphrase = 0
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
                otherPassphrase++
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
            otherPassphrase = otherPassphrase,
            unreadable = unreadable,
            wrote = publish,
            conflicts = result.conflicts,
            clamped = result.clamped,
            peers = peerDevices(keptPeers)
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

    fun tiebreak(entry: JSONObject): ByteArray {
        val parts = mutableListOf(
            entry.optString("password"),
            entry.optString("username"),
            entry.optString("url"),
            entry.optString("notes"),
            entry.optString("category"),
            if (entry.optBoolean("favorite")) "1" else "0",
            if (entry.optBoolean("archived")) "1" else "0",
            entry.optString("created"),
            entry.optString("modified")
        )
        for (key in entry.keys().asSequence().filter { it !in KNOWN }.sorted()) {
            parts.add("$key=${extraText(entry.opt(key))}")
        }
        val history = entry.optJSONArray("history")
        if (history != null) {
            for (index in 0 until history.length()) {
                val revision = history.optJSONObject(index) ?: continue
                parts.add("${revision.optString("password")}\u0001${revision.optString("replaced_at")}")
            }
        }
        return parts.joinToString("\u0000").toByteArray(Charsets.UTF_8)
    }

    private fun extraText(value: Any?): String = when (value) {
        is String -> value

        is JSONArray -> {
            val parts = (0 until value.length()).map { value.opt(it) }
            if (parts.all { it is String }) parts.joinToString("\u0001") { it as String } else ""
        }

        is Iterable<*> -> if (value.all { it is String }) value.joinToString("\u0001") { it as String } else ""

        is Boolean -> if (value) "true" else "false"

        else -> ""
    }

    private fun compareBytes(left: ByteArray, right: ByteArray): Int {
        for (index in 0 until minOf(left.size, right.size)) {
            val difference = (left[index].toInt() and 0xff) - (right[index].toInt() and 0xff)
            if (difference != 0) return difference
        }
        return left.size - right.size
    }

    internal fun mergeHistory(winner: SavedPassword, losers: List<SavedPassword>, replacedAt: String): List<PasswordRevision> {
        val revisions = mutableListOf<PasswordRevision>()
        val seen = mutableSetOf(winner.password)
        fun keep(password: String, at: String) {
            // A passkey-only version has no password to remember.
            if (password.isEmpty() || password in seen || revisions.size >= MAX_HISTORY) return
            seen.add(password)
            revisions.add(PasswordRevision(password, at))
        }
        for (loser in losers) keep(loser.password, replacedAt)
        for (revision in winner.history) keep(revision.password, revision.replacedAt)
        for (loser in losers) {
            for (revision in loser.history) keep(revision.password, revision.replacedAt)
        }
        return revisions
    }

    private fun same(left: JSONObject, right: JSONObject): Boolean =
        canonical(left, skipLastUsed = true) == canonical(right, skipLastUsed = true)

    private fun canonical(value: Any?, skipLastUsed: Boolean = false): String = when (value) {
        is JSONObject -> value.keys().asSequence()
            .filter { !(skipLastUsed && it == "last_used") }
            .sorted()
            .joinToString(",", "{", "}") { JSONObject.quote(it) + ":" + canonical(value.opt(it)) }

        is JSONArray -> (0 until value.length()).joinToString(",", "[", "]") { canonical(value.opt(it)) }

        is String -> JSONObject.quote(value)

        null, JSONObject.NULL -> "null"

        else -> value.toString()
    }

    private fun sha256(blob: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(blob).joinToString("") { "%02x".format(it) }
}
