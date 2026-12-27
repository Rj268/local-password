package app.localpassword

import android.app.Application
import android.net.wifi.WifiManager
import androidx.core.content.edit
import androidx.core.net.toUri
import androidx.lifecycle.viewModelScope
import app.localpassword.PasswordModel.Companion.FOLDER_SYNC_SECONDS
import app.localpassword.PasswordModel.Companion.PREF_SYNC_DEVICE
import app.localpassword.PasswordModel.Companion.PREF_SYNC_FOLDER
import app.localpassword.PasswordModel.Companion.PREF_SYNC_WRITTEN
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// Moving the vault between devices: Send vault / Receive vault and the sync folder.
// Part of PasswordModel; see the note on that class.

fun PasswordModel.sendVault() {
    if (busy || offerCode != null) return
    if (!hasVault()) {
        error = text(R.string.save_a_password_on_this_phone)
        return
    }
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val bytes = writer.readFile()
            val started = withContext(Dispatchers.IO) {
                VaultSync.Offer(bytes).also { it.start() }
            }
            if (started.error.isNotEmpty() || started.port == 0) {
                started.stop()
                error = started.error.ifEmpty { text(R.string.could_not_offer_the_vault_on) }
                return@launch
            }
            offer?.stop()
            offer = started
            offerCode = started.code
            offerWhere = started.where()
            watchOffer(started)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_offer_the_vault_on)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.cancelOffer() {
    val joining = joinOffer
    if (joining != null) {
        cancelAddDevice(joining)
        return
    }
    val current = offer
    val sent = current?.sent == true
    current?.stop()
    offer = null
    offerCode = null
    offerWhere = ""
    status = if (sent) {
        text(R.string.the_encrypted_vault_was_sent_the)
    } else {
        text(R.string.the_offer_was_cancelled_nothing_was)
    }
}

