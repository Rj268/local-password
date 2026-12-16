package app.localpassword

import androidx.core.content.edit
import androidx.lifecycle.viewModelScope
import app.localpassword.PasswordModel.Companion.BIOMETRIC_REMINDER_UNLOCKS
import app.localpassword.PasswordModel.Companion.PREF_APP_LOCK
import app.localpassword.PasswordModel.Companion.PREF_AUTO_LOCK_SECONDS
import app.localpassword.PasswordModel.Companion.PREF_BIOMETRIC
import app.localpassword.PasswordModel.Companion.PREF_BIOMETRIC_REMINDER_SHOWN
import app.localpassword.PasswordModel.Companion.PREF_CLIPBOARD_CLEAR_SECONDS
import app.localpassword.PasswordModel.Companion.PREF_PASSPHRASE_UNLOCKS
import javax.crypto.Cipher
import kotlinx.coroutines.launch

// Settings: appearance, clipboard and auto-lock times, app lock, biometric unlock, passphrase change, diagnostics.
// Part of PasswordModel; see the note on that class.

fun PasswordModel.chooseAppearance(mode: String) {
    require(mode in listOf("light", "dark", "system"))
    appearance = mode
    prefs().edit().putString("appearance", mode).apply()
}

fun PasswordModel.chooseClipboardClearSeconds(seconds: Int) {
    if (seconds !in ClipboardGuard.OPTIONS) return
    clipboardClearSeconds = seconds
    prefs().edit().putInt(PREF_CLIPBOARD_CLEAR_SECONDS, seconds).apply()
    status = if (seconds > 0) {
        plural(R.plurals.copied_passwords_now_clear_after, seconds)
    } else {
        text(R.string.copied_passwords_now_stay_on_the_clipboard)
    }
}

internal fun PasswordModel.loadClipboardClearSeconds(): Int {
    val prefs = prefs()
    val stored = if (prefs.contains(PREF_CLIPBOARD_CLEAR_SECONDS)) prefs.getInt(PREF_CLIPBOARD_CLEAR_SECONDS, 0) else null
    return ClipboardGuard.seconds(stored)
}

fun PasswordModel.chooseAutoLockSeconds(seconds: Int) {
    if (seconds !in BackgroundLock.OPTIONS) return
    autoLockSeconds = seconds
    prefs().edit().putInt(PREF_AUTO_LOCK_SECONDS, seconds).apply()
    status = when (seconds) {
        0 -> text(R.string.locks_as_soon_as_you_leave)
        60 -> text(R.string.locks_after_1_minute_away)
        300 -> text(R.string.locks_after_5_minutes_away)
        900 -> text(R.string.locks_after_15_minutes_away)
        else -> text(R.string.lock_delay_updated)
    }
}

fun PasswordModel.requestEnableAppLock() {
    error = ""
    if (!hasVault()) {
        error = text(R.string.save_a_password_first_app_lock)
        return
    }
    if (unlocked && !lastUnlockSecret.isNullOrEmpty()) {
        prefs().edit().putBoolean(PREF_APP_LOCK, true).apply()
        appLockEnabled = true
        autoLockSeconds = loadAutoLockSeconds()
        status = text(R.string.app_lock_is_on_closing_the)
        return
    }
    askEnableAppLock = true
}

fun PasswordModel.confirmEnableAppLock(secret: String) {
    val attempt = unlocker.begin()
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val fresh = unlocker.open(secret, attempt) ?: return@launch
            opened = fresh
            saved = fresh.items
            unlocked = true
            rememberUnlockSecret(secret)
            prefs().edit().putBoolean(PREF_APP_LOCK, true).apply()
            appLockEnabled = true
            autoLockSeconds = loadAutoLockSeconds()
            askEnableAppLock = false
            status = text(R.string.app_lock_is_on_closing_the)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.that_passphrase_or_recovery_key_did)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.disableAppLock() {
    prefs().edit().putBoolean(PREF_APP_LOCK, false).apply()
    appLockEnabled = false
    autoLockSeconds = loadAutoLockSeconds()
    disableBiometric(announce = false)
    appLocked = false
    status = text(R.string.app_lock_is_off_saved_passwords)
}

fun PasswordModel.prepareBiometricUnlock(): Cipher? = try {
    biometricStore.decryptionCipher().also { biometricUnlockCipher = it }
} catch (_: Exception) {
    disableBiometric(announce = false)
    error = text(R.string.biometric_setup_is_unavailable_or_changed)
    null
}

fun PasswordModel.unlockWithBiometricSecret(cipher: Cipher?): Boolean {
    val expected = biometricUnlockCipher
    biometricUnlockCipher = null
    if (cipher == null || cipher !== expected) {
        error = text(R.string.biometric_authorization_was_not_provided_use)
        return false
    }
    return try {
        val secret = biometricStore.decrypt(cipher)
        unlock(secret, thenSave = false)
        true
    } catch (_: Exception) {
        error = text(R.string.biometric_decryption_failed_use_your_passphrase)
        false
    }
}

