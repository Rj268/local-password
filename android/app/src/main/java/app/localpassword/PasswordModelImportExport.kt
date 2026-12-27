package app.localpassword

import androidx.credentials.providerevents.exception.ImportCredentialsCancellationException
import androidx.credentials.providerevents.exception.ImportCredentialsException
import androidx.credentials.providerevents.exception.ImportCredentialsNoExportOptionException
import androidx.credentials.providerevents.exception.ImportCredentialsProviderConfigurationException
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// Import and export: vault backups in, CSV in and out, other password managers in.
// Part of PasswordModel; see the note on that class.

fun PasswordModel.beginVaultImport(
    bytes: ByteArray,
    source: String = PasswordModel.IMPORT_FROM_BACKUP,
    offerMerge: Boolean = true,
    turnOnWifiSync: Boolean = false
) {
    if (busy || bytes.size < 48 || (!bytes.startsWithMagic("LPV2") && !bytes.startsWithMagic("LPV1"))) {
        error = text(R.string.that_file_is_not_a_local)
        return
    }
    pendingImportBlob?.fill(0)
    importGeneration++
    pendingImportBlob = bytes.copyOf()
    pendingImportSource = source
    importTurnsOnWifiSync = turnOnWifiSync
    importOffersMerge = offerMerge
    pendingImportMerge = false
    error = ""
    if (hasVault()) {
        askImportOverwrite = true
    } else {
        askImportPassphrase = true
    }
}

fun PasswordModel.confirmVaultImportReplacement() {
    if (pendingImportBlob == null) return
    pendingImportMerge = false
    askImportOverwrite = false
    askImportPassphrase = true
}

/** Merge keeps everything: the file's logins are added, and a name with a different password or username is kept beside it. */
fun PasswordModel.chooseVaultImportMerge() {
    if (pendingImportBlob == null) return
    if (opened == null || !unlocked) {
        cancelVaultImport()
        status = ""
        error = text(R.string.unlock_this_vault_to_merge)
        askUnlock = true
        return
    }
    pendingImportMerge = true
    askImportOverwrite = false
    askImportPassphrase = true
}

fun PasswordModel.cancelVaultImport() {
    importGeneration++
    pendingImportBlob?.fill(0)
    pendingImportBlob = null
    askImportOverwrite = false
    askImportPassphrase = false
    pendingImportMerge = false
    status = text(R.string.vault_import_cancelled_your_existing_vault)
    error = ""
}

fun PasswordModel.unlockImportedVault(secret: String) {
    if (busy) return
    val blob = pendingImportBlob?.copyOf() ?: return
    val generation = importGeneration
    viewModelScope.launch {
        busy = true
        error = ""
        var imported: OpenVault? = null
        try {
            withContext(Dispatchers.Default) { imported = Vault.open(secret, blob) }
            val verified = imported ?: return@launch
            if (generation != importGeneration) return@launch
            // Either way, the vault as it is now is kept in Backups first.
            withContext(Dispatchers.IO) { VaultFileStore.backup(getApplication(), VaultBackups.BEFORE_IMPORT) }
            if (pendingImportMerge) {
                var report = MergeReport()
                writer.update { items ->
                    val (merged, done) = Vault.mergeWithReport(items, verified.items, conflictSuffix = " (imported)")
                    report = done
                    merged
                } ?: return@launch
                askImportPassphrase = false
                pendingImportMerge = false
                pendingImportBlob?.fill(0)
                pendingImportBlob = null
                section = "saved"
                scheduleFolderSync()
                logActivity("import_vault", mapOf("added" to report.added, "matched" to report.matched, "renamed" to report.renamed.size))
                val (extra, lines) = importDetails(report)
                status = withExtra(plural(R.plurals.merged_vault_entries, report.added), extra)
                importReport = lines
                return@launch
            }
            writer.writeFile(blob)
            forgetFolderBase()
            disableBiometric(announce = false)
            if (generation != importGeneration) return@launch

            generationVersion++
            generationJob?.cancel()
            generating = false
            askSaveName = false
            closeEntry()
            opened?.dek?.fill(0)
            opened = verified
            imported = null
            unlocked = true
            saved = verified.items
            lastRemoved = null
            revealed = null
            incomingBlob = null
            askUnlock = false
            askImportOverwrite = false
            askImportPassphrase = false
            rememberUnlockSecret(secret)
            appLocked = false
            section = "saved"
            pendingImportBlob?.fill(0)
            pendingImportBlob = null
            scheduleFolderSync()
            logActivity(
                if (pendingImportSource == PasswordModel.IMPORT_FROM_TRANSFER) "receive_vault" else "import_vault",
                mapOf("entries" to verified.items.size)
            )
            status = if (pendingImportSource == PasswordModel.IMPORT_FROM_TRANSFER) {
                text(R.string.received_vault_verified_and_opened_the)
            } else {
                text(R.string.backup_verified_and_imported)
            }
            if (importTurnsOnWifiSync) {
                importTurnsOnWifiSync = false
                setWifiSync(true)
                if (wifiSyncEnabled) status = text(R.string.joined_wifi_sync_on)
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.that_passphrase_or_recovery_key_did_2)
        } finally {
            imported?.dek?.fill(0)
            blob.fill(0)
            busy = false
        }
    }
}

