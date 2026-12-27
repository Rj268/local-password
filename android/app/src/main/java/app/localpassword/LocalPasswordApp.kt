@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package app.localpassword

import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.LocalActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextField
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.delay
import org.json.JSONObject

private val Green: Color @Composable get() = MaterialTheme.colorScheme.primary
private val Muted: Color @Composable get() = MaterialTheme.colorScheme.onSurfaceVariant
private val Line: Color @Composable get() = MaterialTheme.colorScheme.outlineVariant
private val Danger: Color @Composable get() = MaterialTheme.colorScheme.error

@Composable
fun LocalPasswordApp(model: PasswordModel = viewModel()) {
    LocalPasswordTheme(model.appearance) { LocalPasswordContent(model) }
}

@Composable
private fun LocalPasswordContent(model: PasswordModel) {
    val resources = LocalResources.current
    val context = LocalContext.current
    val activity = LocalActivity.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val page = MaterialTheme.colorScheme.background
    val ink = MaterialTheme.colorScheme.onSurface
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val enrollmentCipher = model.biometricEnrollmentCipher
    DisposableEffect(enrollmentCipher, activity) {
        val host = activity as? FragmentActivity
        val prompt = if (enrollmentCipher != null && host != null) {
            BiometricPrompt(
                host,
                ContextCompat.getMainExecutor(host),
                object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        model.completeBiometricEnrollment(result.cryptoObject?.cipher)
                    }
                    override fun onAuthenticationError(code: Int, message: CharSequence) {
                        if (model.biometricEnrollmentCipher !== enrollmentCipher) return
                        model.cancelBiometricEnrollment()
                        model.error = resources.getString(R.string.biometric_setup_cancelled_your_passphrase_still)
                    }
                }
            ).also {
                try {
                    it.authenticate(
                        BiometricPrompt.PromptInfo.Builder()
                            .setTitle(resources.getString(R.string.enable_biometric_unlock))
                            .setSubtitle(resources.getString(R.string.authorize_protection_of_your_vault_unlock))
                            .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                            .setNegativeButtonText(resources.getString(R.string.cancel))
                            .build(),
                        BiometricPrompt.CryptoObject(enrollmentCipher)
                    )
                } catch (_: Exception) {
                    model.cancelBiometricEnrollment()
                    model.error = resources.getString(R.string.biometric_setup_could_not_start_your)
                }
            }
        } else {
            null
        }
        onDispose { prompt?.cancelAuthentication() }
    }
    val disableCipher = model.biometricDisableCipher
    DisposableEffect(disableCipher, activity) {
        val host = activity as? FragmentActivity
        val prompt = if (disableCipher != null && host != null) {
            BiometricPrompt(
                host,
                ContextCompat.getMainExecutor(host),
                object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        model.completeBiometricDisable(result.cryptoObject?.cipher)
                    }
                    override fun onAuthenticationError(code: Int, message: CharSequence) {
                        if (model.biometricDisableCipher !== disableCipher) return
                        model.cancelBiometricDisable()
                    }
                }
            ).also {
                try {
                    it.authenticate(
                        BiometricPrompt.PromptInfo.Builder()
                            .setTitle(resources.getString(R.string.turn_off_biometric_unlock))
                            .setSubtitle(resources.getString(R.string.confirm_fingerprint_or_face))
                            .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                            .setNegativeButtonText(resources.getString(R.string.use_passphrase))
                            .build(),
                        BiometricPrompt.CryptoObject(disableCipher)
                    )
                } catch (_: Exception) {
                    model.cancelBiometricDisable()
                }
            }
        } else {
            null
        }
        onDispose { prompt?.cancelAuthentication() }
    }
    val importVault = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri: Uri? ->
        if (uri == null) return@rememberLauncherForActivityResult
        try {
            val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                ?: throw java.io.IOException(resources.getString(R.string.could_not_open_that_backup_file))
            model.beginVaultImport(bytes)
            bytes.fill(0)
        } catch (exc: Exception) {
            model.error = exc.message ?: resources.getString(R.string.could_not_read_that_backup_file)
        }
    }
    val importCsv = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri: Uri? ->
        if (uri == null) return@rememberLauncherForActivityResult
        try {
            val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                ?: throw java.io.IOException(resources.getString(R.string.could_not_open_that_csv_file))
            model.importCsv(Vault.csvText(bytes))
            bytes.fill(0)
        } catch (exc: Exception) {
            model.error = exc.message ?: resources.getString(R.string.could_not_read_that_csv_file)
        }
    }
    val launchCsvImport = { importCsv.launch(arrayOf("text/*", "text/csv", "*/*")) }
    val chooseSyncFolder = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri: Uri? ->
        if (uri != null) model.chooseSyncFolder(uri)
    }
    val joinSyncFolder = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri: Uri? ->
        if (uri != null) model.chooseJoinFolder(uri)
    }
    val launchJoin = { model.askJoinChoice = true }
    if (model.askJoinChoice) {
        JoinChoiceDialog(model) { joinSyncFolder.launch(null) }
    }
    if (model.askJoinWifi) {
        JoinWifiDialog(model)
    }
    val exportVault = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri: Uri? ->
        if (uri == null) return@rememberLauncherForActivityResult
        val bytes = model.exportBytes() ?: return@rememberLauncherForActivityResult
        try {
            val output = context.contentResolver.openOutputStream(uri)
                ?: throw java.io.IOException(resources.getString(R.string.could_not_open_the_selected_destination))
            output.use {
                it.write(bytes)
                it.flush()
            }
            model.status = resources.getString(R.string.encrypted_vault_backup_written_keep_it)
            model.error = ""
            model.noteCopyLeftDevice()
        } catch (exc: Exception) {
            model.error = exc.message ?: resources.getString(R.string.could_not_write_the_encrypted_vault)
        } finally {
            bytes.fill(0)
        }
    }
    val exportDiagnostics = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri: Uri? ->
        if (uri == null) return@rememberLauncherForActivityResult
        val text = model.diagnosticsExportText() ?: return@rememberLauncherForActivityResult
        try {
            val output = context.contentResolver.openOutputStream(uri)
                ?: throw java.io.IOException(resources.getString(R.string.could_not_open_the_selected_destination))
            output.use {
                it.write(text.toByteArray(Charsets.UTF_8))
                it.flush()
            }
            model.status = resources.getString(R.string.diagnostics_exported)
            model.error = ""
        } catch (exc: Exception) {
            model.error = resources.getString(R.string.could_not_write_diagnostics)
        }
    }
    var askCsvExport by remember { mutableStateOf(false) }
    var csvSpreadsheetSafe by remember { mutableStateOf(false) }
    val exportCsv = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/csv")) { uri: Uri? ->
        if (uri == null) return@rememberLauncherForActivityResult
        val text = model.exportCsvText(spreadsheetSafe = csvSpreadsheetSafe) ?: return@rememberLauncherForActivityResult
        val bytes = text.toByteArray(Charsets.UTF_8)
        try {
            val output = context.contentResolver.openOutputStream(uri)
                ?: throw java.io.IOException(resources.getString(R.string.could_not_open_the_selected_destination))
            output.use {
                it.write(bytes)
                it.flush()
            }
            model.status = resources.getString(R.string.plaintext_csv_exported_protect_the_file)
            model.error = ""
        } catch (exc: Exception) {
            model.error = exc.message ?: resources.getString(R.string.could_not_write_the_plaintext_csv)
        } finally {
            bytes.fill(0)
        }
    }

    DisposableEffect(lifecycleOwner, activity) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_STOP -> {
                    if (activity?.isChangingConfigurations != true) {
                        model.scheduleBackgroundLock()
                    }
                }

                Lifecycle.Event.ON_START -> {
                    model.cancelBackgroundLock()
                    model.refreshFromFile()
                    model.refreshAutofillEnabled()
                }

                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    val snackbar = remember { SnackbarHostState() }
    val savedName = model.savedNotice
    LaunchedEffect(savedName) {
        if (savedName == null) return@LaunchedEffect
        val result = snackbar.showSnackbar(
            message = resources.getString(R.string.saved_as, savedName),
            actionLabel = resources.getString(R.string.view),
            withDismissAction = true,
            duration = SnackbarDuration.Long
        )
        model.savedNotice = null
        if (result == SnackbarResult.ActionPerformed) {
            model.section = "saved"
            model.openEntry(savedName)
        }
    }

    // Messages pop up briefly at the bottom instead of staying under every page.
    val statusTick = model.statusTick
    LaunchedEffect(statusTick) {
        val message = model.status
        if (statusTick == 0 || message.isBlank() || model.appLocked) return@LaunchedEffect
        // The saved notice and the import report already say this.
        if (model.savedNotice != null || model.importReport.isNotEmpty()) return@LaunchedEffect
        // The open vault already shows it unlocked.
        if (message == resources.getString(R.string.unlocked)) return@LaunchedEffect
        snackbar.currentSnackbarData?.dismiss()
        snackbar.showSnackbar(
            message = message,
            withDismissAction = true,
            duration = if (message.length <= 60) SnackbarDuration.Short else SnackbarDuration.Long
        )
    }

    Surface(modifier = Modifier.fillMaxSize(), color = page) {
        if (model.appLocked) {
            AppLockPane(model, ink, muted)
        } else {
            AppShell(model.section, onSectionChange = {
                model.closeEntry()
                model.section = it
            }, detailKey = model.selectedEntryName, snackbarHostState = snackbar) {
                if (model.section == "create") {
                    CreatePane(model, onJoinDevices = launchJoin)
                } else if (model.section == "saved") {
                    SavedPane(model, onImportCsv = launchCsvImport, onJoinDevices = launchJoin)
                } else if (model.section == "checkup") {
                    CheckupPane(model, onImportCsv = launchCsvImport, onJoinDevices = launchJoin)
                } else {
                    SettingsPane(
                        model,
                        muted,
                        onImport = { importVault.launch(arrayOf("*/*")) },
                        onImportCsv = launchCsvImport,
                        onExportCsv = {
                            csvSpreadsheetSafe = false
                            askCsvExport = true
                        },
                        onExport = { exportVault.launch("saved.vault") },
                        onChooseSyncFolder = { chooseSyncFolder.launch(null) },
                        onJoinDevices = launchJoin,
                        onExportDiagnostics = { exportDiagnostics.launch("local-password-diagnostics.json") }
                    )
                }
                if (model.error.isNotEmpty()) {
                    Text(model.error, color = Danger, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                }
            }
        }
    }

    if (!model.appLocked) CodeScreens(model)
    if (model.askNewPassphrase) {
        PassphraseDialog(
            title = stringResource(R.string.choose_a_passphrase),
            body = stringResource(R.string.choose_a_passphrase_to_lock_saved),
            confirm = true,
            busy = model.busy,
            error = model.error,
            strength = model::passphraseStrength,
            onDismiss = model::cancelNewVault
        ) { phrase, again -> model.createVault(phrase, again) }
    }
    if (model.askUnlock) {
        PassphraseDialog(
            title = stringResource(R.string.unlock),
            body = stringResource(
                if (model.waitingCode == null) R.string.enter_the_passphrase_or_the_recovery else R.string.unlock_to_save_the_code
            ),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = {
                model.askUnlock = false
                model.dropWaitingCode()
            }
        ) { phrase, _ -> model.unlock(phrase, thenSave = model.section == "create" && model.current.isNotEmpty()) }
    }
    if (model.askChangeCurrent) {
        PassphraseDialog(
            title = stringResource(R.string.current_passphrase),
            body = stringResource(R.string.enter_the_current_passphrase_or_recovery),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = { model.cancelChangePassphrase() }
        ) { phrase, _ -> model.confirmChangeCurrent(phrase) }
    }
    if (model.askChangeNew) {
        PassphraseDialog(
            title = stringResource(R.string.new_passphrase),
            body = stringResource(R.string.choose_a_new_passphrase_a_new),
            confirm = true,
            busy = model.busy,
            error = model.error,
            strength = model::passphraseStrength,
            onDismiss = { model.cancelChangePassphrase() }
        ) { phrase, again -> model.confirmChangeNew(phrase, again) }
    }
    val offerCode = model.offerCode
    if (offerCode != null) {
        AlertDialog(
            onDismissRequest = { model.cancelOffer() },
            title = { Text(stringResource(if (model.offerForJoin) R.string.add_a_device else R.string.send_vault)) },
            text = {
                Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        stringResource(
                            when {
                                !model.offerForJoin -> R.string.on_the_other_device_choose_receive
                                model.offerWhere.isEmpty() -> R.string.add_device_code_text
                                else -> R.string.add_device_no_announce
                            }
                        )
                    )
                    Text(offerCode, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold, fontSize = 32.sp, color = Green)
                    if (model.offerWhere.isNotEmpty()) {
                        Text(stringResource(R.string.on_the_other_device_pick_this_address, model.offerWhere))
                    }
                    Text(stringResource(R.string.the_offer_lasts_two_minutes))
                }
            },
            confirmButton = {
                TextButton(onClick = { model.cancelOffer() }) { Text(stringResource(R.string.cancel)) }
            }
        )
    }
    if (model.showDevices) {
        DevicesDialog(model)
    }
    model.offerTimedOut?.let { reason ->
        AlertDialog(
            onDismissRequest = { model.offerTimedOut = null },
            title = { Text(stringResource(R.string.the_offer_timed_out)) },
            text = { Text(reason) },
            confirmButton = {
                TextButton(onClick = { model.offerTimedOut = null }) { Text(stringResource(R.string.close)) }
            }
        )
    }
    if (model.askReceive) {
        ReceiveDialog(model)
    }
    model.foundOffers?.let { found -> PickOfferDialog(model, found) }
    val importReport = model.importReport
    if (importReport.isNotEmpty() && model.recoveryKey == null && !model.askNewPassphrase) {
        AlertDialog(
            onDismissRequest = { model.dismissImportReport() },
            title = { Text(stringResource(R.string.import_report_title)) },
            text = {
                Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (model.status.isNotEmpty()) Text(model.status)
                    for (line in importReport) Text(line)
                }
            },
            confirmButton = {
                TextButton(onClick = { model.dismissImportReport() }) { Text(stringResource(R.string.close)) }
            }
        )
    }
    if (model.askImportOverwrite) {
        AlertDialog(
            onDismissRequest = { model.cancelVaultImport() },
            title = { Text(stringResource(if (model.importOffersMerge) R.string.import_vault else R.string.restore_backup)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
                    if (model.importOffersMerge) Text(stringResource(R.string.import_merge_keeps_everything))
                    Text(stringResource(R.string.import_replace_makes_it_this_vault))
                    Text(stringResource(R.string.import_backs_up_first))
                }
            },
            confirmButton = {
                if (model.importOffersMerge) {
                    TextButton(onClick = model::chooseVaultImportMerge) { Text(stringResource(R.string.merge)) }
                } else {
                    TextButton(onClick = model::confirmVaultImportReplacement) { Text(stringResource(R.string.replace_this_vault)) }
                }
            },
            dismissButton = {
                Row {
                    if (model.importOffersMerge) {
                        TextButton(onClick = model::confirmVaultImportReplacement) { Text(stringResource(R.string.replace_this_vault)) }
                    }
                    TextButton(onClick = model::cancelVaultImport) { Text(stringResource(R.string.cancel)) }
                }
            }
        )
    }
    if (model.askImportPassphrase) {
        PassphraseDialog(
            title = if (model.pendingImportSource == PasswordModel.IMPORT_FROM_TRANSFER) {
                stringResource(R.string.verify_received_vault)
            } else {
                stringResource(R.string.verify_backup)
            },
            body = stringResource(R.string.enter_the_passphrase_or_recovery_key),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = { if (!model.busy) model.cancelVaultImport() }
        ) { phrase, _ -> model.unlockImportedVault(phrase) }
    }
    if (model.joiningFolder.isNotEmpty()) {
        PassphraseDialog(
            title = stringResource(R.string.join_devices_passphrase_title),
            body = stringResource(R.string.join_devices_passphrase_body),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = { if (!model.busy) model.cancelJoinFolder() }
        ) { phrase, _ -> model.joinFolder(phrase) }
    }
    if (model.askJoinPassphrase) {
        PassphraseDialog(
            title = stringResource(R.string.other_device_passphrase),
            body = stringResource(R.string.other_device_passphrase_body),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = { model.cancelJoin() }
        ) { phrase, _ -> model.joinOtherDevice(phrase) }
    }
    if (askCsvExport) {
        AlertDialog(
            onDismissRequest = { askCsvExport = false },
            title = { Text(stringResource(R.string.export_passwords_as_plaintext_csv)) },
            text = {
                Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(stringResource(R.string.the_csv_file_is_not_encrypted))
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .toggleable(
                                value = csvSpreadsheetSafe,
                                role = Role.Checkbox,
                                onValueChange = { csvSpreadsheetSafe = it }
                            ),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Checkbox(checked = csvSpreadsheetSafe, onCheckedChange = null)
                        Text(stringResource(R.string.safe_to_open_in_a_spreadsheet))
                    }
                    Text(
                        stringResource(R.string.puts_an_apostrophe_before_formula_cells),
                        style = MaterialTheme.typography.bodySmall
                    )
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    askCsvExport = false
                    exportCsv.launch("local-password.csv")
                }) { Text(stringResource(R.string.export_action)) }
            },
            dismissButton = {
                TextButton(onClick = { askCsvExport = false }) { Text(stringResource(R.string.cancel)) }
            }
        )
    }
    if (model.pendingJoin != null) {
        AlertDialog(
            onDismissRequest = { model.cancelJoin() },
            title = { Text(stringResource(R.string.use_other_passphrase_confirm_title)) },
            text = {
                Text(
                    stringResource(
                        if (model.pendingJoinReceived) {
                            R.string.use_received_passphrase_confirm_body
                        } else {
                            R.string.use_other_passphrase_confirm_body
                        }
                    )
                )
            },
            confirmButton = {
                TextButton(onClick = model::confirmJoin) { Text(stringResource(R.string.continue_action)) }
            },
            dismissButton = {
                TextButton(onClick = model::cancelJoin) { Text(stringResource(R.string.cancel)) }
            }
        )
    }
    if (model.askIncomingPassphrase) {
        PassphraseDialog(
            title = stringResource(R.string.other_vault),
            body = stringResource(R.string.this_vault_uses_a_different_passphrase_2),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = { model.dismissIncoming() }
        ) { phrase, _ -> model.mergeWithIncomingPassphrase(phrase) }
    }
    val recovery = model.recoveryKey
    val checkPositions = model.recoveryCheckPositions
    if (model.offerBiometrics && recovery == null) {
        val canOfferBiometric = remember(context) {
            BiometricManager.from(context).canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) ==
                BiometricManager.BIOMETRIC_SUCCESS
        }
        if (canOfferBiometric) {
            AlertDialog(
                onDismissRequest = model::declineBiometricOffer,
                title = { Text(stringResource(R.string.unlock_with_fingerprint_or_face)) },
                text = { Text(stringResource(R.string.unlock_with_fingerprint_or_face_detail)) },
                confirmButton = {
                    TextButton(onClick = model::acceptBiometricOffer) { Text(stringResource(R.string.turn_on)) }
                },
                dismissButton = {
                    TextButton(onClick = model::declineBiometricOffer) { Text(stringResource(R.string.not_now)) }
                }
            )
        } else {
            LaunchedEffect(Unit) { model.declineBiometricOffer() }
        }
    }
    if (recovery != null && checkPositions == null) {
        AlertDialog(
            onDismissRequest = {},
            title = { Text(stringResource(R.string.write_down_this_recovery_key)) },
            text = {
                Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        recovery,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        fontSize = 16.sp
                    )
                    Text(
                        stringResource(R.string.it_opens_your_saved_passwords_if),
                        color = Muted
                    )
                }
            },
            confirmButton = {
                TextButton(onClick = model::startRecoveryCheck) { Text(stringResource(R.string.next)) }
            },
            dismissButton = {
                TextButton(onClick = { model.copy(recovery) }) { Text(stringResource(R.string.copy)) }
            }
        )
    }
    if (recovery != null && checkPositions != null) {
        val answers = remember(checkPositions) { mutableStateListOf(*Array(checkPositions.size) { "" }) }
        AlertDialog(
            onDismissRequest = {},
            title = { Text(stringResource(R.string.check_your_recovery_key)) },
            text = {
                Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(RecoveryCheck.prompt(checkPositions))
                    checkPositions.forEachIndexed { index, position ->
                        OutlinedTextField(
                            value = answers[index],
                            onValueChange = { answers[index] = it },
                            label = { Text(stringResource(R.string.word, position + 1)) },
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(
                                autoCorrectEnabled = false,
                                keyboardType = KeyboardType.Password,
                                imeAction = if (index == checkPositions.lastIndex) ImeAction.Done else ImeAction.Next
                            ),
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                    if (model.recoveryCheckError.isNotEmpty()) {
                        Text(model.recoveryCheckError, color = Danger, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { model.confirmRecoveryWords(answers.toList()) }) { Text(stringResource(R.string.confirm)) }
            },
            dismissButton = {
                TextButton(onClick = model::showRecoveryKeyAgain) { Text(stringResource(R.string.show_key_again)) }
            }
        )
    }
    if (model.askEnableBiometric) {
        PassphraseDialog(
            title = stringResource(R.string.enable_biometric_unlock),
            body = stringResource(R.string.enter_your_passphrase_or_recovery_key),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = { model.askEnableBiometric = false }
        ) { phrase, _ -> model.confirmEnableBiometric(phrase) }
    }
    if (model.askDisableBiometric) {
        PassphraseDialog(
            title = stringResource(R.string.turn_off_biometric_unlock),
            body = stringResource(R.string.enter_your_passphrase_to_turn_off),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = { model.keepBiometric() }
        ) { phrase, _ -> model.confirmDisableBiometric(phrase) }
    }
    if (model.askEnableAppLock) {
        PassphraseDialog(
            title = stringResource(R.string.turn_on_app_lock),
            body = stringResource(R.string.enter_your_vault_passphrase_or_recovery),
            confirm = false,
            busy = model.busy,
            error = model.error,
            onDismiss = { model.askEnableAppLock = false }
        ) { phrase, _ -> model.confirmEnableAppLock(phrase) }
    }
}

@Composable
private fun AppLockPane(model: PasswordModel, ink: Color, muted: Color) {
    val resources = LocalResources.current
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val activity = LocalActivity.current as? FragmentActivity
    val canBiometric = remember(context) {
        val manager = BiometricManager.from(context)
        manager.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) == BiometricManager.BIOMETRIC_SUCCESS
    }
    val biometricReady = canBiometric && model.hasBiometricSecret()
    val windowFocused = LocalWindowInfo.current.isWindowFocused
    var resumed by remember(lifecycleOwner) {
        mutableStateOf(lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED))
    }
    var phrase by remember { mutableStateOf("") }
    var showPassphrase by remember { mutableStateOf(!biometricReady) }
    var biometricPrompted by remember { mutableStateOf(false) }
    var activePrompt by remember { mutableStateOf<BiometricPrompt?>(null) }
    var promptGeneration by remember { mutableIntStateOf(0) }

    fun promptBiometric() {
        if (!lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED) ||
            activePrompt != null || model.busy
        ) {
            return
        }
        val host = activity ?: return
        biometricPrompted = true
        val generation = ++promptGeneration
        val cipher = model.prepareBiometricUnlock()
        if (cipher == null) {
            showPassphrase = true
            return
        }
        val executor = ContextCompat.getMainExecutor(host)
        val prompt = BiometricPrompt(
            host,
            executor,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    if (generation != promptGeneration) return
                    activePrompt = null
                    if (!model.unlockWithBiometricSecret(result.cryptoObject?.cipher)) showPassphrase = true
                }

                override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                    if (generation != promptGeneration) return
                    activePrompt = null
                    if (errorCode == BiometricPrompt.ERROR_NEGATIVE_BUTTON ||
                        errorCode == BiometricPrompt.ERROR_USER_CANCELED ||
                        errorCode == BiometricPrompt.ERROR_CANCELED
                    ) {
                        showPassphrase = true
                        return
                    }
                    model.error = errString.toString()
                    showPassphrase = true
                }
            }
        )
        activePrompt = prompt
        try {
            prompt.authenticate(
                BiometricPrompt.PromptInfo.Builder()
                    .setTitle(resources.getString(R.string.unlock_local_password))
                    .setSubtitle(resources.getString(R.string.confirm_fingerprint_or_face))
                    .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                    .setNegativeButtonText(resources.getString(R.string.use_passphrase))
                    .build(),
                BiometricPrompt.CryptoObject(cipher)
            )
        } catch (_: Exception) {
            activePrompt = null
            showPassphrase = true
            model.error = resources.getString(R.string.biometric_unlock_could_not_start_use)
        }
    }

    DisposableEffect(lifecycleOwner, biometricReady) {
        // Recents can pause the Activity without stopping it. Reset the attempt
        // on pause as well, but launch only after resume and window focus settle.
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> {
                    resumed = true
                }

                Lifecycle.Event.ON_PAUSE, Lifecycle.Event.ON_STOP -> {
                    resumed = false
                    promptGeneration++
                    activePrompt?.cancelAuthentication()
                    activePrompt = null
                    biometricPrompted = false
                }

                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
            promptGeneration++
            activePrompt?.cancelAuthentication()
            activePrompt = null
        }
    }

    LaunchedEffect(resumed, windowFocused, biometricReady, model.busy, biometricPrompted) {
        if (resumed && windowFocused && biometricReady && !model.busy && !biometricPrompted) {
            // The Recents transition may resume us before the app owns the window.
            // Losing focus cancels this pending launch, not an active system prompt.
            kotlinx.coroutines.delay(200)
            promptBiometric()
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 40.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text(
                stringResource(R.string.on_this_phone),
                color = Green,
                fontWeight = FontWeight.Bold,
                fontSize = 11.sp,
                letterSpacing = 1.5.sp
            )
            Text(stringResource(R.string.local_password), color = ink, fontWeight = FontWeight.Bold, fontSize = 32.sp)
        }
        ScreenSurface {
            Text(stringResource(R.string.unlock), color = ink, fontWeight = FontWeight.Bold, fontSize = 24.sp)
            if (biometricReady) {
                Text(stringResource(R.string.use_biometrics_to_open_passphrase_is), color = muted)
                PrimaryActionButton(stringResource(R.string.unlock_with_biometrics), model.busy, fillMaxWidth = true) {
                    promptBiometric()
                }
                TextButton(
                    onClick = { showPassphrase = !showPassphrase },
                    enabled = !model.busy,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        if (showPassphrase) stringResource(R.string.hide_passphrase) else stringResource(R.string.use_passphrase_instead),
                        color = Green,
                        fontWeight = FontWeight.Bold
                    )
                }
            } else {
                Text(stringResource(R.string.enter_your_passphrase_or_recovery_key_2), color = muted)
            }
            if (showPassphrase || !biometricReady) {
                OutlinedTextField(
                    value = phrase,
                    onValueChange = { phrase = it },
                    label = { Text(stringResource(R.string.passphrase_or_recovery_key)) },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    modifier = Modifier.fillMaxWidth()
                )
                PrimaryActionButton(
                    if (biometricReady) stringResource(R.string.unlock_with_passphrase) else stringResource(R.string.unlock),
                    model.busy,
                    fillMaxWidth = true
                ) {
                    model.unlock(phrase, thenSave = false)
                }
            }
            if (model.error.isNotEmpty()) {
                Text(model.error, color = Danger, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            }
            Text(model.status, color = muted, fontSize = 13.sp)
        }
    }
}