private fun PasswordModel.beginBiometricEnrollment(secret: String) {
    try {
        biometricEnrollmentSecret = secret
        biometricEnrollmentCipher = biometricStore.encryptionCipher()
    } catch (_: Exception) {
        cancelBiometricEnrollment()
        error = text(R.string.could_not_prepare_biometric_protection_your)
    }
}

fun PasswordModel.completeBiometricEnrollment(cipher: Cipher?) {
    val expected = biometricEnrollmentCipher
    val secret = biometricEnrollmentSecret
    if (cipher == null || cipher !== expected || secret == null) {
        cancelBiometricEnrollment()
        return
    }
    try {
        biometricStore.save(cipher, secret)
        biometricEnabled = true
        prefs().edit().putBoolean(PREF_BIOMETRIC, true).apply()
        status = text(R.string.biometric_unlock_is_on)
    } catch (_: Exception) {
        disableBiometric(announce = false)
        error = text(R.string.could_not_save_biometric_protection_your)
    } finally {
        biometricEnrollmentCipher = null
        biometricEnrollmentSecret = null
    }
}

fun PasswordModel.cancelBiometricEnrollment() {
    val wasPending = biometricEnrollmentCipher != null || biometricEnrollmentSecret != null
    biometricEnrollmentCipher = null
    biometricEnrollmentSecret = null
    if (wasPending && !biometricEnabled) runCatching { biometricStore.clear() }
}

fun PasswordModel.requestEnableBiometric() {
    error = ""
    if (!appLockEnabled) {
        error = text(R.string.turn_on_app_lock_first)
        return
    }
    if (!unlocked || lastUnlockSecret.isNullOrEmpty()) {
        askEnableBiometric = true
        return
    }
    beginBiometricEnrollment(lastUnlockSecret!!)
}

fun PasswordModel.confirmEnableBiometric(secret: String) {
    val attempt = unlocker.begin()
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            (unlocker.open(secret, attempt) ?: return@launch).dek.fill(0)
            rememberUnlockSecret(secret)
            askEnableBiometric = false
            beginBiometricEnrollment(secret)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.that_passphrase_or_recovery_key_did)
        } finally {
            busy = false
        }
    }
}

/**
 * Turning biometric unlock off asks who is there first: the fingerprint or face, or the
 * passphrase if that is cancelled. Someone holding an unlocked phone cannot quietly switch it off.
 */
fun PasswordModel.requestDisableBiometric() {
    error = ""
    val cipher = try {
        biometricStore.decryptionCipher()
    } catch (_: Exception) {
        null
    }
    if (cipher == null) {
        askDisableBiometric = true
    } else {
        biometricDisableCipher = cipher
    }
}

fun PasswordModel.completeBiometricDisable(cipher: Cipher?) {
    val expected = biometricDisableCipher
    biometricDisableCipher = null
    val confirmed = cipher != null && cipher === expected && runCatching { biometricStore.decrypt(cipher) }.isSuccess
    if (confirmed) disableBiometric() else askDisableBiometric = true
}

/** The fingerprint or face was cancelled: ask for the passphrase instead. */
fun PasswordModel.cancelBiometricDisable() {
    biometricDisableCipher = null
    askDisableBiometric = true
}

fun PasswordModel.keepBiometric() {
    biometricDisableCipher = null
    askDisableBiometric = false
    error = ""
    status = text(R.string.biometric_unlock_is_still_on)
}

fun PasswordModel.confirmDisableBiometric(secret: String) {
    val attempt = unlocker.begin()
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            (unlocker.open(secret, attempt) ?: return@launch).dek.fill(0)
            askDisableBiometric = false
            disableBiometric()
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.that_passphrase_or_recovery_key_did)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.disableBiometric(announce: Boolean = true) {
    cancelBiometricEnrollment()
    biometricUnlockCipher = null
    biometricDisableCipher = null
    clearStoredUnlockSecret()
    biometricEnabled = false
    prefs().edit().putBoolean(PREF_BIOMETRIC, false).apply()
    if (announce) {
        status = text(R.string.biometric_unlock_is_off)
    }
}

fun PasswordModel.hasBiometricSecret(): Boolean = biometricEnabled && hasStoredUnlockSecret()

fun PasswordModel.requestChangePassphrase() {
    error = ""
    if (!hasVault()) {
        error = text(R.string.save_a_password_first_there_is)
        return
    }
    askChangeCurrent = true
}

fun PasswordModel.confirmChangeCurrent(secret: String) {
    val attempt = unlocker.begin()
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val fresh = unlocker.open(secret, attempt) ?: return@launch
            opened = fresh
            saved = fresh.items
            unlocked = true
            changeItems = fresh.items
            askChangeCurrent = false
            askChangeNew = true
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.that_passphrase_or_recovery_key_did)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.cancelChangePassphrase() {
    askChangeCurrent = false
    askChangeNew = false
    changeItems = null
}

