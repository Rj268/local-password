package app.localpassword

import android.app.assist.AssistStructure
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.MotionEvent
import android.view.WindowManager
import android.view.autofill.AutofillManager
import android.view.autofill.AutofillValue
import android.widget.Toast
import androidx.activity.compose.setContent
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Unlock UI shown only after Android's Autofill UI launches our protected dataset,
 * or after the user accepts Android's offer to save a login ([EXTRA_SAVE_TOKEN]).
 */
class AutofillAuthenticationActivity : FragmentActivity() {
    private var target: AutofillTargetFields? = null
    private lateinit var origin: AutofillOrigin
    private var saveToken: String? = null
    private var saveRequest: PendingAutofillSave? = null
    private var opened: OpenVault? = null
    private var enteredSecret by mutableStateOf("")
    private var error by mutableStateOf("")
    private var warning by mutableStateOf("")
    private var covered by mutableStateOf(false)
    private var status by mutableStateOf("")
    private var busy by mutableStateOf(false)
    private var accounts by mutableStateOf<List<SavedPassword>?>(null)
    private var allAccounts = emptyList<SavedPassword>()
    private var showAllAccounts by mutableStateOf(false)
    private var siteName: String? = null
    private var requestingAppName by mutableStateOf("")
    private var showAccountFallback by mutableStateOf(false)
    private var saveName by mutableStateOf("")
    private var saveUsername by mutableStateOf("")
    private var existingName by mutableStateOf<String?>(null)
    private var vaultMissing by mutableStateOf(false)
    private val biometricStore by lazy { BiometricSecretStore(this) }
    private var biometricAvailable by mutableStateOf(false)
    private var biometricAttempted = false
    private var activePrompt: BiometricPrompt? = null

    private val writer by lazy {
        VaultWriter(
            current = { opened },
            publish = { opened = it },
            read = { VaultFileStore.read(this) },
            write = { bytes -> VaultFileStore.write(this, bytes) },
            latest = { open, blob -> Vault.itemsFromSameVault(blob, open) }
        )
    }
    private val unlocker = VaultUnlocker(
        read = { withContext(Dispatchers.IO) { VaultFileStore.read(this@AutofillAuthenticationActivity) } },
        wipeRead = true
    )