/** A login's date in this phone's own date format, such as "Nov 20, 2026"; the stored text if it can't be read. */
internal fun displayDay(stamp: String): String {
    val day = Vault.stampDate(stamp)
    if (day.isEmpty()) return ""
    return try {
        java.time.LocalDate.parse(day).format(
            java.time.format.DateTimeFormatter.ofLocalizedDate(java.time.format.FormatStyle.MEDIUM)
        )
    } catch (_: java.time.format.DateTimeParseException) {
        day
    }
}

/** One labelled line in a login's details: the label small above the value, with an optional button on the right. */
@Composable
private fun DetailField(label: String, trailing: (@Composable () -> Unit)? = null, value: @Composable () -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            value()
        }
        trailing?.invoke()
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CredentialDetailsContent(model: PasswordModel, item: SavedPassword, ink: Color, muted: Color) {
    val resources = LocalResources.current
    var manage by remember(item.name) { mutableStateOf(false) }
    val words = RecoveryWords.isRecoveryWords(item)
    val passkeyOnly = !words && Passkeys.isPasskeyOnly(item)
    val noPassword = passkeyOnly || (!words && SignIn.isCodeOnly(item))
    val revealed = model.revealed == item.name
    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(AppSpacing.medium)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                item.name,
                style = MaterialTheme.typography.titleLarge,
                color = ink,
                modifier = Modifier.weight(1f).semantics { heading() }
            )
            if (item.favorite) {
                Text("★", style = MaterialTheme.typography.titleLarge, color = Green, modifier = Modifier.clearAndSetSemantics { })
            }
        }
        if (item.archived) Text(stringResource(R.string.archived_2), color = muted)
        if (!words && !noPassword) {
            listOf(model.strengthWarning(item), model.reuseWarning(item), model.staleWarning(item), model.breachWarning(item))
                .filter { it.isNotEmpty() }
                .forEach { Text(it, color = Danger, style = MaterialTheme.typography.bodyMedium) }
        }
        if (!words && item.username.isNotBlank()) {
            DetailField(
                stringResource(R.string.username),
                trailing = {
                    TextButton(
                        onClick = { model.copySavedSecret(item, item.username) },
                        modifier = Modifier.semantics { contentDescription = resources.getString(R.string.copy_username) }
                    ) { Text(stringResource(R.string.copy)) }
                }
            ) { Text(item.username, color = ink, style = MaterialTheme.typography.bodyLarge) }
        }
        if (item.url.isNotBlank()) {
            DetailField(
                stringResource(R.string.website),
                trailing = if (Vault.browseableUrl(item.url) != null) {
                    { TextButton(onClick = { model.openUrl(item.url) }) { Text(stringResource(R.string.open_url)) } }
                } else {
                    null
                }
            ) { Text(item.url, color = ink, style = MaterialTheme.typography.bodyLarge) }
        }
        if (item.category.isNotBlank()) {
            DetailField(stringResource(R.string.category)) {
                Text(item.category, color = ink, style = MaterialTheme.typography.bodyLarge)
            }
        }
        DetailField(stringResource(if (words) R.string.recovery_words else R.string.password)) {
            when {
                passkeyOnly -> Text(stringResource(R.string.no_password_signs_in_with_a_passkey), color = muted)

                noPassword -> Text(stringResource(R.string.no_password_only_a_code), color = muted)

                revealed && words -> NumberedWords(item.password, ink)

                revealed -> SelectionContainer { Text(item.password, color = ink, fontFamily = FontFamily.Monospace) }

                else -> {
                    val hidden = resources.getString(if (words) R.string.recovery_words_hidden else R.string.password_hidden)
                    val shown = if (words) {
                        val count = RecoveryWords.words(item.password).size
                        pluralStringResource(R.plurals.recovery_words_count, count, count)
                    } else {
                        "••••••••••••"
                    }
                    Text(
                        shown,
                        color = muted,
                        fontFamily = if (words) null else FontFamily.Monospace,
                        modifier = Modifier.semantics { contentDescription = hidden }
                    )
                }
            }
        }
        if (!noPassword) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
                Button(onClick = { model.copySavedSecret(item, item.password) }) { Text(stringResource(R.string.copy)) }
                OutlinedButton(onClick = { model.revealed = if (revealed) null else item.name }) {
                    Text(stringResource(if (revealed) R.string.hide else R.string.show))
                }
            }
        }
        if (!words && Totp.text(item).isNotEmpty()) {
            OneTimeCode(model, item, ink)
        }
        if (!words) {
            Passkeys.passkeysOf(item.extras).forEach { passkey -> PasskeyRow(model, item, passkey, ink, muted) }
        }
        if (item.notes.isNotBlank()) {
            DetailField(stringResource(R.string.notes)) { Text(item.notes, color = ink) }
        }
        displayDay(item.created).takeIf { it.isNotEmpty() }?.let { day ->
            DetailField(stringResource(R.string.created)) { Text(day, color = ink) }
        }
        displayDay(item.modified).takeIf { it.isNotEmpty() }?.let { day ->
            DetailField(stringResource(R.string.changed)) { Text(day, color = ink) }
        }
        DetailField(stringResource(R.string.last_used)) {
            Text(displayDay(item.lastUsed).ifEmpty { stringResource(R.string.passkey_not_used_yet) }, color = ink)
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
            OutlinedButton(onClick = { model.beginEdit(item) }) { Text(stringResource(R.string.edit)) }
            Box {
                OutlinedButton(onClick = { manage = true }) { Text(stringResource(R.string.manage_entry) + " ▾") }
                DropdownMenu(expanded = manage, onDismissRequest = { manage = false }) {
                    fun pick(action: () -> Unit) {
                        manage = false
                        action()
                    }
                    val loginText = if (noPassword) "" else Vault.loginCopyText(item)
                    if (loginText.isNotEmpty()) {
                        DropdownMenuItem(
                            text = { Text(stringResource(R.string.copy_login)) },
                            onClick = { pick { model.copySavedSecret(item, loginText) } }
                        )
                    }
                    Vault.optionalCopyFields(item).forEach { (label, value) ->
                        DropdownMenuItem(
                            text = { Text(stringResource(if (label == "Copy URL") R.string.copy_url else R.string.copy_notes)) },
                            onClick = { pick { model.copySavedSecret(item, value) } }
                        )
                    }
                    if (!words && !noPassword) {
                        DropdownMenuItem(text = {
                            Text(stringResource(R.string.replace))
                        }, onClick = { pick { model.requestReplace(item) } })
                    }
                    if (item.history.isNotEmpty()) {
                        DropdownMenuItem(
                            text = { Text(stringResource(R.string.previous, item.history.size)) },
                            onClick = { pick { model.showHistory(item) } }
                        )
                    }
                    DropdownMenuItem(
                        text = { Text(stringResource(if (item.favorite) R.string.unfavorite else R.string.favorite)) },
                        enabled = !model.busy,
                        onClick = { pick { model.toggleFavorite(item) } }
                    )
                    DropdownMenuItem(
                        text = { Text(stringResource(if (item.archived) R.string.unarchive else R.string.archive)) },
                        enabled = !model.busy,
                        onClick = { pick { model.toggleArchived(item) } }
                    )
                    if (!passkeyOnly) {
                        DropdownMenuItem(
                            text = { Text(stringResource(R.string.duplicate)) },
                            enabled = !model.busy,
                            onClick = { pick { model.duplicateEntry(item) } }
                        )
                    }
                    HorizontalDivider()
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.remove_entry), color = Danger) },
                        enabled = !model.busy,
                        onClick = { pick { model.requestRemove(item) } }
                    )
                }
            }
        }
    }
}

