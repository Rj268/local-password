package app.localpassword

import android.app.Application
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// Join over Wi-Fi (WifiJoin in the vault module): Add a device on a phone that has the
// vault, and Join my other devices > Over Wi-Fi on a new one. Only the 6-digit code is
// typed; the offer is found on the local network. Part of PasswordModel; see the note
// on that class.

private fun PasswordModel.joinDiscovery(): WifiDiscovery = NsdDiscovery(getApplication<Application>(), WifiSyncProtocol.JOIN_SERVICE_TYPE)

/** Add a device: offer this vault until a new device types the code. */
fun PasswordModel.addDevice() {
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
                WifiJoin.DeviceOffer(bytes, joinDiscovery()).also {
                    try {
                        it.start()
                    } catch (exc: VaultException) {
                        it.stop()
                        throw exc
                    }
                }
            }
            joinOffer = started
            offerForJoin = true
            offerCode = started.code
            // Without an announcement the new device needs the address, through Receive vault.
            offerWhere = if (started.announced) "" else started.where()
            watchAddDevice(started)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_offer_the_vault_on)
        } finally {
            busy = false
        }
    }
}

internal fun PasswordModel.cancelAddDevice(started: WifiJoin.DeviceOffer) {
    val sent = started.sent
    viewModelScope.launch(Dispatchers.IO) { started.stop() }
    joinOffer = null
    offerForJoin = false
    offerCode = null
    offerWhere = ""
    if (sent) {
        joinedNewDevice()
    } else {
        status = text(R.string.the_offer_was_cancelled_nothing_was)
    }
}

private fun PasswordModel.joinedNewDevice() {
    logActivity("send_vault")
    if (opened != null) setWifiSync(true)
    status = text(R.string.add_device_sent)
}

private fun PasswordModel.watchAddDevice(started: WifiJoin.DeviceOffer) {
    viewModelScope.launch {
        while (joinOffer === started && !started.sent && started.error.isEmpty()) {
            delay(400)
        }
        if (joinOffer !== started) return@launch
        joinOffer = null
        offerForJoin = false
        offerCode = null
        offerWhere = ""
        withContext(Dispatchers.IO) { started.stop() }
        when {
            started.sent -> joinedNewDevice()

            started.expired -> {
                status = started.error
                offerTimedOut = started.error
            }

            started.error.isNotEmpty() -> error = started.error

            else -> status = text(R.string.the_offer_ended_nothing_was_sent)
        }
    }
}

/** Join over Wi-Fi: get the vault from the device showing Add a device, with only its code. */
fun PasswordModel.joinOverWifi(code: String) {
    if (busy) return
    try {
        VaultSync.normalizeCode(code)
    } catch (exc: VaultException) {
        error = exc.message ?: text(R.string.the_pairing_code_is_6_digits)
        return
    }
    askJoinWifi = false
    error = ""
    viewModelScope.launch {
        busy = true
        status = text(R.string.looking_for_the_device_with_the_code)
        try {
            val blob = withContext(Dispatchers.IO) { WifiJoin.joinVault(code, { joinDiscovery() }) }
            status = ""
            // The import asks for the passphrase next, and refuses to start while busy.
            busy = false
            // Kept only once its passphrase or recovery key opens it here; then Sync over Wi-Fi turns on.
            beginVaultImport(blob, source = PasswordModel.IMPORT_FROM_TRANSFER, turnOnWifiSync = true)
        } catch (exc: VaultException) {
            status = ""
            error = exc.message ?: text(R.string.could_not_receive_the_vault)
        } finally {
            busy = false
        }
    }
}