fun PasswordModel.importCsv(text: String) {
    if (!hasVault()) {
        viewModelScope.launch {
            busy = true
            error = ""
            try {
                val parsed = withContext(Dispatchers.Default) { Vault.readPasswordCsv(text) }
                pendingCsvItems = parsed.items
                pendingFromApp = false
                val (extra, lines) = importDetails(MergeReport(), parsed.skipped, parsed.renamed)
                pendingCsvReport = lines
                status = withExtra(plural(R.plurals.choose_passphrase_for_imported_entries, parsed.items.size), extra)
                askNewPassphrase = true
            } catch (exc: VaultException) {
                error = exc.message ?: text(R.string.could_not_import_that_csv_file)
            } finally {
                busy = false
            }
        }
        return
    }
    val currentOpen = opened
    if (currentOpen == null || !unlocked) {
        error = text(R.string.unlock_the_vault_before_importing_a)
        askUnlock = true
        return
    }
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val parsed = withContext(Dispatchers.Default) { Vault.readPasswordCsv(text) }
            withContext(Dispatchers.IO) { VaultFileStore.backup(getApplication(), VaultBackups.BEFORE_CSV_IMPORT) }
            var report = MergeReport()
            writer.update { items ->
                val (merged, done) = Vault.mergeWithReport(items, parsed.items, conflictSuffix = " (imported)")
                report = done
                merged
            } ?: return@launch
            section = "saved"
            val splits = report.renamed.size + parsed.renamed.size
            val summary = if (splits > 0) {
                plural(R.plurals.imported_new_entries_renamed, report.added, splits)
            } else {
                plural(R.plurals.imported_new_entries_from_csv, report.added)
            }
            logActivity(
                "import_csv",
                mapOf("added" to report.added, "matched" to report.matched, "renamed" to splits, "skipped" to parsed.skipped.size)
            )
            val (extra, lines) = importDetails(report, parsed.skipped, parsed.renamed)
            status = withExtra(summary, extra)
            importReport = lines
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_import_that_csv_file)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.exportCsvText(spreadsheetSafe: Boolean = false): String? {
    val currentOpen = opened
    if (currentOpen == null || !unlocked) {
        error = text(R.string.unlock_the_vault_before_exporting_a)
        askUnlock = true
        return null
    }
    return try {
        Vault.formatPasswordCsv(currentOpen.items, spreadsheetSafe).also {
            status = text(R.string.csv_is_ready_the_file_is)
            error = ""
        }
    } catch (exc: VaultException) {
        error = exc.message ?: text(R.string.could_not_export_a_csv)
        null
    }
}