/** One saved passkey in a login's details: its account, site and dates, and a Delete passkey button. */
@Composable
private fun PasskeyRow(model: PasswordModel, item: SavedPassword, passkey: JSONObject, ink: Color, muted: Color) {
    val account = passkeyAccount(passkey)
    val site = passkey.optString("rp_id")
    val spoken = stringResource(R.string.delete_passkey_for, account, site)
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(stringResource(R.string.passkey_account_on_site, account, site), color = ink)
        Text(passkeyDates(passkey), color = muted, fontSize = 12.sp)
        TextButton(
            onClick = { model.requestDeletePasskey(item, passkey.optString("credential_id")) },
            enabled = !model.busy,
            modifier = Modifier.semantics { contentDescription = spoken }
        ) { Text(stringResource(R.string.delete_passkey), color = Danger) }
    }
}

@Composable
private fun passkeyAccount(passkey: JSONObject): String = passkey.optString("user_name").ifEmpty {
    passkey.optString("user_display_name")
}.ifEmpty { stringResource(R.string.passkey_no_account_name) }

@Composable
private fun passkeyDates(passkey: JSONObject): String {
    val created = displayDay(passkey.optString("created"))
    val used = displayDay(passkey.optString("last_used"))
    return listOfNotNull(
        if (created.isNotEmpty()) stringResource(R.string.passkey_created, created) else null,
        if (used.isNotEmpty()) stringResource(R.string.passkey_last_used, used) else stringResource(R.string.passkey_not_used_yet)
    ).joinToString("\n")
}