    override fun onResume() {
        super.onResume()
        biometricAvailable = !vaultMissing && getSharedPreferences("local-password", MODE_PRIVATE)
            .getBoolean("biometric_unlock", false) && biometricStore.isEnrolled() &&
            BiometricManager.from(this).canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) ==
            BiometricManager.BIOMETRIC_SUCCESS
        maybePromptBiometric()
    }

    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        covered = CoveredScreen.refuses(event.flags)
        return covered || super.dispatchTouchEvent(event)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) maybePromptBiometric()
    }

    private fun maybePromptBiometric() {
        if (!biometricAttempted && window.decorView.hasWindowFocus()) promptBiometric()
    }

    private fun promptBiometric() {
        if (busy || activePrompt != null || accounts != null || existingName != null || !biometricAvailable || isFinishing ||
            !lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        ) {
            return
        }
        biometricAttempted = true
        unlocker.cancel()
        val generation = unlocker.begin()
        try {
            val cipher = biometricStore.decryptionCipher()
            val prompt = BiometricPrompt(
                this,
                ContextCompat.getMainExecutor(this),
                object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        if (!unlocker.isCurrent(generation) || activePrompt == null || isFinishing) return
                        activePrompt = null
                        try {
                            check(result.cryptoObject?.cipher === cipher)
                            unlockAndLoad(biometricStore.decrypt(cipher))
                        } catch (_: Exception) {
                            error = getString(R.string.biometric_unlock_is_unavailable_use_your)
                        }
                    }

                    override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                        if (!unlocker.isCurrent(generation) || activePrompt == null) return
                        activePrompt = null
                        status = getString(R.string.use_your_passphrase_or_recovery_key)
                    }
                }
            )
            activePrompt = prompt
            error = ""
            prompt.authenticate(
                BiometricPrompt.PromptInfo.Builder()
                    .setTitle(getString(R.string.unlock_local_password))
                    .setSubtitle(
                        siteName?.let {
                            getString(R.string.use_a_saved_password_for, it)
                        } ?: getString(R.string.choose_a_saved_login)
                    )
                    .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                    .setNegativeButtonText(getString(R.string.use_passphrase))
                    .build(),
                BiometricPrompt.CryptoObject(cipher)
            )
        } catch (_: Exception) {
            activePrompt = null
            error = getString(R.string.biometric_unlock_is_unavailable_use_your)
        }
    }

    private fun appLabel(packageName: String): String = try {
        @Suppress("DEPRECATION")
        packageManager.getApplicationLabel(packageManager.getApplicationInfo(packageName, 0)).toString()
    } catch (_: Exception) {
        ""
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        CrashDiagnostics.install(this)
        installVaultText(this)
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        saveToken = intent.getStringExtra(EXTRA_SAVE_TOKEN)
        if (saveToken != null) {
            val save = PendingAutofillSaves.get(saveToken)
            if (save == null) {
                Toast.makeText(this, R.string.that_save_request_expired, Toast.LENGTH_LONG).show()
                finishCancelled(null)
                return
            }
            saveRequest = save
            origin = save.origin
            saveUsername = save.username
            vaultMissing = !VaultFileStore.exists(this)
        } else {
            val structure = if (Build.VERSION.SDK_INT >= 33) {
                intent.getParcelableExtra(AutofillManager.EXTRA_ASSIST_STRUCTURE, AssistStructure::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(AutofillManager.EXTRA_ASSIST_STRUCTURE)
            }
            if (structure == null) {
                finishCancelled(getString(R.string.android_did_not_provide_the_sign))
                return
            }
            val fields = AutofillTargetFields.from(structure)
            if (fields.passwordId == null) {
                finishCancelled(getString(R.string.this_screen_does_not_have_a))
                return
            }
            target = fields
            origin = BrowserTrust.origin(this, structure.activityComponent?.packageName, fields.webDomain)
        }
        siteName = origin.site
        val label = appLabel(origin.packageName)
        requestingAppName = when {
            origin.packageName.isEmpty() -> getString(R.string.the_requesting_app)
            label.isEmpty() -> origin.packageName
            else -> "$label (${origin.packageName})"
        }
        if (saveRequest != null && saveName.isEmpty()) {
            saveName = origin.site?.let { SiteMatch.siteHost(it) } ?: label.ifEmpty { origin.packageName }
        }
        val notice = when {
            siteName != null -> getString(R.string.site_reported_by_check_it_matches, requestingAppName)

            origin.unverifiedDomain != null && saveRequest != null ->
                getString(R.string.saved_for_the_app_not_for_the_site, requestingAppName, origin.unverifiedDomain)

            origin.unverifiedDomain != null ->
                getString(R.string.says_this_is_but_it_is_not_a_browser, requestingAppName, origin.unverifiedDomain)

            saveRequest != null -> getString(R.string.check_the_app_before_saving_a_login)

            else -> getString(R.string.check_the_app_before_choosing_a)
        }
        val appearance = getSharedPreferences("local-password", MODE_PRIVATE)
            .getString("appearance", "light") ?: "light"
        setContent {
            LocalPasswordTheme(appearance) {
                BoxWithConstraints(
                    modifier = Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.55f)).safeDrawingPadding().imePadding(),
                    contentAlignment = Alignment.BottomCenter
                ) {
                    val panelMaxHeight = maxHeight
                    val problem = if (covered) stringResource(R.string.another_app_covers_this_screen) else error
                    Surface(
                        modifier = Modifier.fillMaxWidth().heightIn(max = panelMaxHeight),
                        shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp),
                        color = MaterialTheme.colorScheme.surface
                    ) {
                        if (saveRequest != null) {
                            AutofillSaveScreen(
                                forName = siteName ?: requestingAppName,
                                notice = notice,
                                name = saveName,
                                username = saveUsername,
                                existingName = existingName,
                                vaultMissing = vaultMissing,
                                secret = enteredSecret,
                                error = problem,
                                status = status,
                                busy = busy,
                                biometricAvailable = biometricAvailable,
                                onNameChange = { saveName = it },
                                onUsernameChange = { saveUsername = it },
                                onSecretChange = { enteredSecret = it },
                                onUnlock = { unlockAndLoad(enteredSecret) },
                                onBiometricUnlock = ::promptBiometric,
                                onUpdate = ::updateExisting,
                                onSaveNew = ::saveNew,
                                onCancel = { finishCancelled(null) }
                            )
                        } else {
                            AutofillAuthenticationScreen(
                                forName = siteName ?: requestingAppName,
                                notice = notice,
                                accounts = accounts,
                                showAllAccounts = showAllAccounts,
                                showAccountFallback = showAccountFallback,
                                remembersApp = siteName == null && origin.packageName.isNotEmpty(),
                                secret = enteredSecret,
                                error = problem,
                                warning = warning,
                                status = status,
                                busy = busy,
                                onSecretChange = { enteredSecret = it },
                                onUnlock = { unlockAndLoad(enteredSecret) },
                                biometricAvailable = biometricAvailable,
                                onBiometricUnlock = ::promptBiometric,
                                onShowAll = {
                                    showAllAccounts = true
                                    accounts = allAccounts
                                },
                                onSelect = ::fill,
                                onCancel = { finishCancelled(null) }
                            )
                        }
                    }
                }
            }
        }
    }

    override fun onStop() {
        unlocker.cancel()
        val prompt = activePrompt
        activePrompt = null
        prompt?.cancelAuthentication()
        biometricAttempted = false
        enteredSecret = ""
        accounts = null
        allAccounts = emptyList()
        showAllAccounts = false
        showAccountFallback = false
        warning = ""
        existingName = null
        status = ""
        if (!busy) forgetVault()
        super.onStop()
    }

    override fun onDestroy() {
        forgetVault()
        if (isFinishing) PendingAutofillSaves.remove(saveToken)
        super.onDestroy()
    }

    private fun forgetVault() {
        opened?.dek?.fill(0)
        opened = null
    }

    private fun unlockAndLoad(secret: String) {
        if (busy || secret.isBlank() || vaultMissing) return
        val attempt = unlocker.begin()
        lifecycleScope.launch {
            busy = true
            error = ""
            status = getString(R.string.unlocking_vault)
            var unlockedForSave: List<SavedPassword>? = null
            try {
                val vault = unlocker.open(secret, attempt) ?: return@launch
                forgetVault()
                opened = vault
                enteredSecret = ""
                if (saveRequest != null) {
                    status = ""
                    unlockedForSave = vault.items
                    return@launch
                }
                val active = vault.items.filter { !it.archived && it.password.isNotEmpty() && !RecoveryWords.isRecoveryWords(it) }
                val matches = active.filter { AutofillTrust.matches(it, origin) }
                allAccounts = active
                if (siteName != null) {
                    accounts = matches
                    showAccountFallback = matches.isEmpty() && active.isNotEmpty()
                } else {
                    accounts = matches.ifEmpty { active }
                    showAccountFallback = matches.isNotEmpty() && active.size > matches.size
                    val used = active.firstOrNull { AutofillTrust.appLink(it, origin) == AppLink.OTHER_SIGNER }
                    if (matches.isEmpty() && used != null) {
                        warning = getString(R.string.linked_app_has_another_signer, used.name)
                    }
                }
                val passkeyOnly = siteName != null && accounts.isNullOrEmpty() &&
                    vault.items.any { !it.archived && Passkeys.isPasskeyOnly(it) && AutofillTrust.matches(it, origin) }
                status = if (accounts.isNullOrEmpty()) {
                    if (passkeyOnly) {
                        getString(R.string.login_has_only_a_passkey, siteName)
                    } else if (active.isEmpty()) {
                        getString(R.string.no_saved_passwords_are_available_to)
                    } else {
                        getString(R.string.no_saved_login_matches, siteName)
                    }
                } else {
                    getString(R.string.choose_a_saved_login_to_fill)
                }
            } catch (exc: CancellationException) {
                throw exc
            } catch (exc: Exception) {
                if (!unlocker.isCurrent(attempt)) return@launch
                error = if (exc is VaultException) {
                    exc.message ?: getString(R.string.could_not_unlock_the_vault)
                } else {
                    getString(R.string.could_not_open_the_vault_try)
                }
                status = ""
            } finally {
                busy = false
                // Saving takes busy itself, so it starts only once the unlock has let go.
                unlockedForSave?.let(::offerSave)
            }
        }
    }

    private fun offerSave(items: List<SavedPassword>) {
        val save = saveRequest ?: return
        val existing = AutofillTrust.existing(items, origin, saveUsername)
        when {
            existing == null -> saveNew()
            existing.password == save.password -> finishSaved(getString(R.string.already_has_this_password, existing.name))
            else -> existingName = existing.name
        }
    }

    private fun saveNew() {
        val save = saveRequest ?: return
        val name = saveName
        val username = saveUsername
        writeSave { items ->
            val label = AutofillTrust.freeName(items, name)
            AutofillTrust.addLogin(items, origin, label, username, save.password) to
                getString(R.string.saved_in_local_password, label.trim())
        }
    }

    private fun updateExisting() {
        val save = saveRequest ?: return
        val name = existingName ?: return
        writeSave { items ->
            AutofillTrust.updatePassword(items, name, save.password) to getString(R.string.updated_the_password_for, name)
        }
    }

    private fun writeSave(change: (List<SavedPassword>) -> Pair<List<SavedPassword>, String>) {
        if (busy || opened == null) return
        lifecycleScope.launch {
            busy = true
            error = ""
            status = getString(R.string.saving_login)
            var message = ""
            try {
                val saved = writer.update { items -> change(items).also { message = it.second }.first }
                if (saved == null) {
                    error = getString(R.string.local_password_could_not_save_this_login)
                    status = ""
                } else {
                    finishSaved(message)
                }
            } catch (exc: CancellationException) {
                throw exc
            } catch (exc: VaultException) {
                error = exc.message ?: getString(R.string.local_password_could_not_save_this_login)
                status = ""
            } finally {
                busy = false
            }
        }
    }

    private fun finishSaved(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
        PendingAutofillSaves.remove(saveToken)
        setResult(RESULT_OK)
        finish()
    }

    @Suppress("DEPRECATION") // The RemoteViews dataset presentation is required on API 26+.
    private fun fill(item: SavedPassword) {
        val passwordId = target?.passwordId ?: return finishCancelled(getString(R.string.password_field_is_unavailable))
        if (busy) return
        val presentation = android.widget.RemoteViews(packageName, R.layout.autofill_suggestion).apply {
            setTextViewText(R.id.autofill_label, getString(R.string.local_password_2, item.name))
        }
        val dataset = try {
            android.service.autofill.Dataset.Builder(presentation).apply {
                target?.usernameId?.takeIf { item.username.isNotBlank() }?.let { id ->
                    setValue(id, AutofillValue.forText(item.username), presentation)
                }
                setValue(passwordId, AutofillValue.forText(item.password), presentation)
            }.build()
        } catch (_: Exception) {
            error = getString(R.string.android_could_not_fill_this_sign)
            return
        }
        lifecycleScope.launch {
            if (siteName == null && AutofillTrust.withLinkedApp(item, origin) != item) {
                busy = true
                try {
                    writer.update { items ->
                        items.map { if (it.name == item.name) AutofillTrust.withLinkedApp(it, origin) else it }
                    }
                } catch (exc: CancellationException) {
                    throw exc
                } catch (_: VaultException) {
                    // Filling matters more than remembering the app; the next fill can link it.
                } finally {
                    busy = false
                }
            }
            setResult(RESULT_OK, Intent().putExtra(AutofillManager.EXTRA_AUTHENTICATION_RESULT, dataset))
            copyCode(item)
            accounts = null
            allAccounts = emptyList()
            finish()
        }
    }

    /** The page after the password asks for the login's code, so it is ready to paste. */
    private fun copyCode(item: SavedPassword) {
        val config = Totp.of(item) ?: return
        val prefs = getSharedPreferences("local-password", MODE_PRIVATE)
        val key = PasswordModel.PREF_CLIPBOARD_CLEAR_SECONDS
        val seconds = ClipboardGuard.seconds(if (prefs.contains(key)) prefs.getInt(key, 0) else null)
        ClipboardGuard.copy(this, Totp.code(config).first, seconds)
        Toast.makeText(this, getString(R.string.code_for_copied_paste_it, item.name), Toast.LENGTH_LONG).show()
    }

    private fun finishCancelled(message: String?) {
        if (message != null) status = message
        PendingAutofillSaves.remove(saveToken)
        setResult(RESULT_CANCELED)
        finish()
    }

    companion object {
        const val EXTRA_SAVE_TOKEN = "app.localpassword.extra.SAVE_TOKEN"
    }
}