fun PasswordModel.receiveVault(code: String, address: String) {
    if (busy) return
    try {
        VaultSync.normalizeCode(code)
    } catch (exc: VaultException) {
        error = exc.message ?: text(R.string.the_pairing_code_is_6_digits)
        return
    }
    askReceive = false
    error = ""
    if (address.isNotBlank()) {
        // An address the user typed needs no picking.
        pullVault(code, address.trim())
        return
    }
    viewModelScope.launch {
        busy = true
        status = text(R.string.looking_for_the_other_device)
        try {
            val found = withContext(Dispatchers.IO) {
                withMulticastLock { VaultSync.findOffers() }
            }
            if (found.isEmpty()) {
                status = ""
                error = VaultSync.NO_OFFERS
            } else {
                // The code goes only to the device the user picks, never to the first that answers.
                pendingReceiveCode = code
                foundOffers = found
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_receive_the_vault)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.receiveFrom(offer: VaultSync.FoundOffer) {
    val code = pendingReceiveCode ?: return
    pendingReceiveCode = null
    foundOffers = null
    pullVault(code, offer.address)
}

fun PasswordModel.cancelReceivePick() {
    pendingReceiveCode = null
    foundOffers = null
    status = text(R.string.nothing_was_received)
}

private fun PasswordModel.pullVault(code: String, address: String) {
    viewModelScope.launch {
        busy = true
        status = text(R.string.receiving_from, address)
        try {
            val blob = withContext(Dispatchers.IO) { VaultSync.receiveVault(code, address) }
            applyReceived(blob)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_receive_the_vault)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.mergeWithIncomingPassphrase(secret: String) {
    val blob = incomingBlob ?: return
    val current = opened ?: return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val foreign = withContext(Dispatchers.Default) { Vault.open(secret, blob) }
            incomingBlob = null
            askIncomingPassphrase = false
            finishMerge(foreign.items)
            // Devices sync only while they share a passphrase, so offer to use that one here too:
            // this is how a phone follows a passphrase that was changed on another device.
            if (foreign.recoveryWrap.isNotEmpty() && opened != null) {
                pendingJoinReceived = true
                pendingJoin = foreign.copy(items = emptyList())
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.that_passphrase_or_recovery_key_did)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.dismissIncoming() {
    askIncomingPassphrase = false
    incomingBlob = null
    status = text(R.string.nothing_was_merged)
}

private fun PasswordModel.watchOffer(started: VaultSync.Offer) {
    viewModelScope.launch {
        while (offer === started && !started.sent && started.error.isEmpty()) {
            delay(400)
        }
        if (offer !== started) return@launch
        if (started.sent) {
            logActivity("send_vault")
            status = text(R.string.the_encrypted_vault_was_sent_the)
        } else if (started.expired) {
            status = started.error
            offerTimedOut = started.error
        } else if (started.error.isNotEmpty()) {
            error = started.error
        } else {
            status = text(R.string.the_offer_ended_nothing_was_sent)
        }
        offerCode = null
        offerWhere = ""
        started.stop()
        if (offer === started) offer = null
    }
}

private suspend fun PasswordModel.applyReceived(blob: ByteArray) {
    if (!hasVault()) {
        // The import asks for the passphrase next, and refuses to start while busy.
        busy = false
        beginVaultImport(blob, source = PasswordModel.IMPORT_FROM_TRANSFER)
        return
    }
    val current = opened
    if (current == null) {
        incomingBlob = blob
        askUnlock = true
        section = "saved"
        status = text(R.string.unlock_this_phone_s_vault_to)
        return
    }
    mergeInto(current, blob)
}

internal suspend fun PasswordModel.mergeInto(current: OpenVault, blob: ByteArray) {
    val same = withContext(Dispatchers.Default) { Vault.itemsFromSameVault(blob, current) }
    if (same != null) {
        incomingBlob = null
        finishMerge(same)
        return
    }
    incomingBlob = blob
    askIncomingPassphrase = true
    status = text(R.string.this_vault_uses_a_different_passphrase)
}

private fun PasswordModel.finishMerge(incoming: List<SavedPassword>) {
    var report = MergeReport()
    val done = {
        val extra = when (report.renamed.size) {
            0 -> ""
            1 -> text(R.string.one_name_differed_so_both_copies)
            else -> text(R.string.names_differed_so_both_copies_were, report.renamed.size)
        }
        importReport = importDetails(report).second
        text(R.string.passwords_arrived_the_passphrase_was_not, extra)
    }
    replace(done, backupReason = VaultBackups.BEFORE_MERGE) { items ->
        val (merged, result) = Vault.mergeSavedWithReport(items, incoming)
        report = result
        merged
    }
    logActivity("receive_vault", mapOf("added" to report.added, "matched" to report.matched, "renamed" to report.renamed.size))
    section = "saved"
}

private fun PasswordModel.folderStore(settings: SyncSettings = folderSettings): SyncStore = if (settings.folder == WIFI_SYNC_FOLDER) {
    DirectorySyncStore(wifiFolder())
} else {
    TreeSyncStore(getApplication(), settings.folder.toUri())
}

private fun PasswordModel.folderName(): String =
    if (wifiSyncEnabled) "" else TreeSyncStore(getApplication(), folderSettings.folder.toUri()).displayName()

internal fun PasswordModel.loadFolderSettings(): SyncSettings {
    val prefs = prefs()
    val device = prefs.getString(PREF_SYNC_DEVICE, "").orEmpty()
    return SyncSettings(
        folder = prefs.getString(PREF_SYNC_FOLDER, "").orEmpty(),
        device = if (Regex("[0-9a-f]{16}").matches(device)) device else "",
        written = prefs.getString(PREF_SYNC_WRITTEN, "").orEmpty()
    )
}

internal fun PasswordModel.storeFolderSettings(settings: SyncSettings) {
    folderSettings = settings
    wifiSyncEnabled = settings.folder == WIFI_SYNC_FOLDER
    prefs().edit {
        putString(PREF_SYNC_FOLDER, settings.folder)
        putString(PREF_SYNC_DEVICE, settings.device)
        putString(PREF_SYNC_WRITTEN, settings.written)
    }
}

/** The vault was replaced on purpose: merge it next time instead of deleting what it lacks. */
internal fun PasswordModel.forgetFolderBase() {
    if (syncing && folderSettings.written.isNotEmpty()) storeFolderSettings(FolderSync.forgetBase(folderSettings))
}

/** Syncs shortly after an unlock or a save, then every [FOLDER_SYNC_SECONDS] while the app is open. */
internal fun PasswordModel.scheduleFolderSync() {
    if (!syncing || opened == null) return
    startWifiSyncIfOn()
    folderSoonJob?.cancel()
    folderSoonJob = viewModelScope.launch {
        delay(500)
        syncFolder()
    }
    if (folderLoopJob?.isActive != true) {
        folderLoopJob = viewModelScope.launch {
            while (syncing && opened != null) {
                delay(FOLDER_SYNC_SECONDS * 1000L)
                syncFolder()
            }
        }
    }
}

internal fun PasswordModel.stopFolderSync() {
    stopWifiSync()
    folderSoonJob?.cancel()
    folderSoonJob = null
    folderLoopJob?.cancel()
    folderLoopJob = null
}

/**
 * Merges with the other devices' files in the sync folder. The new merge base is
 * stored only after the merged vault is written here, so a failed write makes the
 * next sync read this phone's file as another device's instead of counting what it
 * lacks as deletions.
 */
private suspend fun PasswordModel.syncFolder() {
    val settings = folderSettings
    if (settings.folder.isEmpty() || opened == null || folderSyncing) return
    folderSyncing = true
    try {
        val store = folderStore(settings)
        val forget = pendingForget.toMap()
        val outcome = writer.sync { open ->
            // Read again: a passphrase change this waited for moved this phone's copy to the new key.
            val latest = folderSettings.takeIf { it.folder == settings.folder } ?: settings
            val result = FolderSync.sync(store, latest, open, open.items, forget = forget)
            result.items to result
        } ?: return
        if (folderSettings.folder != settings.folder) return
        storeFolderSettings(outcome.settings)
        // The removals are now in this phone's published copy.
        for ((device, removed) in forget) if (pendingForget[device] == removed) pendingForget.remove(device)
        syncPeers = outcome.peers
        syncLocked = if (wifiSyncEnabled) emptyList() else outcome.locked
        // The first sync makes this phone's device ID, which Sync over Wi-Fi needs to start.
        startWifiSyncIfOn()
        if (outcome.wrote) pokeWifiSync()
        // This device's encrypted copy is in the sync folder.
        if (outcome.settings.written.isNotEmpty()) noteCopyLeftDevice()
        val counts = listOf(outcome.added, outcome.updated, outcome.removed, outcome.conflicts, outcome.kept)
        if (counts.any { it > 0 } || outcome.otherPassphrase > 0 || outcome.unreadable > 0) {
            // Quiet syncs that changed nothing are not logged; they run every few minutes.
            logActivity(
                "sync",
                mapOf(
                    "added" to outcome.added,
                    "updated" to outcome.updated,
                    "removed" to outcome.removed,
                    "conflicts" to outcome.conflicts,
                    "kept" to outcome.kept,
                    "devices" to outcome.devices,
                    "other_passphrase" to outcome.otherPassphrase,
                    "unreadable" to outcome.unreadable
                )
            )
        }
        syncOtherPassphrase = outcome.otherPassphrase > 0
        syncStatus = folderSummary(outcome)
    } catch (exc: VaultException) {
        syncStatus = exc.message ?: text(R.string.sync_could_not_write)
    } catch (_: SecurityException) {
        syncStatus = text(R.string.sync_folder_access_lost)
    } catch (_: java.io.IOException) {
        syncStatus = text(R.string.sync_could_not_write)
    } catch (_: IllegalArgumentException) {
        syncStatus = text(R.string.sync_folder_access_lost)
    } finally {
        folderSyncing = false
    }
}

private fun PasswordModel.folderSummary(outcome: SyncOutcome): String {
    val time = java.time.LocalTime.now().format(
        java.time.format.DateTimeFormatter.ofLocalizedTime(java.time.format.FormatStyle.SHORT)
    )
    val parts = mutableListOf(
        if (outcome.devices > 0) {
            plural(R.plurals.synced_with_devices, outcome.devices, time)
        } else {
            text(if (wifiSyncEnabled) R.string.sync_wifi_checked_no_other else R.string.sync_folder_checked_no_other, time)
        }
    )
    if (outcome.items != null && outcome.added + outcome.updated + outcome.removed > 0) {
        parts += text(R.string.sync_changes_here, outcome.added, outcome.updated, outcome.removed)
    }
    if (outcome.conflicts > 0) parts += plural(R.plurals.sync_conflicts, outcome.conflicts)
    if (outcome.kept > 0) parts += plural(R.plurals.sync_kept, outcome.kept)
    if (outcome.clamped > 0) parts += text(R.string.sync_clock_ahead)
    if (outcome.otherPassphrase > 0) parts += plural(R.plurals.sync_other_passphrase, outcome.otherPassphrase)
    if (outcome.unreadable > 0) parts += plural(R.plurals.sync_unreadable, outcome.unreadable)
    return parts.joinToString(" ")
}

/** Remembers the folder the user picked and the access Android granted to it. */
fun PasswordModel.chooseSyncFolder(tree: android.net.Uri) {
    val resolver = getApplication<Application>().contentResolver
    val flags = android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or android.content.Intent.FLAG_GRANT_WRITE_URI_PERMISSION
    try {
        resolver.takePersistableUriPermission(tree, flags)
    } catch (_: SecurityException) {
        syncStatus = text(R.string.sync_folder_access_lost)
        return
    }
    val current = folderSettings
    val same = current.folder == tree.toString()
    if (!same) releaseFolder(current)
    if (current.folder == WIFI_SYNC_FOLDER) {
        stopFolderSync()
        wifiSyncStatus = text(R.string.wifi_sync_off_using_folder)
    }
    storeFolderSettings(SyncSettings(tree.toString(), current.device, if (same) current.written else ""))
    syncOtherPassphrase = false
    viewModelScope.launch {
        syncFolderName = withContext(Dispatchers.IO) { folderName() }
    }
    if (opened == null) {
        syncStatus = text(R.string.unlock_to_start_syncing)
        if (hasVault()) askUnlock = true
        return
    }
    syncNow()
}

fun PasswordModel.syncNow() {
    if (!syncing) return
    if (opened == null) {
        syncStatus = text(R.string.unlock_to_start_syncing)
        askUnlock = true
        return
    }
    folderSoonJob?.cancel()
    viewModelScope.launch { syncFolder() }
    scheduleFolderSync()
}

/** "iPhone · 3f9a": the kind of device and the start of its random ID. */
fun PasswordModel.deviceTitle(device: String, kind: String): String {
    val name = when (kind) {
        "windows" -> text(R.string.device_kind_windows)
        "mac" -> text(R.string.device_kind_mac)
        "linux" -> text(R.string.device_kind_linux)
        "android" -> text(R.string.device_kind_android)
        "iphone" -> text(R.string.device_kind_iphone)
        "ipad" -> text(R.string.device_kind_ipad)
        else -> text(R.string.device_kind_unknown)
    }
    return text(R.string.device_title, name, device.take(4))
}

/** The other devices to list in Manage devices: those the last sync read, less any just removed. */
val PasswordModel.knownDevices: List<PeerDevice>
    get() = syncPeers.orEmpty().filter { it.device !in pendingForget }

fun PasswordModel.openDevices() {
    devicesNote = ""
    showDevices = true
}

/**
 * Removes a device this vault no longer syncs with. Its copy is merged one last time and
 * deleted here; the removal goes into this phone's copy, so the other devices drop it too.
 */
fun PasswordModel.removeDevice(peer: PeerDevice) {
    removingDevice = null
    pendingForget[peer.device] = maxOf(Vault.utcNow(), peer.written)
    syncPeers = syncPeers.orEmpty().filter { it.device != peer.device }
    devicesNote = text(R.string.device_removed, deviceTitle(peer.device, peer.kind))
    syncNow()
}

/** Deletes the file of a device that never took over the new passphrase; the old one still opens it. */
fun PasswordModel.removeLockedDevice(device: String) {
    removingLockedDevice = null
    val open = opened ?: return
    val settings = folderSettings
    if (settings.folder.isEmpty() || wifiSyncEnabled) return
    viewModelScope.launch {
        val gone = withContext(Dispatchers.IO) {
            try {
                FolderSync.removeLockedFiles(folderStore(settings), device, open)
            } catch (_: SecurityException) {
                false
            }
        }
        if (!gone) {
            devicesNote = text(R.string.locked_device_not_removed, FolderSync.fileName(device))
            return@launch
        }
        syncLocked = syncLocked - device
        devicesNote = text(R.string.locked_device_removed, deviceTitle(device, ""))
        syncNow()
    }
}

/**
 * After a passphrase change, moves this phone's sync copy to the new key and deletes the other
 * devices' copies from Sync over Wi-Fi, which the old passphrase still opens. Returns false when
 * one could not be deleted. Runs inside [VaultWriter.rekey], so no sync is reading them.
 */
internal suspend fun PasswordModel.moveSyncCopies(old: OpenVault?, new: OpenVault): Boolean {
    val wifi = wifiService
    stopWifiSync()
    val settings = folderSettings
    val (moved, gone) = withContext(Dispatchers.IO) {
        wifi?.stop() // Again, and waited for: it must not store another device's copy after this.
        val moved = try {
            if (old == null || settings.folder.isEmpty()) settings else FolderSync.resealOwnCopy(folderStore(settings), settings, old, new)
        } catch (_: SecurityException) {
            settings
        }
        moved to DirectorySyncStore(wifiFolder()).deleteOtherKeys(new)
    }
    if (moved != settings) storeFolderSettings(moved)
    return gone
}

fun PasswordModel.turnOffSync() {
    val settings = folderSettings
    if (settings.folder.isEmpty()) return
    if (wifiSyncEnabled) {
        setWifiSync(false)
        return
    }
    stopFolderSync()
    releaseFolder(settings)
    storeFolderSettings(SyncSettings("", settings.device, ""))
    syncFolderName = ""
    syncOtherPassphrase = false
    syncStatus = if (settings.device.isEmpty()) {
        text(R.string.sync_is_off)
    } else {
        text(R.string.sync_turned_off_keeps_file, FolderSync.fileName(settings.device))
    }
}

internal fun PasswordModel.releaseFolder(settings: SyncSettings) {
    if (settings.folder.isEmpty() || settings.folder == WIFI_SYNC_FOLDER) return
    try {
        getApplication<Application>().contentResolver.releasePersistableUriPermission(
            settings.folder.toUri(),
            android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or android.content.Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        )
    } catch (_: SecurityException) {
    }
}

/** Called when Settings shows the folder, so its name survives a restart. */
fun PasswordModel.loadSyncFolderName() {
    if (!syncing || wifiSyncEnabled || syncFolderName.isNotEmpty()) return
    viewModelScope.launch {
        syncFolderName = withContext(Dispatchers.IO) { folderName() }
    }
}

fun PasswordModel.requestJoinOtherDevice() {
    if (!syncing || opened == null) return
    error = ""
    askJoinPassphrase = true
}

fun PasswordModel.joinOtherDevice(secret: String) {
    val current = opened ?: return
    val settings = folderSettings
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val other = withContext(Dispatchers.IO) {
                FolderSync.unlockOtherCopy(folderStore(settings), settings, current, secret)
            }
            if (other == null) {
                error = text(R.string.other_passphrase_did_not_open)
                return@launch
            }
            askJoinPassphrase = false
            pendingJoinReceived = false
            pendingJoin = other
        } catch (_: SecurityException) {
            error = text(R.string.sync_folder_access_lost)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.cancelJoin() {
    askJoinPassphrase = false
    pendingJoin?.dek?.fill(0)
    pendingJoin = null
}

fun PasswordModel.confirmJoin() {
    val other = pendingJoin ?: return
    pendingJoin = null
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            // As on the desktop, the vault as it was is kept in Backups; that copy opens with the current passphrase.
            withContext(Dispatchers.IO) { VaultFileStore.backup(getApplication(), VaultBackups.BEFORE_MERGE) }
            val rekeyed = writer.rekey(moveCopies = { old, new -> moveSyncCopies(old, new) }) { latest ->
                val items = latest ?: throw VaultException(text(R.string.unlock_to_start_syncing))
                Vault.seal(other, items) to other.copy(items = items)
            }
            // The stored biometric secret opens only the old keys.
            disableBiometric(announce = false)
            lastUnlockSecret = null
            status = text(R.string.switched_to_other_passphrase)
            if (rekeyed.published) syncNow() else rekeyed.vault.dek.fill(0)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_rewrite_the_vault_with)
        } finally {
            busy = false
        }
    }
}

/**
 * A phone with no vault picked the sync folder its other devices use. When another device's file is
 * there, ask for their passphrase next; otherwise say so now, before anything is typed.
 */
fun PasswordModel.chooseJoinFolder(tree: android.net.Uri) {
    if (hasVault()) {
        status = text(R.string.this_phone_already_has_a_vault)
        return
    }
    val resolver = getApplication<Application>().contentResolver
    val flags = android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or android.content.Intent.FLAG_GRANT_WRITE_URI_PERMISSION
    try {
        resolver.takePersistableUriPermission(tree, flags)
    } catch (_: SecurityException) {
        status = text(R.string.sync_folder_access_lost)
        return
    }
    error = ""
    val folder = tree.toString()
    viewModelScope.launch {
        busy = true
        try {
            val store = folderStore(SyncSettings(folder))
            val (available, found) = withContext(Dispatchers.IO) { store.available to FolderSync.hasDeviceFiles(store) }
            if (found) {
                joiningFolder = folder
                return@launch
            }
            // Nothing to join here: say so now rather than after the passphrase is typed.
            error = text(if (available) R.string.vault_no_other_device_has_synced else R.string.vault_the_sync_folder_is_missing)
            if (folder != folderSettings.folder) releaseFolder(SyncSettings(folder))
        } catch (_: SecurityException) {
            error = text(R.string.sync_folder_access_lost)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.cancelJoinFolder() {
    val folder = joiningFolder
    joiningFolder = ""
    error = ""
    if (folder.isNotEmpty() && folder != folderSettings.folder) releaseFolder(SyncSettings(folder))
}

/**
 * Makes this phone's vault from the device files in the chosen folder, with the passphrase or
 * recovery key the other devices use. It is checked here and not sent anywhere; the phone then
 * has the same passphrase and recovery key as the others and syncs with them.
 */
fun PasswordModel.joinFolder(secret: String) {
    val folder = joiningFolder
    if (folder.isEmpty()) return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            if (hasVault()) {
                error = text(R.string.this_phone_already_has_a_vault)
                return@launch
            }
            val joined = withContext(Dispatchers.IO) {
                FolderSync.join(folderStore(SyncSettings(folder)), folder, secret)
            }
            if (hasVault()) {
                joined.opened.dek.fill(0)
                error = text(R.string.this_phone_already_has_a_vault)
                return@launch
            }
            val made = writer.rekey { Vault.seal(joined.opened, joined.items) to joined.opened }
            joiningFolder = ""
            storeFolderSettings(joined.settings)
            syncOtherPassphrase = joined.otherPassphrase > 0
            if (!made.published) {
                made.vault.dek.fill(0)
                return@launch
            }
            // The first sync writes this phone's copy to the folder.
            syncNow()
            appLocked = false
            rememberUnlockSecret(secret)
            offerBiometrics = !biometricEnabled && !looksLikeRecoveryKey(secret)
            section = "saved"
            status = plural(R.plurals.joined_other_devices, joined.items.size)
            syncStatus = status
            syncFolderName = withContext(Dispatchers.IO) { folderName() }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.that_passphrase_or_recovery_key_did)
        } catch (_: SecurityException) {
            error = text(R.string.sync_folder_access_lost)
        } catch (_: java.io.IOException) {
            error = text(R.string.not_saved)
        } finally {
            busy = false
        }
    }
}

/** Eight words, the shape of a recovery key: biometric unlock keeps passphrases only. */
private fun looksLikeRecoveryKey(secret: String): Boolean = secret.trim().split(Regex("\\s+")).size == 8

/** Lets the phone hear other devices offering a vault on the network while [block] runs. */
private inline fun <T> PasswordModel.withMulticastLock(block: () -> T): T {
    val lock = try {
        val wifi = getApplication<Application>().applicationContext.getSystemService(WifiManager::class.java)
        wifi?.createMulticastLock("local-password")?.also {
            it.setReferenceCounted(false)
            it.acquire()
        }
    } catch (_: SecurityException) {
        null
    }
    try {
        return block()
    } finally {
        try {
            if (lock?.isHeld == true) lock.release()
        } catch (_: RuntimeException) {
        }
    }
}