/** Recovery words in two numbered columns, read down then across. */
@Composable
private fun NumberedWords(stored: String, ink: Color) {
    val lines = RecoveryWords.numbered(stored)
    val half = (lines.size + 1) / 2
    SelectionContainer {
        Row(horizontalArrangement = Arrangement.spacedBy(24.dp)) {
            listOf(lines.take(half), lines.drop(half)).filter { it.isNotEmpty() }.forEach { column ->
                Column {
                    column.forEach { Text(it, color = ink, fontFamily = FontFamily.Monospace) }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun OneTimeCode(model: PasswordModel, item: SavedPassword, ink: Color) {
    val config = remember(item) { Totp.of(item) }
    if (config == null) {
        Text(stringResource(R.string.the_two_factor_key_could_not_be_read), color = Danger, fontSize = 13.sp)
        return
    }
    val (code, left) = Totp.code(config, rememberSeconds())
    val copyLabel = stringResource(R.string.copy_one_time_code_for, item.name)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.Center) {
        Text(
            pluralStringResource(R.plurals.one_time_code_changes_in, left, Totp.grouped(code), left),
            color = ink,
            fontFamily = FontFamily.Monospace,
            modifier = Modifier.align(Alignment.CenterVertically)
        )
        TextButton(onClick = { model.copySavedSecret(item, code) }, modifier = Modifier.semantics { contentDescription = copyLabel }) {
            Text(stringResource(R.string.copy_code), color = Green)
        }
    }
}

@Composable
fun SavedPaneDialogs(model: PasswordModel, muted: Color, ink: Color) {
    model.pendingPasskeyDelete?.let { (name, credentialId) ->
        val item = model.saved.firstOrNull { it.name == name }
        val passkey = item?.let { entry -> Passkeys.passkeysOf(entry.extras).firstOrNull { it.optString("credential_id") == credentialId } }
        if (item == null || passkey == null) {
            LaunchedEffect(name, credentialId) { model.cancelDeletePasskey() }
        } else {
            val removesLogin =
                item.password.isEmpty() && Passkeys.passkeysOf(item.extras).size == 1 && !SignIn.hasCode(item.extras)
            AlertDialog(
                onDismissRequest = { model.cancelDeletePasskey() },
                title = { Text(stringResource(R.string.delete_this_passkey)) },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(stringResource(R.string.delete_passkey_explanation, passkeyAccount(passkey), passkey.optString("rp_id")))
                        if (removesLogin) Text(stringResource(R.string.delete_passkey_removes_login, item.name))
                    }
                },
                confirmButton = {
                    TextButton(onClick = { model.confirmDeletePasskey() }, enabled = !model.busy) {
                        Text(stringResource(R.string.delete_passkey), color = Danger)
                    }
                },
                dismissButton = { TextButton(onClick = { model.cancelDeletePasskey() }) { Text(stringResource(R.string.cancel)) } }
            )
        }
    }
    model.historyFor?.let { item ->
        var restoreIndex by remember(item) { mutableStateOf<Int?>(null) }
        if (restoreIndex != null) {
            AlertDialog(
                onDismissRequest = { restoreIndex = null },
                title = { Text(stringResource(R.string.restore_previous_password)) },
                text = { Text(stringResource(R.string.this_changes_the_saved_password_for, item.name)) },
                confirmButton = {
                    TextButton(enabled = !model.busy, onClick = {
                        restoreIndex?.let(model::restorePrevious)
                        restoreIndex = null
                    }) { Text(stringResource(R.string.restore_in_vault)) }
                },
                dismissButton = { TextButton(onClick = { restoreIndex = null }) { Text(stringResource(R.string.cancel)) } }
            )
        } else {
            AlertDialog(
                onDismissRequest = { model.cancelHistory() },
                title = { Text(stringResource(R.string.previous_passwords)) },
                text = {
                    Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(
                            stringResource(R.string.earlier_passwords_for_copy_one_or, item.name, Vault.MAX_PASSWORD_HISTORY),
                            color = muted
                        )
                        item.history.forEachIndexed { index, revision ->
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(
                                    if (revision.replacedAt.isNotEmpty()) {
                                        stringResource(R.string.replaced, revision.replacedAt)
                                    } else {
                                        stringResource(R.string.previous_2, index + 1)
                                    },
                                    color = ink,
                                    modifier = Modifier.weight(1f),
                                    fontSize = 13.sp
                                )
                                TextButton(onClick = { model.copyPrevious(revision.password) }) {
                                    Text(stringResource(R.string.copy))
                                }
                                TextButton(onClick = { restoreIndex = index }, enabled = !model.busy) {
                                    Text(stringResource(R.string.restore))
                                }
                            }
                        }
                    }
                },
                confirmButton = {
                    TextButton(onClick = { model.cancelHistory() }) { Text(stringResource(R.string.close)) }
                }
            )
        }
    }
    model.pendingRemove?.let { item ->
        AlertDialog(
            onDismissRequest = { model.cancelRemove() },
            title = { Text(stringResource(R.string.remove_saved_password)) },
            text = { Text(stringResource(R.string.remove_from_this_phone_you_can, item.name)) },
            confirmButton = {
                TextButton(onClick = { model.confirmRemove() }) { Text(stringResource(R.string.remove), color = Danger) }
            },
            dismissButton = {
                TextButton(onClick = { model.cancelRemove() }) { Text(stringResource(R.string.cancel)) }
            }
        )
    }
    model.pendingReplace?.let { item ->
        val strength = model.strengthWarning(item)
        val reuse = model.reuseWarning(item)
        val reason = listOf(model.breachWarning(item), strength, reuse).filter { it.isNotEmpty() }.joinToString(" ")
        AlertDialog(
            onDismissRequest = { model.cancelReplace() },
            title = { Text(stringResource(R.string.replace_password)) },
            text = {
                Text(
                    stringResource(R.string.replace_the_password_for_with_a, item.name) +
                        (if (reason.isNotEmpty()) " $reason" else "") +
                        stringResource(R.string.the_new_password_is_saved_and)
                )
            },
            confirmButton = {
                TextButton(onClick = { model.confirmReplace() }, enabled = !model.busy) {
                    Text(stringResource(R.string.replace))
                }
            },
            dismissButton = {
                TextButton(onClick = { model.cancelReplace() }) { Text(stringResource(R.string.cancel)) }
            }
        )
    }
    model.editing?.let { item ->
        if (RecoveryWords.isRecoveryWords(item)) {
            RecoveryWordsDialog(
                item = item,
                busy = model.busy,
                error = model.error,
                onCancel = { model.cancelEdit() },
                onSave = { name, words, category, notes, favorite, archived ->
                    model.saveRecoveryWordsEdit(name, words, category, notes, favorite, archived)
                }
            )
        } else {
            EditEntryDialog(
                item = item,
                categories = Vault.categoryChoices(model.saved),
                busy = model.busy,
                error = model.error,
                onCancel = { model.cancelEdit() },
                onSave = { model.saveEdit(it) }
            )
        }
    }
    if (model.addingWords) {
        RecoveryWordsDialog(
            item = null,
            busy = model.busy,
            error = model.error,
            onCancel = { model.addingWords = false },
            onSave = { name, words, category, notes, _, _ -> model.addRecoveryWords(name, words, category, notes) }
        )
    }
}