@androidx.compose.runtime.Composable
private fun AutofillAuthenticationScreen(
    forName: String,
    notice: String,
    accounts: List<SavedPassword>?,
    showAllAccounts: Boolean,
    showAccountFallback: Boolean,
    remembersApp: Boolean,
    secret: String,
    error: String,
    warning: String,
    status: String,
    busy: Boolean,
    onSecretChange: (String) -> Unit,
    onUnlock: () -> Unit,
    biometricAvailable: Boolean,
    onBiometricUnlock: () -> Unit,
    onShowAll: () -> Unit,
    onSelect: (SavedPassword) -> Unit,
    onCancel: () -> Unit
) {
    val resources = LocalResources.current
    var selectedName by remember(accounts, showAllAccounts) {
        mutableStateOf(accounts?.singleOrNull()?.takeIf { !showAllAccounts }?.name)
    }
    val selectedAccount = accounts?.firstOrNull { it.name == selectedName }
    LazyColumn(
        modifier = Modifier.fillMaxWidth().wrapContentHeight().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            Text(
                stringResource(R.string.local_password),
                color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.labelLarge
            )
            Text(stringResource(R.string.use_saved_password), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            AutofillOriginHeader(forName, notice)
        }
        if (accounts == null) {
            item {
                if (biometricAvailable) {
                    Button(
                        onClick = onBiometricUnlock,
                        enabled = !busy,
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                    ) {
                        Text(stringResource(R.string.unlock_with_biometrics))
                    }
                    Text(stringResource(R.string.or_use_your_passphrase_or_recovery), style = MaterialTheme.typography.bodyMedium)
                }
                OutlinedTextField(
                    value = secret,
                    onValueChange = onSecretChange,
                    label = { Text(stringResource(R.string.passphrase_or_recovery_key)) },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    enabled = !busy,
                    modifier = Modifier.fillMaxWidth()
                )
                if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
                if (status.isNotEmpty()) Text(status, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(
                    onClick = onUnlock,
                    enabled = !busy && secret.isNotBlank(),
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                ) {
                    Text(if (busy) stringResource(R.string.unlocking) else stringResource(R.string.unlock_and_choose_login))
                }
            }
        } else {
            item {
                if (warning.isNotEmpty()) Text(warning, color = MaterialTheme.colorScheme.error)
                Text(status, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
                if (showAccountFallback && !showAllAccounts) {
                    TextButton(onClick = onShowAll) { Text(stringResource(R.string.show_all_saved_logins)) }
                }
            }
            if (showAllAccounts) {
                item {
                    Text(
                        stringResource(R.string.these_logins_do_not_match_this),
                        color = MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodyMedium
                    )
                }
            }
            items(accounts, key = { it.name }) { account ->
                val selected = account.name == selectedName
                Card(
                    modifier = Modifier.fillMaxWidth()
                        .selectable(selected = selected, role = Role.RadioButton, onClick = { selectedName = account.name }),
                    colors = CardDefaults.cardColors(
                        containerColor = if (selected) {
                            MaterialTheme.colorScheme.secondaryContainer
                        } else {
                            MaterialTheme.colorScheme.surfaceContainer
                        }
                    )
                ) {
                    Row(Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        RadioButton(selected = selected, onClick = null)
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(account.username.ifBlank { account.name }, style = MaterialTheme.typography.titleMedium)
                            if (account.username.isNotBlank()) Text(account.name, style = MaterialTheme.typography.bodySmall)
                            Text(
                                "••••••••••••",
                                style = MaterialTheme.typography.bodyLarge,
                                modifier = Modifier.semantics { contentDescription = resources.getString(R.string.password_hidden) }
                            )
                            if (account.url.isNotBlank()) Text(account.url, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
            if (accounts.isNotEmpty()) {
                item {
                    Button(
                        onClick = { selectedAccount?.let(onSelect) },
                        enabled = selectedAccount != null,
                        modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)
                    ) {
                        Text(stringResource(R.string.fill_login))
                    }
                    Text(
                        stringResource(R.string.fills_the_form_you_choose_when),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    if (remembersApp) {
                        Text(
                            stringResource(R.string.the_login_you_fill_is_remembered),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
            }
        }
        item {
            TextButton(onClick = onCancel, enabled = !busy) { Text(stringResource(R.string.cancel)) }
        }
    }
}

@androidx.compose.runtime.Composable
private fun AutofillOriginHeader(forName: String, notice: String) {
    Text(
        stringResource(R.string.for_name, forName),
        style = MaterialTheme.typography.bodyLarge,
        color = MaterialTheme.colorScheme.onSurfaceVariant
    )
    Text(notice, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@androidx.compose.runtime.Composable
private fun AutofillSaveScreen(
    forName: String,
    notice: String,
    name: String,
    username: String,
    existingName: String?,
    vaultMissing: Boolean,
    secret: String,
    error: String,
    status: String,
    busy: Boolean,
    biometricAvailable: Boolean,
    onNameChange: (String) -> Unit,
    onUsernameChange: (String) -> Unit,
    onSecretChange: (String) -> Unit,
    onUnlock: () -> Unit,
    onBiometricUnlock: () -> Unit,
    onUpdate: () -> Unit,
    onSaveNew: () -> Unit,
    onCancel: () -> Unit
) {
    val resources = LocalResources.current
    LazyColumn(
        modifier = Modifier.fillMaxWidth().wrapContentHeight().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            Text(
                stringResource(R.string.local_password),
                color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.labelLarge
            )
            Text(stringResource(R.string.save_login), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            AutofillOriginHeader(forName, notice)
        }
        item {
            OutlinedTextField(
                value = name,
                onValueChange = onNameChange,
                label = { Text(stringResource(R.string.name)) },
                singleLine = true,
                enabled = !busy && existingName == null,
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = username,
                onValueChange = onUsernameChange,
                label = { Text(stringResource(R.string.username)) },
                singleLine = true,
                enabled = !busy && existingName == null,
                modifier = Modifier.fillMaxWidth()
            )
            Text(
                "••••••••••••",
                style = MaterialTheme.typography.bodyLarge,
                modifier = Modifier.padding(top = 8.dp).semantics { contentDescription = resources.getString(R.string.password_hidden) }
            )
        }
        item {
            when {
                vaultMissing -> Text(stringResource(R.string.create_a_vault_before_saving_logins), color = MaterialTheme.colorScheme.error)

                existingName != null -> {
                    Text(
                        stringResource(R.string.already_saved_here_with_a_different_password, existingName),
                        style = MaterialTheme.typography.bodyMedium
                    )
                    Button(onClick = onUpdate, enabled = !busy, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                        Text(stringResource(R.string.update_password))
                    }
                    TextButton(onClick = onSaveNew, enabled = !busy) { Text(stringResource(R.string.save_as_new_login)) }
                }

                else -> {
                    if (biometricAvailable) {
                        Button(
                            onClick = onBiometricUnlock,
                            enabled = !busy,
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                        ) {
                            Text(stringResource(R.string.unlock_with_biometrics))
                        }
                        Text(stringResource(R.string.or_use_your_passphrase_or_recovery), style = MaterialTheme.typography.bodyMedium)
                    }
                    OutlinedTextField(
                        value = secret,
                        onValueChange = onSecretChange,
                        label = { Text(stringResource(R.string.passphrase_or_recovery_key)) },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                        enabled = !busy,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Button(
                        onClick = onUnlock,
                        enabled = !busy && secret.isNotBlank(),
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                    ) {
                        Text(if (busy) stringResource(R.string.saving_login) else stringResource(R.string.unlock_and_save))
                    }
                }
            }
            if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            if (status.isNotEmpty()) Text(status, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            TextButton(onClick = onCancel, enabled = !busy) { Text(stringResource(R.string.cancel)) }
        }
    }
}
