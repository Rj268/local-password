package app.localpassword

import android.net.Uri
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// Website codes (two-factor sign-in): scanning, set-up links and Google Authenticator's codes.
// Part of PasswordModel; see the note on that class. docs/WEBSITE_CODES.md has the rules.

/** Which step of adding a code is on screen. */
sealed interface CodeStep {
    /** Scan, open a picture or type a key; [progress] holds the parts of a Google Authenticator export read so far. */
    data class Scan(val progress: ExportProgress = ExportProgress()) : CodeStep

    /** Choose the login one code goes into. */
    data class Place(val setup: CodeSetup) : CodeStep

    /** Look over the codes from Google Authenticator before they are added. */
    data class Review(val progress: ExportProgress) : CodeStep
}

fun PasswordModel.startAddingCode() {
    error = ""
    codeProblem = ""
    codeStep = CodeStep.Scan()
}

fun PasswordModel.cancelAddingCode() {
    codeStep = null
    codeProblem = ""
}

/** A website's set-up link, opened with this app or shared to it. It is empty when shared text held none. */
fun PasswordModel.openCodeLink(link: String) {
    if (!WebsiteCodes.isSetupLink(link)) {
        error = text(R.string.shared_text_is_not_a_code)
        return
    }
    closeEntry()
    section = "saved"
    error = ""
    if (!hasVault()) {
        error = text(R.string.create_a_vault_then_open_the_link_again)
        return
    }
    try {
        codeFound(WebsiteCodes.read(link))
    } catch (exc: VaultException) {
        error = exc.message.orEmpty()
    }
}

/** A QR code the camera sees. It keeps looking until the screen changes, so later frames are ignored. */
fun PasswordModel.codeSeen(text: String) {
    if (codeStep is CodeStep.Scan) takeCode { WebsiteCodes.pick(listOf(text)) }
}

fun PasswordModel.codeTyped(text: String) = takeCode { WebsiteCodes.read(text) }

private fun PasswordModel.takeCode(read: () -> CodeScan) {
    try {
        codeFound(read())
    } catch (exc: VaultException) {
        codeProblem = exc.message.orEmpty()
    }
}

fun PasswordModel.readCodePicture(uri: Uri) {
    viewModelScope.launch {
        codeProblem = text(R.string.reading_the_picture)
        val texts = withContext(Dispatchers.Default) {
            try {
                QrReader.inFile(getApplication<android.app.Application>().contentResolver, uri)
            } catch (_: Exception) {
                null
            }
        }
        codeProblem = ""
        when {
            texts == null -> codeProblem = text(R.string.not_a_picture_this_app_can_open)
            texts.isEmpty() -> codeProblem = text(R.string.no_qr_code_was_found_in_that_picture)
            else -> takeCode { WebsiteCodes.pick(texts) }
        }
        // The vault may have locked while the picture was being chosen.
        if (codeStep == null && codeProblem.isNotEmpty()) {
            error = codeProblem
            codeProblem = ""
        }
    }
}

private fun PasswordModel.codeFound(scan: CodeScan) {
    codeProblem = ""
    if (opened == null) {
        waitingCode = scan
        if (!appLocked) askUnlock = true
        return
    }
    codeStep = when (scan) {
        is CodeSetup -> CodeStep.Place(scan)

        is CodeExport -> {
            val progress = ((codeStep as? CodeStep.Scan)?.progress ?: ExportProgress()).plus(scan)
            if (progress.complete) CodeStep.Review(progress) else CodeStep.Scan(progress)
        }
    }
}

/** Goes on with a code that waited for the vault to be unlocked. */
fun PasswordModel.takeWaitingCode() {
    val scan = waitingCode ?: return
    if (opened == null) return
    waitingCode = null
    codeFound(scan)
}

fun PasswordModel.dropWaitingCode() {
    if (waitingCode == null) return
    waitingCode = null
    status = text(R.string.the_code_was_not_saved)
}

/** Goes on with the parts of an export that are read. */
fun PasswordModel.reviewCodesSoFar() {
    val scan = codeStep as? CodeStep.Scan ?: return
    codeProblem = ""
    codeStep = CodeStep.Review(scan.progress)
}

private fun PasswordModel.showCodes() {
    codeStep = null
    codeProblem = ""
    resetVaultFilters()
    codesOnly = true
    closeEntry()
    section = "saved"
}

/** Saves the code in the login called [into], or in a new login called [newName], and copies it. */
fun PasswordModel.saveCode(setup: CodeSetup, into: String?, newName: String = "") {
    if (opened == null || busy) return
    viewModelScope.launch {
        busy = true
        codeProblem = ""
        try {
            var name = into.orEmpty()
            val next = writer.update { items ->
                val (changed, placed) = WebsiteCodes.withCode(items, setup, into, Vault.utcNow())
                if (into != null) return@update changed
                name = Vault.cleanName(newName)
                if (items.any { Vault.nameKey(it.name) == Vault.nameKey(name) }) {
                    throw VaultException(text(R.string.another_saved_password_already_uses_that))
                }
                changed.map { if (it.name == placed) it.copy(name = name) else it }
            } ?: return@launch
            showCodes()
            next.firstOrNull { it.name == name }?.let { item ->
                Totp.of(item)?.let { copySavedSecret(item, Totp.code(it).first) }
            }
            status = text(R.string.code_for_saved_and_copied, name)
        } catch (exc: VaultException) {
            codeProblem = exc.message ?: text(R.string.not_saved)
        } finally {
            busy = false
        }
    }
}

/** Adds every code from Google Authenticator that is not in the vault yet. */
fun PasswordModel.addCodes(progress: ExportProgress) {
    if (opened == null || busy) return
    viewModelScope.launch {
        busy = true
        codeProblem = ""
        try {
            var added = 0
            writer.update { items ->
                val placed = WebsiteCodes.placeAll(items, progress.setups)
                added = placed.count { !it.already }
                WebsiteCodes.withPlaced(items, placed, Vault.utcNow())
            } ?: return@launch
            showCodes()
            status = plural(R.plurals.codes_added, added)
        } catch (exc: VaultException) {
            codeProblem = exc.message ?: text(R.string.not_saved)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.copyCode(item: SavedPassword) {
    val config = Totp.of(item) ?: return
    copySavedSecret(item, Totp.code(config).first)
    status = text(R.string.code_for_copied, item.name)
}