/** Name, the words in order, category and notes for a recovery words entry; [item] is null when adding one. */
@Composable
private fun RecoveryWordsDialog(
    item: SavedPassword?,
    busy: Boolean,
    error: String,
    onCancel: () -> Unit,
    onSave: (name: String, words: String, category: String, notes: String, favorite: Boolean, archived: Boolean) -> Unit
) {
    var name by remember(item) { mutableStateOf(item?.name.orEmpty()) }
    var words by remember(item) { mutableStateOf(item?.password.orEmpty()) }
    var category by remember(item) { mutableStateOf(item?.category.orEmpty()) }
    var notes by remember(item) { mutableStateOf(item?.notes.orEmpty()) }
    var favorite by remember(item) { mutableStateOf(item?.favorite ?: false) }
    var archived by remember(item) { mutableStateOf(item?.archived ?: false) }
    val count = try {
        RecoveryWords.words(RecoveryWords.clean(words)).size
    } catch (_: VaultException) {
        0
    }
    FormDialog(
        onDismissRequest = onCancel,
        title = { Text(stringResource(if (item == null) R.string.add_recovery_words else R.string.edit_recovery_words)) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text(stringResource(R.string.name)) },
                    placeholder = { Text(stringResource(R.string.recovery_words_name_hint)) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = words,
                    onValueChange = { words = it },
                    label = { Text(stringResource(R.string.recovery_words)) },
                    supportingText = { Text(pluralStringResource(R.plurals.word_count, count, count)) },
                    minLines = 3,
                    keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Password),
                    modifier = Modifier.fillMaxWidth()
                )
                Text(stringResource(R.string.recovery_words_hint), color = Muted, fontSize = 13.sp)
                OutlinedTextField(value = category, onValueChange = {
                    category = it
                }, label = { Text(stringResource(R.string.category)) }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = notes, onValueChange = {
                    notes = it
                }, label = { Text(stringResource(R.string.notes)) }, modifier = Modifier.fillMaxWidth())
                if (item != null) {
                    TextButton(onClick = { favorite = !favorite }) {
                        Text(
                            if (favorite) stringResource(R.string.favorite_on) else stringResource(R.string.favorite_off),
                            color = if (favorite) Green else Muted
                        )
                    }
                    TextButton(onClick = { archived = !archived }) {
                        Text(
                            if (archived) stringResource(R.string.archived_on) else stringResource(R.string.archived_off),
                            color = if (archived) Green else Muted
                        )
                    }
                }
                if (error.isNotEmpty()) {
                    Text(error, color = Danger)
                }
            }
        },
        confirmButton = {
            TextButton(enabled = !busy, onClick = { onSave(name, words, category, notes, favorite, archived) }) {
                Text(stringResource(R.string.save))
            }
        },
        dismissButton = {
            TextButton(onClick = onCancel, enabled = !busy) { Text(stringResource(R.string.cancel)) }
        }
    )
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun EditEntryDialog(
    item: SavedPassword,
    categories: List<String>,
    busy: Boolean,
    error: String,
    onCancel: () -> Unit,
    onSave: (SavedPassword) -> Unit
) {
    var name by remember(item) { mutableStateOf(item.name) }
    var username by remember(item) { mutableStateOf(item.username) }
    var url by remember(item) { mutableStateOf(item.url) }
    var password by remember(item) { mutableStateOf(item.password) }
    var category by remember(item) { mutableStateOf(item.category) }
    var notes by remember(item) { mutableStateOf(item.notes) }
    var favorite by remember(item) { mutableStateOf(item.favorite) }
    var archived by remember(item) { mutableStateOf(item.archived) }
    var totp by remember(item) { mutableStateOf(Totp.text(item)) }
    var showPassword by remember(item) { mutableStateOf(false) }
    val history = item.history
    val passkeyCount = Passkeys.passkeysOf(item.extras).size
    FormDialog(
        onDismissRequest = onCancel,
        title = { Text(stringResource(R.string.edit_saved_password)) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(value = name, onValueChange = {
                    name = it
                }, label = { Text(stringResource(R.string.name)) }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = username, onValueChange = {
                    username = it
                }, label = { Text(stringResource(R.string.username)) }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = url, onValueChange = {
                    url = it
                }, label = { Text(stringResource(R.string.url)) }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it },
                    label = { Text(stringResource(R.string.password)) },
                    supportingText = when {
                        passkeyCount > 0 -> {
                            { Text(pluralStringResource(R.plurals.login_has_passkeys_hint, passkeyCount, passkeyCount)) }
                        }

                        totp.isNotBlank() -> {
                            { Text(stringResource(R.string.login_has_a_code_hint)) }
                        }

                        else -> null
                    },
                    singleLine = true,
                    visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
                    modifier = Modifier.fillMaxWidth()
                )
                TextButton(onClick = {
                    showPassword = !showPassword
                }) { Text(if (showPassword) stringResource(R.string.hide_password) else stringResource(R.string.show_password)) }
                OutlinedTextField(value = category, onValueChange = {
                    category = it
                }, label = { Text(stringResource(R.string.category)) }, singleLine = true, modifier = Modifier.fillMaxWidth())
                FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    categories.forEach { label ->
                        TextButton(onClick = { category = label }, enabled = !busy) {
                            Text(label, color = Green, fontSize = 12.sp)
                        }
                    }
                }
                OutlinedTextField(value = notes, onValueChange = {
                    notes = it
                }, label = { Text(stringResource(R.string.notes)) }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(
                    value = totp,
                    onValueChange = { totp = it.takeCharacters(Totp.MAX_LENGTH) },
                    label = { Text(stringResource(R.string.two_factor_key_totp)) },
                    supportingText = { Text(stringResource(R.string.two_factor_key_hint)) },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    modifier = Modifier.fillMaxWidth()
                )
                TextButton(onClick = { favorite = !favorite }) {
                    Text(
                        if (favorite) stringResource(R.string.favorite_on) else stringResource(R.string.favorite_off),
                        color = if (favorite) Green else Muted
                    )
                }
                TextButton(onClick = { archived = !archived }) {
                    Text(
                        if (archived) stringResource(R.string.archived_on) else stringResource(R.string.archived_off),
                        color = if (archived) Green else Muted
                    )
                }
                if (error.isNotEmpty()) {
                    Text(error, color = Danger)
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = !busy,
                onClick = {
                    onSave(
                        item.copy(
                            name = name,
                            username = username,
                            url = url,
                            password = password,
                            category = category,
                            notes = notes,
                            favorite = favorite,
                            archived = archived,
                            history = history,
                            extras = item.extras + (Totp.KEY to totp)
                        )
                    )
                }
            ) { Text(stringResource(R.string.save)) }
        },
        dismissButton = {
            TextButton(onClick = onCancel, enabled = !busy) { Text(stringResource(R.string.cancel)) }
        }
    )
}

@OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
private fun SettingsPane(
    model: PasswordModel,
    muted: Color,
    onImport: () -> Unit,
    onImportCsv: () -> Unit,
    onExportCsv: () -> Unit,
    onExport: () -> Unit,
    onChooseSyncFolder: () -> Unit,
    onJoinDevices: () -> Unit,
    onExportDiagnostics: () -> Unit
) {
    val resources = LocalResources.current
    val context = LocalContext.current
    var showPrivacy by remember { mutableStateOf(false) }
    if (showPrivacy) {
        val policy = remember { context.assets.open("privacy-android.txt").bufferedReader().use { it.readText() } }
        AlertDialog(
            onDismissRequest = { showPrivacy = false },
            title = { Text(stringResource(R.string.privacy)) },
            text = { Text(policy, modifier = Modifier.verticalScroll(rememberScrollState())) },
            confirmButton = { TextButton(onClick = { showPrivacy = false }) { Text(stringResource(R.string.close)) } }
        )
    }
    var showNotices by remember { mutableStateOf(false) }
    var showBackups by remember { mutableStateOf(false) }
    if (showBackups) {
        val backups = remember { model.vaultBackups() }
        val format = remember { java.text.DateFormat.getDateTimeInstance(java.text.DateFormat.MEDIUM, java.text.DateFormat.SHORT) }
        AlertDialog(
            onDismissRequest = { showBackups = false },
            title = { Text(stringResource(R.string.restore_backup)) },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(AppSpacing.small)
                ) {
                    Text(stringResource(R.string.backups_description, VaultBackups.MAX_BACKUPS))
                    if (backups.isEmpty()) Text(stringResource(R.string.no_backups_yet))
                    backups.forEach { backup ->
                        val kind = stringResource(if (backup.daily) R.string.backup_daily else R.string.backup_before_import)
                        TextButton(onClick = {
                            showBackups = false
                            model.restoreBackup(backup)
                        }) { Text(stringResource(R.string.backup_row, format.format(java.util.Date(backup.millis)), kind)) }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { showBackups = false }) { Text(stringResource(R.string.close)) } }
        )
    }
    if (showNotices) {
        val notices = remember { context.assets.open("third_party_notices.txt").bufferedReader().use { it.readText() } }
        AlertDialog(
            onDismissRequest = { showNotices = false },
            title = { Text(stringResource(R.string.third_party_licenses)) },
            text = { Text(notices, modifier = Modifier.verticalScroll(rememberScrollState())) },
            confirmButton = { TextButton(onClick = { showNotices = false }) { Text(stringResource(R.string.close)) } }
        )
    }
    val canBiometric = remember(context) {
        val manager = BiometricManager.from(context)
        manager.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) == BiometricManager.BIOMETRIC_SUCCESS
    }
    // Each setting is its own card on the page; no box around the boxes.
    Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.medium)) {
        SettingsCard(
            title = stringResource(R.string.appearance),
            description = stringResource(R.string.choose_a_theme_system_follows_your)
        ) {
            val modes = listOf(
                "light" to stringResource(R.string.light),
                "dark" to stringResource(R.string.dark),
                "system" to stringResource(R.string.system)
            )
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                modes.forEachIndexed { index, (mode, label) ->
                    SegmentedButton(
                        selected = model.appearance == mode,
                        onClick = { model.chooseAppearance(mode) },
                        shape = SegmentedButtonDefaults.itemShape(index, modes.size)
                    ) { Text(label) }
                }
            }
        }

        SettingsCard(
            title = stringResource(R.string.clipboard),
            description = stringResource(R.string.clipboard_clear_description)
        ) {
            listOf(
                0 to stringResource(R.string.clipboard_clear_off),
                15 to stringResource(R.string.n_15_seconds),
                30 to stringResource(R.string.n_30_seconds),
                60 to stringResource(R.string.n_1_minute)
            ).forEach { (seconds, label) ->
                SettingsChoiceRow(
                    label = label,
                    selected = model.clipboardClearSeconds == seconds,
                    onSelect = { model.chooseClipboardClearSeconds(seconds) }
                )
            }
        }

        SettingsCard(
            title = stringResource(R.string.app_lock),
            description = stringResource(R.string.saved_passwords_always_lock_after_the_delay)
        ) {
            SettingsSwitchRow(
                label = stringResource(R.string.lock_the_app),
                supportingText = if (model.appLockEnabled) {
                    stringResource(
                        R.string.the_app_asks_you_to_unlock
                    )
                } else {
                    stringResource(R.string.the_generator_stays_open_saved_passwords)
                },
                checked = model.appLockEnabled,
                enabled = !model.busy && (model.hasVault() || model.appLockEnabled)
            ) { enabled ->
                if (enabled) model.requestEnableAppLock() else model.disableAppLock()
            }
            if (!model.hasVault()) {
                Text(
                    stringResource(R.string.save_your_first_password_to_create),
                    style = MaterialTheme.typography.bodyMedium,
                    color = muted
                )
            }
        }
        if (model.appLockEnabled || model.hasVault()) {
            SettingsCard(
                title = stringResource(R.string.lock_delay),
                description = if (model.appLockEnabled) {
                    stringResource(R.string.choose_when_the_app_locks_after)
                } else {
                    stringResource(R.string.choose_when_saved_passwords_lock_after)
                }
            ) {
                listOf(
                    0 to stringResource(R.string.immediately),
                    60 to stringResource(R.string.n_1_min),
                    300 to stringResource(R.string.n_5_min),
                    900 to stringResource(R.string.n_15_min)
                ).forEach { (seconds, label) ->
                    SettingsChoiceRow(
                        label = label,
                        selected = model.autoLockSeconds == seconds,
                        onSelect = { model.chooseAutoLockSeconds(seconds) }
                    )
                }
                if (model.appLockEnabled && canBiometric && model.hasVault()) {
                    SettingsSwitchRow(
                        label = stringResource(R.string.biometric_unlock),
                        supportingText = stringResource(R.string.use_fingerprint_or_face_first_your),
                        checked = model.biometricEnabled,
                        enabled = !model.busy
                    ) { enabled ->
                        if (enabled) model.requestEnableBiometric() else model.requestDisableBiometric()
                    }
                } else if (model.appLockEnabled && !canBiometric) {
                    Text(
                        stringResource(R.string.biometric_unlock_is_not_available_on),
                        style = MaterialTheme.typography.bodyMedium,
                        color = muted
                    )
                }
                val canLockNow = model.hasVault() && if (model.appLockEnabled) !model.appLocked else model.unlocked
                PrimaryActionButton(stringResource(R.string.lock_now), enabled = canLockNow, fillMaxWidth = true) {
                    model.lockNow()
                }
            }
        }

        SettingsCard(
            title = stringResource(R.string.passphrase_and_recovery),
            description = stringResource(R.string.changing_the_passphrase_reseals_the_vault)
        ) {
            PrimaryActionButton(
                stringResource(R.string.change_passphrase),
                enabled = !model.busy && model.hasVault(),
                fillMaxWidth = true
            ) { model.requestChangePassphrase() }
        }

        SettingsCard(
            title = stringResource(R.string.move_vault),
            description = stringResource(R.string.wi_fi_send_keeps_the_passphrase)
        ) {
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(AppSpacing.small),
                verticalArrangement = Arrangement.spacedBy(AppSpacing.small)
            ) {
                PrimaryActionButton(stringResource(R.string.send_vault), enabled = !model.busy && model.offerCode == null) {
                    model.sendVault()
                }
                PrimaryActionButton(stringResource(R.string.receive_vault), enabled = !model.busy) { model.askReceive = true }
                PrimaryActionButton(stringResource(R.string.import_vault)) { onImport() }
                PrimaryActionButton(stringResource(R.string.export_vault)) { onExport() }
                PrimaryActionButton(stringResource(R.string.restore_backup), enabled = !model.busy) { showBackups = true }
                PrimaryActionButton(stringResource(R.string.import_csv), enabled = !model.busy) { onImportCsv() }
                PrimaryActionButton(stringResource(R.string.import_from_app), enabled = !model.busy) { model.importFromApp(context) }
                PrimaryActionButton(stringResource(R.string.export_csv), enabled = !model.busy) { onExportCsv() }
            }
        }

        SettingsCard(
            title = stringResource(R.string.sync_over_wifi),
            description = stringResource(R.string.sync_over_wifi_summary),
            details = stringResource(R.string.sync_over_wifi_description)
        ) {
            SettingsSwitchRow(
                label = stringResource(R.string.sync_over_wifi),
                supportingText = stringResource(if (model.wifiSyncEnabled) R.string.wifi_sync_running else R.string.wifi_sync_off),
                checked = model.wifiSyncEnabled,
                enabled = !model.busy && model.hasVault(),
                onCheckedChange = { model.setWifiSync(it) }
            )
            if (model.hasVault()) {
                PrimaryActionButton(
                    stringResource(R.string.add_a_device),
                    enabled = !model.busy && model.offerCode == null
                ) { model.addDevice() }
                Text(stringResource(R.string.add_device_description), style = MaterialTheme.typography.bodySmall, color = muted)
            }
            if (model.wifiSyncStatus.isNotEmpty()) {
                Text(
                    model.wifiSyncStatus,
                    style = MaterialTheme.typography.bodySmall,
                    color = muted,
                    modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
                )
            }
        }

        SettingsCard(
            title = stringResource(R.string.sync_folder),
            description = stringResource(R.string.sync_folder_summary),
            details = stringResource(R.string.sync_folder_description)
        ) {
            LaunchedEffect(model.syncing) { model.loadSyncFolderName() }
            Text(
                when {
                    model.wifiSyncEnabled -> stringResource(R.string.wifi_sync_on_folder_note)
                    !model.syncing -> stringResource(R.string.sync_is_off)
                    model.syncFolderName.isNotEmpty() -> stringResource(R.string.syncing_through, model.syncFolderName)
                    else -> stringResource(R.string.syncing_through_chosen_folder)
                },
                style = MaterialTheme.typography.bodyMedium
            )
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(AppSpacing.small),
                verticalArrangement = Arrangement.spacedBy(AppSpacing.small)
            ) {
                if (model.hasVault()) {
                    PrimaryActionButton(stringResource(R.string.choose_sync_folder), enabled = !model.busy) {
                        onChooseSyncFolder()
                    }
                } else {
                    PrimaryActionButton(stringResource(R.string.join_my_other_devices), enabled = !model.busy) {
                        onJoinDevices()
                    }
                }
                val folderSyncing = model.syncing && !model.wifiSyncEnabled
                PrimaryActionButton(stringResource(R.string.sync_now), enabled = !model.busy && folderSyncing) { model.syncNow() }
                PrimaryActionButton(stringResource(R.string.turn_off_sync), enabled = !model.busy && folderSyncing) { model.turnOffSync() }
                PrimaryActionButton(stringResource(R.string.manage_devices), enabled = model.hasVault()) { model.openDevices() }
            }
            if (model.syncing && model.syncOtherPassphrase && model.unlocked) {
                PrimaryActionButton(stringResource(R.string.use_other_device_passphrase), enabled = !model.busy, fillMaxWidth = true) {
                    model.requestJoinOtherDevice()
                }
            }
            if (model.syncStatus.isNotEmpty()) {
                Text(
                    model.syncStatus,
                    style = MaterialTheme.typography.bodySmall,
                    color = muted,
                    modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
                )
            }
        }

        SettingsCard(
            title = stringResource(R.string.android_autofill),
            description = stringResource(R.string.android_autofill_summary),
            details = stringResource(R.string.use_local_password_to_fill_saved)
        ) {
            PrimaryActionButton(stringResource(R.string.choose_autofill_service), fillMaxWidth = true) {
                openAutofillSettings(context, model)
            }
        }

        SettingsCard(
            title = stringResource(R.string.passkeys),
            description = stringResource(R.string.passkeys_settings_description)
        ) {
            if (android.os.Build.VERSION.SDK_INT >= 34) {
                PrimaryActionButton(stringResource(R.string.open_passkey_settings), fillMaxWidth = true) {
                    openPasskeySettings(context, model)
                }
            } else {
                Text(stringResource(R.string.passkeys_need_android_14), style = MaterialTheme.typography.bodySmall, color = muted)
            }
        }

        SettingsCard(
            title = stringResource(R.string.accessibility),
            description = stringResource(R.string.text_size_follows_android_s_display)
        ) { }
        SettingsCard(
            title = stringResource(R.string.diagnostics),
            description = stringResource(R.string.diagnostics_summary),
            details = stringResource(R.string.diagnostics_description)
        ) {
            LaunchedEffect(Unit) { model.refreshDiagnostics() }
            SettingsSwitchRow(
                label = stringResource(R.string.record_crash_diagnostics),
                supportingText = when {
                    !model.crashDiagnosticsEnabled -> stringResource(R.string.diagnostics_off)
                    model.diagnosticsCount == 0 -> stringResource(R.string.diagnostics_on_none)
                    else -> pluralStringResource(R.plurals.diagnostics_recorded, model.diagnosticsCount, model.diagnosticsCount)
                },
                checked = model.crashDiagnosticsEnabled,
                enabled = true
            ) { enabled -> model.setCrashDiagnostics(enabled) }
            SettingsDescription(
                summary = stringResource(R.string.activity_log_summary),
                details = stringResource(R.string.activity_log_description)
            )
            SettingsSwitchRow(
                label = stringResource(R.string.keep_an_activity_log),
                supportingText = if (model.activityLogEnabled) {
                    pluralStringResource(R.plurals.activity_log_events, model.activityCount, model.activityCount)
                } else {
                    stringResource(R.string.diagnostics_off)
                },
                checked = model.activityLogEnabled,
                enabled = true
            ) { enabled -> model.setActivityLog(enabled) }
            PrimaryActionButton(
                stringResource(R.string.export_diagnostics),
                enabled = model.diagnosticsCount > 0 || model.activityCount > 0,
                fillMaxWidth = true
            ) { onExportDiagnostics() }
        }
        SettingsCard(title = stringResource(R.string.about_local_password)) {
            val version = remember(context) {
                @Suppress("DEPRECATION")
                context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: resources.getString(R.string.unknown)
            }
            Text(stringResource(R.string.version, version), style = MaterialTheme.typography.bodyMedium)
            val supportInfo = stringResource(R.string.support_info, version, Build.VERSION.RELEASE, Build.VERSION.SDK_INT)
            Text(supportInfo, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            TextButton(onClick = { model.copy(supportInfo) }) { Text(stringResource(R.string.copy_support_info)) }
            Text(
                stringResource(R.string.help_links_open_in_browser),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            TextButton(onClick = { model.openUrl(PasswordModel.USER_GUIDE_URL) }) { Text(stringResource(R.string.user_guide)) }
            TextButton(onClick = { model.openUrl(PasswordModel.REPORT_PROBLEM_URL) }) { Text(stringResource(R.string.report_a_problem)) }
            // Tell a friend copies the website address in the app's language. No link tracking.
            val websiteAddress = stringResource(R.string.website_address)
            TextButton(onClick = { model.copy(websiteAddress) }) { Text(stringResource(R.string.tell_a_friend)) }
            Text(
                stringResource(R.string.tell_a_friend_copies_the_website),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(stringResource(R.string.your_vault_is_stored_on_this))
            Text(
                stringResource(R.string.passphrases_use_the_eff_large_wordlist),
                style = MaterialTheme.typography.bodySmall
            )
            TextButton(onClick = {
                model.openUrl("https://github.com/Rj268/local-password")
            }) { Text(stringResource(R.string.source_code_and_licenses)) }
            TextButton(onClick = { showPrivacy = true }) { Text(stringResource(R.string.privacy_information)) }
            TextButton(onClick = { showNotices = true }) { Text(stringResource(R.string.third_party_licenses)) }
        }
        DangerZone(model, onExport)
    }
}

@Composable
internal fun SettingsCard(
    title: String,
    description: String? = null,
    details: String? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
    ) {
        Column(
            modifier = Modifier.padding(AppSpacing.large),
            verticalArrangement = Arrangement.spacedBy(AppSpacing.small),
            content = {
                Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
                if (description != null) SettingsDescription(description, details)
                content()
            }
        )
    }
}

