package app.localpassword

import android.app.Application
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.launch

// Settings, at the very bottom: delete this phone's vault and start again.

/** Whether what was typed is the word that confirms a deletion, in any letter case. */
internal fun confirmsDeletion(typed: String, word: String): Boolean = typed.trim().equals(word, ignoreCase = true)

/**
 * Deletes the vault, its backups and everything on this phone that belongs to it.
 *
 * It asks for no passphrase, only the typed word: uninstalling the app would delete the same
 * files. Exported files, copies in a sync folder and other devices are not touched.
 */
fun PasswordModel.deleteVault() {
    if (busy) return
    if (!hasVault()) {
        status = text(R.string.no_vault_to_delete)
        return
    }
    val app = getApplication<Application>()
    busy = true
    error = ""
    if (offerCode != null) cancelOffer()
    val wifi = wifiService
    ClipboardGuard.clearNow(app)
    closeOpenVault()
    // A new vault here is a new device to the others. A sync still running sees that its folder changed and stops.
    releaseFolder(folderSettings)
    storeFolderSettings(SyncSettings("", "", ""))
    syncFolderName = ""
    syncStatus = ""
    wifiSyncStatus = ""
    syncOtherPassphrase = false
    syncPeers = null
    syncLocked = emptyList()
    showDevices = false
    pendingForget.clear()
    viewModelScope.launch {
        try {
            val gone = writer.delete {
                wifi?.stop() // Again, and waited for: it must not store another device's copy after this.
                val vaultGone = VaultFileStore.delete(app)
                val copiesGone = wifiFolder().deleteRecursively()
                vaultGone && copiesGone
            }
            if (!gone) {
                error = text(R.string.vault_not_deleted_completely)
                return@launch
            }
            disableBiometric(announce = false)
            PasskeyUseNotes.clear(app)
            CrashDiagnostics.clear(diagnosticsFile())
            ActivityLog.clear(activityFile())
            refreshDiagnostics()
            // Choices such as the theme and auto-lock stay; what they remember of the old vault goes.
            prefs().edit {
                putBoolean(PasswordModel.PREF_APP_LOCK, false)
                remove(PasswordModel.PREF_PASSPHRASE_UNLOCKS)
                remove(PasswordModel.PREF_BIOMETRIC_REMINDER_SHOWN)
                remove(Checkup.PREF_LAST_COPY)
                remove(Checkup.PREF_SETUP_HIDDEN)
            }
            appLockEnabled = false
            appLocked = false
            lastCopy = ""
            setupHidden = false
            section = "saved"
            status = text(R.string.vault_deleted)
        } finally {
            busy = false
        }
    }
}

@Composable
internal fun DangerZone(model: PasswordModel, onExport: () -> Unit) {
    var asking by rememberSaveable { mutableStateOf(false) }
    SettingsCard(
        title = stringResource(R.string.danger_zone),
        description = stringResource(R.string.danger_zone_summary)
    ) {
        DeleteButton(stringResource(R.string.delete_vault), enabled = !model.busy, modifier = Modifier.fillMaxWidth()) {
            if (model.hasVault()) asking = true else model.status = model.text(R.string.no_vault_to_delete)
        }
    }
    if (asking) {
        DeleteVaultDialog(
            model,
            onExport = onExport,
            onCancel = { asking = false },
            onDelete = {
                asking = false
                model.deleteVault()
            }
        )
    }
}

@Composable
private fun DeleteButton(label: String, enabled: Boolean, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Button(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.heightIn(min = 48.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = MaterialTheme.colorScheme.error,
            contentColor = MaterialTheme.colorScheme.onError
        )
    ) { Text(label, style = MaterialTheme.typography.labelLarge) }
}

@Composable
private fun DeleteVaultDialog(model: PasswordModel, onExport: () -> Unit, onCancel: () -> Unit, onDelete: () -> Unit) {
    var typed by rememberSaveable { mutableStateOf("") }
    val word = stringResource(R.string.delete_word)
    FormDialog(
        onDismissRequest = onCancel,
        title = { Text(stringResource(R.string.delete_this_vault_for_good)) },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Text(stringResource(R.string.delete_vault_erases), color = MaterialTheme.colorScheme.error)
                Text(stringResource(R.string.before_you_go_on))
                Text("•  " + stringResource(R.string.delete_check_copy))
                Text("•  " + stringResource(R.string.delete_check_key))
                TextButton(onClick = onExport) { Text(stringResource(R.string.export_a_copy_first)) }
                val exported = stringResource(R.string.encrypted_vault_backup_written_keep_it)
                if (model.status == exported) {
                    Text(exported, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                }
                if (model.error.isNotEmpty()) {
                    Text(
                        model.error,
                        color = MaterialTheme.colorScheme.error,
                        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
                    )
                }
                Text(stringResource(R.string.delete_leaves_alone), color = MaterialTheme.colorScheme.onSurfaceVariant)
                OutlinedTextField(
                    value = typed,
                    onValueChange = { typed = it },
                    label = { Text(stringResource(R.string.type_word_to_confirm, word)) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(
                        capitalization = KeyboardCapitalization.Characters,
                        autoCorrectEnabled = false,
                        imeAction = ImeAction.Done
                    ),
                    modifier = Modifier.fillMaxWidth()
                )
            }
        },
        confirmButton = {
            DeleteButton(stringResource(R.string.delete_vault), enabled = confirmsDeletion(typed, word) && !model.busy, onClick = onDelete)
        },
        dismissButton = { TextButton(onClick = onCancel) { Text(stringResource(R.string.cancel)) } }
    )
}