fun PasswordModel.setCrashDiagnostics(enabled: Boolean) {
    prefs().edit().putBoolean(CrashDiagnostics.PREF_ENABLED, enabled).apply()
    crashDiagnosticsEnabled = enabled
    if (!enabled) CrashDiagnostics.clear(diagnosticsFile())
    refreshDiagnostics()
}

fun PasswordModel.refreshDiagnostics() {
    diagnosticsCount = CrashDiagnostics.read(diagnosticsFile()).size
    activityCount = if (activityLogEnabled) ActivityLog.read(activityFile()).size else 0
}

fun PasswordModel.setActivityLog(enabled: Boolean) {
    prefs().edit().putBoolean(ActivityLog.PREF_ENABLED, enabled).apply()
    activityLogEnabled = enabled
    if (!enabled) ActivityLog.clear(activityFile())
    refreshDiagnostics()
}

/** Notes what a sync, import or transfer did, as counts only, when the user turned the log on. */
internal fun PasswordModel.logActivity(event: String, counts: Map<String, Int> = emptyMap()) {
    if (!activityLogEnabled) return
    ActivityLog.note(activityFile(), event, counts)
    refreshDiagnostics()
}

fun PasswordModel.diagnosticsExportText(): String? {
    val records = CrashDiagnostics.read(diagnosticsFile())
    val activity = if (activityLogEnabled) ActivityLog.read(activityFile()) else emptyList()
    if (records.isEmpty() && activity.isEmpty()) return null
    return CrashDiagnostics.exportText(records, activity.takeIf { activityLogEnabled })
}

internal fun PasswordModel.diagnosticsFile() = CrashDiagnostics.file(getApplication())

internal fun PasswordModel.activityFile() = ActivityLog.file(getApplication())

/** Remembers today as the day the vault last left this device (an export, or a sync that reached the folder). */
fun PasswordModel.noteCopyLeftDevice() {
    val stamp = Checkup.copyRecorded(lastCopy, java.time.LocalDate.now()) ?: return
    prefs().edit { putString(Checkup.PREF_LAST_COPY, stamp) }
    lastCopy = stamp
}

fun PasswordModel.hideSetup() {
    prefs().edit { putBoolean(Checkup.PREF_SETUP_HIDDEN, true) }
    setupHidden = true
}

/** Whether Local Password is the Autofill service; checked again each time the app comes back. */
fun PasswordModel.refreshAutofillEnabled() {
    val manager = getApplication<android.app.Application>().getSystemService(android.view.autofill.AutofillManager::class.java)
    autofillEnabled = try {
        manager?.hasEnabledAutofillServices() == true
    } catch (_: RuntimeException) {
        false
    }
}

/** An open vault always has a recovery key; a locked one is not asked about. */
fun PasswordModel.hasRecoveryKey(): Boolean = opened?.recoveryWrap?.isNotEmpty() ?: true

fun PasswordModel.vaultBackups(): List<VaultBackups.Backup> {
    val directory = VaultBackups.directory(getApplication<android.app.Application>().filesDir)
    return VaultBackups.list(directory)
}

/** Restoring goes through the verified import: the backup must unlock before it replaces the vault. */
fun PasswordModel.restoreBackup(backup: VaultBackups.Backup) {
    val bytes = try {
        backup.file.readBytes()
    } catch (_: java.io.IOException) {
        error = text(R.string.could_not_read_the_vault_backup)
        return
    }
    beginVaultImport(bytes, offerMerge = false)
    bytes.fill(0)
}

/**
 * The person said yes to unlocking with fingerprint or face. Biometric unlock needs App lock,
 * so that is turned on too; both happen at once because the vault is open with its passphrase.
 */
fun PasswordModel.acceptBiometricOffer() {
    offerBiometrics = false
    prefs().edit().putBoolean(PREF_BIOMETRIC_REMINDER_SHOWN, true).apply()
    if (!appLockEnabled) requestEnableAppLock()
    if (appLockEnabled) requestEnableBiometric()
}

fun PasswordModel.declineBiometricOffer() {
    offerBiometrics = false
}

/** After a few passphrase unlocks with biometric unlock off, offers it once more. Never again after that. */
internal fun PasswordModel.remindAboutBiometrics() {
    val prefs = prefs()
    if (biometricEnabled || !appLockEnabled || prefs.getBoolean(PREF_BIOMETRIC_REMINDER_SHOWN, false)) return
    val unlocks = prefs.getInt(PREF_PASSPHRASE_UNLOCKS, 0) + 1
    val editor = prefs.edit().putInt(PREF_PASSPHRASE_UNLOCKS, unlocks)
    if (unlocks >= BIOMETRIC_REMINDER_UNLOCKS) {
        editor.putBoolean(PREF_BIOMETRIC_REMINDER_SHOWN, true)
        offerBiometrics = true
    }
    editor.apply()
}