/** One short line; when [details] is given, the full explanation opens under Learn more. */
@Composable
private fun SettingsDescription(summary: String, details: String? = null) {
    var open by rememberSaveable(summary) { mutableStateOf(false) }
    Column {
        Text(summary, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        if (details != null) {
            TextButton(
                onClick = { open = !open },
                contentPadding = PaddingValues(horizontal = 0.dp, vertical = 4.dp)
            ) { Text(stringResource(if (open) R.string.show_less else R.string.learn_more)) }
            if (open) {
                Text(details, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@Composable
private fun SettingsChoiceRow(label: String, selected: Boolean, onSelect: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 52.dp)
            .selectable(selected = selected, role = Role.RadioButton, onClick = onSelect)
            .padding(horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        RadioButton(selected = selected, onClick = null)
        Text(label, modifier = Modifier.padding(start = 8.dp), style = MaterialTheme.typography.bodyLarge)
    }
}

@Composable
private fun SettingsSwitchRow(
    label: String,
    supportingText: String,
    checked: Boolean,
    enabled: Boolean,
    onCheckedChange: (Boolean) -> Unit
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 64.dp)
            .toggleable(value = checked, enabled = enabled, role = Role.Switch, onValueChange = onCheckedChange)
            .padding(vertical = AppSpacing.small),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(AppSpacing.medium)
    ) {
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(label, style = MaterialTheme.typography.bodyLarge)
            Text(supportingText, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked = checked, onCheckedChange = null, enabled = enabled)
    }
}

@Composable
private fun PrimaryActionButton(
    label: String,
    busy: Boolean = false,
    enabled: Boolean = true,
    fillMaxWidth: Boolean = false,
    onClick: () -> Unit
) {
    Button(
        onClick = onClick,
        enabled = enabled && !busy,
        modifier = Modifier
            .then(if (fillMaxWidth) Modifier.fillMaxWidth() else Modifier)
            .heightIn(min = 48.dp)
    ) {
        Text(label, style = MaterialTheme.typography.labelLarge)
    }
}

@Composable
private fun Stepper(label: String, value: Int, min: Int, max: Int, ink: Color, muted: Color, onChange: (Int) -> Unit) {
    val resources = LocalResources.current
    FlowRow(
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalArrangement = Arrangement.spacedBy(AppSpacing.small),
        modifier = Modifier.fillMaxWidth()
    ) {
        Text(label, color = ink)
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(
                onClick = { onChange(value - 1) },
                enabled = value > min,
                modifier = Modifier.semantics {
                    contentDescription =
                        resources.getString(R.string.decrease, label)
                }
            ) { Text("−", color = Green, fontSize = 20.sp) }
            Text(value.toString(), color = ink, fontWeight = FontWeight.Bold)
            TextButton(
                onClick = { onChange(value + 1) },
                enabled = value < max,
                modifier = Modifier.semantics {
                    contentDescription =
                        resources.getString(R.string.increase, label)
                }
            ) { Text("+", color = Green, fontSize = 20.sp) }
        }
    }
}

@Composable
private fun JoinChoiceDialog(model: PasswordModel, onFolder: () -> Unit) {
    AlertDialog(
        onDismissRequest = { model.askJoinChoice = false },
        title = { Text(stringResource(R.string.join_my_other_devices)) },
        text = {
            Text(stringResource(R.string.join_choice_text), modifier = Modifier.verticalScroll(rememberScrollState()))
        },
        confirmButton = {
            TextButton(onClick = {
                model.askJoinChoice = false
                model.error = ""
                model.askJoinWifi = true
            }) { Text(stringResource(R.string.over_wifi)) }
        },
        dismissButton = {
            TextButton(onClick = {
                model.askJoinChoice = false
                onFolder()
            }) { Text(stringResource(R.string.with_a_sync_folder)) }
        }
    )
}

@Composable
private fun JoinWifiDialog(model: PasswordModel) {
    var code by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = { model.askJoinWifi = false },
        title = { Text(stringResource(R.string.join_over_wifi)) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(stringResource(R.string.join_over_wifi_text))
                OutlinedTextField(
                    value = code,
                    onValueChange = { if (it.length <= 6) code = it },
                    label = { Text(stringResource(R.string.n_6_digit_code)) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number)
                )
                if (model.error.isNotEmpty()) {
                    Text(model.error, color = Danger, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { model.joinOverWifi(code) }, enabled = !model.busy) { Text(stringResource(R.string.join)) }
        },
        dismissButton = {
            TextButton(onClick = { model.askJoinWifi = false }) { Text(stringResource(R.string.cancel)) }
        }
    )
}

@Composable
private fun ReceiveDialog(model: PasswordModel) {
    var code by remember { mutableStateOf("") }
    var address by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = { model.askReceive = false },
        title = { Text(stringResource(R.string.receive_vault)) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(stringResource(R.string.enter_the_6_digit_code_from))
                OutlinedTextField(
                    value = code,
                    onValueChange = { if (it.length <= 6) code = it },
                    label = { Text(stringResource(R.string.n_6_digit_code)) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number)
                )
                OutlinedTextField(
                    value = address,
                    onValueChange = { address = it },
                    label = { Text(stringResource(R.string.optional_address)) },
                    placeholder = { Text("192.168.1.20:12345") },
                    singleLine = true
                )
                if (model.error.isNotEmpty()) {
                    Text(model.error, color = Danger, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { model.receiveVault(code, address) }, enabled = !model.busy) { Text(stringResource(R.string.receive)) }
        },
        dismissButton = {
            TextButton(onClick = { model.askReceive = false }) { Text(stringResource(R.string.cancel)) }
        }
    )
}

@Composable
private fun PickOfferDialog(model: PasswordModel, found: List<VaultSync.FoundOffer>) {
    var picked by remember(found) { mutableStateOf(found.first()) }
    AlertDialog(
        onDismissRequest = { model.cancelReceivePick() },
        title = { Text(stringResource(R.string.receive_vault)) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState()).selectableGroup()) {
                Text(stringResource(R.string.pick_the_address_the_other_device_shows), modifier = Modifier.padding(bottom = 8.dp))
                for (offer in found) {
                    SettingsChoiceRow(offer.address, selected = offer == picked) { picked = offer }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { model.receiveFrom(picked) }, enabled = !model.busy) { Text(stringResource(R.string.receive)) }
        },
        dismissButton = {
            TextButton(onClick = { model.cancelReceivePick() }) { Text(stringResource(R.string.cancel)) }
        }
    )
}

@Composable
private fun PassphraseDialog(
    title: String,
    body: String,
    confirm: Boolean,
    busy: Boolean,
    error: String = "",
    strength: ((String) -> String)? = null,
    onDismiss: () -> Unit,
    onSubmit: (String, String) -> Unit
) {
    var phrase by remember { mutableStateOf("") }
    var again by remember { mutableStateOf("") }
    var errorIsStale by remember { mutableStateOf(false) }
    val strengthText = remember(phrase) { strength?.invoke(phrase).orEmpty() }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(body)
                OutlinedTextField(
                    value = phrase,
                    onValueChange = {
                        phrase = it
                        errorIsStale = true
                    },
                    label = {
                        Text(if (confirm) stringResource(R.string.passphrase) else stringResource(R.string.passphrase_or_recovery_key))
                    },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password)
                )
                if (confirm) {
                    OutlinedTextField(
                        value = again,
                        onValueChange = {
                            again = it
                            errorIsStale = true
                        },
                        label = { Text(stringResource(R.string.repeat_the_passphrase)) },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password)
                    )
                }
                if (strength != null) {
                    if (strengthText.isNotEmpty()) {
                        Text(
                            strengthText,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
                        )
                    }
                    Text(
                        stringResource(R.string.tip_four_random_words_such_as),
                        style = MaterialTheme.typography.bodySmall
                    )
                }
                if (error.isNotEmpty() && !errorIsStale) {
                    Text(error, color = Danger)
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                errorIsStale = false
                onSubmit(phrase, again)
            }, enabled = !busy) { Text(stringResource(R.string.continue_action)) }
        },
        dismissButton = {
            TextButton(onClick = onDismiss, enabled = !busy) { Text(stringResource(R.string.cancel)) }
        }
    )
}