fun PasswordModel.exportBytes(): ByteArray? {
    if (!hasVault()) {
        error = text(R.string.save_a_password_on_this_phone)
        return null
    }
    return try {
        VaultFileStore.read(getApplication())
    } catch (exc: VaultException) {
        error = exc.message ?: text(R.string.could_not_read_the_vault_backup)
        null
    }
}

/**
 * Brings logins and passkeys over from another password manager on this phone (Android's
 * credential transfer; see [CredentialTransfer]). [activity] shows Android's list of apps.
 * Without a vault yet, the items wait for the new passphrase like a CSV import.
 */
fun PasswordModel.importFromApp(activity: android.content.Context) {
    val vaultExists = hasVault()
    if (vaultExists && (opened == null || !unlocked)) {
        error = text(R.string.unlock_the_vault_before_importing_from_app)
        askUnlock = true
        return
    }
    if (busy) return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val json = try {
                CredentialTransfer.importFromApp(activity)
            } catch (_: ImportCredentialsCancellationException) {
                return@launch
            } catch (_: ImportCredentialsNoExportOptionException) {
                error = text(R.string.no_app_can_send_logins)
                return@launch
            } catch (_: ImportCredentialsProviderConfigurationException) {
                error = text(R.string.transfer_needs_play_services)
                return@launch
            } catch (_: ImportCredentialsException) {
                error = text(R.string.could_not_import_from_that_app)
                return@launch
            }
            val parsed = withContext(Dispatchers.Default) { CredentialExchange.read(json) }
            val notes = appImportLines(parsed)
            if (!vaultExists) {
                if (parsed.items.isEmpty()) {
                    error = text(R.string.nothing_to_import_from_that_app)
                    importReport = notes
                    return@launch
                }
                pendingCsvItems = parsed.items
                pendingFromApp = true
                pendingCsvReport = importDetails(MergeReport(), renamedInFile = parsed.renamed).second + notes
                status = plural(R.plurals.choose_passphrase_for_imported_entries, parsed.items.size)
                askNewPassphrase = true
                return@launch
            }
            withContext(Dispatchers.IO) { VaultFileStore.backup(getApplication(), VaultBackups.BEFORE_IMPORT) }
            var report = MergeReport()
            writer.update { items ->
                val (merged, done) = Vault.mergeWithReport(items, parsed.items, conflictSuffix = " (imported)")
                report = done
                merged
            } ?: return@launch
            section = "saved"
            logActivity(
                "import_app",
                mapOf(
                    "added" to report.added,
                    "matched" to report.matched,
                    "renamed" to report.renamed.size + parsed.renamed.size,
                    "skipped" to parsed.skipped.size
                )
            )
            val (extra, lines) = importDetails(report, renamedInFile = parsed.renamed)
            status = withExtra(plural(R.plurals.imported_new_entries_from_app, report.added), extra)
            importReport = lines + notes
        } catch (exc: CredentialExchange.ExchangeException) {
            error = exc.message ?: text(R.string.could_not_import_from_that_app)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_import_from_that_app)
        } finally {
            busy = false
        }
    }
}

/** The lines under an import from another app: what was skipped and what Local Password can't keep. */
private fun PasswordModel.appImportLines(parsed: CredentialExchange.Import): List<String> {
    val lines = parsed.skipped.map {
        when (it.reason) {
            CredentialExchange.SKIP_NO_PASSWORD -> text(R.string.app_import_no_password, it.title)
            CredentialExchange.SKIP_MULTILINE_PASSWORD -> text(R.string.app_import_line_break, it.title)
            CredentialExchange.SKIP_NOTHING_TO_KEEP -> text(R.string.app_import_nothing_to_keep, it.title)
            else -> text(R.string.app_import_problem, it.title, it.detail)
        }
    }
    if (parsed.notKept.isEmpty()) return lines
    val kinds = parsed.notKept.entries.joinToString(", ") { (type, count) -> "$type ($count)" }
    return lines + text(R.string.app_import_not_kept, kinds)
}
