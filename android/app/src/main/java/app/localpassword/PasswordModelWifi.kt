package app.localpassword

import android.app.Application
import androidx.lifecycle.viewModelScope
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// Sync over Wi-Fi (docs/WIFI_SYNC.md). The private folder below takes the place of a
// sync folder, so the merge is the folder sync's; this file starts and stops the
// network side, which runs only while the app is open and the vault unlocked.
// Part of PasswordModel; see the note on that class.

/** Stored as the sync folder while Sync over Wi-Fi is on. */
internal const val WIFI_SYNC_FOLDER = "local-password:wifi-sync"

internal fun PasswordModel.wifiFolder(): File = File(getApplication<Application>().noBackupFilesDir, "wifi-sync")

fun PasswordModel.setWifiSync(on: Boolean) {
    if (!on) {
        if (!wifiSyncEnabled) return
        stopFolderSync()
        storeFolderSettings(SyncSettings("", folderSettings.device, ""))
        wifiSyncStatus = text(R.string.wifi_sync_off)
        return
    }
    val open = opened
    if (open == null) {
        wifiSyncStatus = text(R.string.wifi_sync_unlock_first)
        if (hasVault()) askUnlock = true
        return
    }
    if (open.recoveryWrap.isEmpty()) {
        wifiSyncStatus = text(R.string.wifi_sync_needs_recovery)
        return
    }
    val folder = wifiFolder()
    if (!folder.isDirectory && !folder.mkdirs()) {
        wifiSyncStatus = text(R.string.wifi_sync_folder_failed)
        return
    }
    val current = folderSettings
    stopFolderSync()
    releaseFolder(current)
    storeFolderSettings(SyncSettings(WIFI_SYNC_FOLDER, current.device, if (current.folder == WIFI_SYNC_FOLDER) current.written else ""))
    syncFolderName = ""
    syncOtherPassphrase = false
    syncStatus = ""
    wifiSyncStatus = text(R.string.wifi_sync_running)
    syncNow()
}

/** Starts the network side when it should run, or restarts it after a passphrase change. */
internal fun PasswordModel.startWifiSyncIfOn() {
    val open = opened
    if (!wifiSyncEnabled || open == null || open.recoveryWrap.isEmpty()) return
    val running = wifiService
    if (running != null) {
        val key = WifiSyncProtocol.syncKey(open)
        val same = key.contentEquals(running.key)
        key.fill(0)
        if (same) return
        stopWifiSync()
    }
    val device = folderSettings.device
    if (!Regex("[0-9a-f]{16}").matches(device)) return // The first folder sync makes one.
    val service = WifiSync(
        wifiFolder(),
        open,
        device,
        NsdDiscovery(getApplication()),
        received = { viewModelScope.launch { syncNow() } }
    )
    wifiService = service
    viewModelScope.launch(Dispatchers.IO) { service.start() }
    wifiStatusJob?.cancel()
    wifiStatusJob = viewModelScope.launch {
        while (wifiService === service) {
            delay(1_000)
            showWifiStatus(withContext(Dispatchers.IO) { service.status() })
            delay(4_000)
        }
    }
}

internal fun PasswordModel.stopWifiSync() {
    val service = wifiService ?: return
    wifiService = null
    wifiStatusJob?.cancel()
    wifiStatusJob = null
    viewModelScope.launch(Dispatchers.IO) { service.stop() }
}

/** Sends a change made here to the other devices straight away. */
internal fun PasswordModel.pokeWifiSync() {
    wifiService?.poke()
}

private fun PasswordModel.showWifiStatus(status: WifiSyncStatus) {
    wifiSyncStatus = when {
        status.problem == "no-network" -> text(R.string.wifi_sync_no_network)

        status.problem == "no-discovery" -> text(R.string.wifi_sync_no_discovery)

        status.devices > 0 -> {
            val time = java.time.Instant.ofEpochMilli(status.lastSync).atZone(java.time.ZoneId.systemDefault()).toLocalTime().format(
                java.time.format.DateTimeFormatter.ofLocalizedTime(java.time.format.FormatStyle.SHORT)
            )
            plural(R.plurals.wifi_sync_in_step, status.devices, time)
        }

        else -> text(R.string.wifi_sync_searching)
    }
}