/** Opens Android's screen for turning on Local Password as a passkey provider (Android 14+). */
internal fun openPasskeySettings(context: android.content.Context, model: PasswordModel) {
    try {
        if (android.os.Build.VERSION.SDK_INT < 34) throw UnsupportedOperationException()
        androidx.credentials.CredentialManager.create(context).createSettingsPendingIntent().send()
    } catch (_: Exception) {
        model.error = context.getString(R.string.open_android_settings_passkeys)
    }
}

/** Opens Android's screen for choosing Local Password as the Autofill service. */
internal fun openAutofillSettings(context: android.content.Context, model: PasswordModel) {
    try {
        context.startActivity(
            android.content.Intent(Settings.ACTION_REQUEST_SET_AUTOFILL_SERVICE, Uri.parse("package:${context.packageName}"))
        )
    } catch (_: Exception) {
        model.error = context.getString(R.string.open_android_settings_and_choose_local)
    }
}

/** Manage devices: the other devices this vault syncs with, each with Remove. */
@Composable
private fun DevicesDialog(model: PasswordModel) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val others = model.knownDevices
    AlertDialog(
        onDismissRequest = { model.showDevices = false },
        title = { Text(stringResource(R.string.manage_devices)) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(stringResource(R.string.manage_devices_description), style = MaterialTheme.typography.bodySmall, color = muted)
                Column {
                    Text(
                        stringResource(R.string.this_device_title, model.deviceTitle(model.folderSettings.device, "android")),
                        style = MaterialTheme.typography.titleSmall
                    )
                    Text(stringResource(R.string.where_you_are_now), style = MaterialTheme.typography.bodySmall, color = muted)
                }
                for (peer in others) {
                    DeviceRow(model, model.deviceTitle(peer.device, peer.kind), lastChange(peer.written)) { model.removingDevice = peer }
                }
                for (device in model.syncLocked) {
                    DeviceRow(model, model.deviceTitle(device, ""), stringResource(R.string.device_other_passphrase)) {
                        model.removingLockedDevice = device
                    }
                }
                val empty = when {
                    !model.syncing -> stringResource(R.string.devices_sync_off)
                    model.syncPeers == null -> stringResource(R.string.devices_sync_not_run)
                    others.isEmpty() && model.syncLocked.isEmpty() -> stringResource(R.string.devices_none_yet)
                    else -> ""
                }
                if (empty.isNotEmpty()) Text(empty, style = MaterialTheme.typography.bodySmall, color = muted)
                if (model.devicesNote.isNotEmpty()) {
                    Text(
                        model.devicesNote,
                        style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
                    )
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { model.showDevices = false }) { Text(stringResource(R.string.close)) }
        }
    )
    model.removingDevice?.let { peer ->
        RemoveDeviceDialog(
            title = model.deviceTitle(peer.device, peer.kind),
            body = stringResource(R.string.remove_device_body),
            onCancel = { model.removingDevice = null },
            onRemove = { model.removeDevice(peer) }
        )
    }
    model.removingLockedDevice?.let { device ->
        RemoveDeviceDialog(
            title = model.deviceTitle(device, ""),
            body = stringResource(R.string.remove_locked_device_body),
            onCancel = { model.removingLockedDevice = null },
            onRemove = { model.removeLockedDevice(device) }
        )
    }
}

@Composable
private fun DeviceRow(model: PasswordModel, title: String, detail: String, onRemove: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(modifier = Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleSmall)
            Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        TextButton(
            onClick = onRemove,
            modifier = Modifier.semantics { contentDescription = model.text(R.string.remove_device_action, title) }
        ) { Text(stringResource(R.string.remove)) }
    }
}

@Composable
private fun RemoveDeviceDialog(title: String, body: String, onCancel: () -> Unit, onRemove: () -> Unit) {
    AlertDialog(
        onDismissRequest = onCancel,
        title = { Text(stringResource(R.string.remove_device_title, title)) },
        text = { Text(body) },
        dismissButton = {
            TextButton(onClick = onCancel) { Text(stringResource(R.string.cancel)) }
        },
        confirmButton = {
            TextButton(onClick = onRemove) { Text(stringResource(R.string.remove)) }
        }
    )
}

@Composable
private fun lastChange(written: String): String {
    val instant = runCatching { java.time.Instant.parse(written) }.getOrNull() ?: return stringResource(R.string.last_change_unknown)
    val formatter = java.time.format.DateTimeFormatter.ofLocalizedDateTime(
        java.time.format.FormatStyle.MEDIUM,
        java.time.format.FormatStyle.SHORT
    )
        .withZone(java.time.ZoneId.systemDefault())
    return stringResource(R.string.last_change, formatter.format(instant))
}
