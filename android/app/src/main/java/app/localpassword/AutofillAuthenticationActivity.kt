package app.localpassword

import android.app.assist.AssistStructure
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import android.view.autofill.AutofillManager
import android.view.autofill.AutofillValue
import androidx.activity.compose.setContent
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import kotlinx.coroutines.CancellationException
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.RadioButton
import androidx.compose.foundation.selection.selectable
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.Surface
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Authentication UI shown only after Android's Autofill UI launches our protected dataset. */
class AutofillAuthenticationActivity : FragmentActivity() {
    private lateinit var target: AutofillTargetFields
    private var enteredSecret by mutableStateOf("")
    private var error by mutableStateOf("")
    private var status by mutableStateOf("")
    private var busy by mutableStateOf(false)
    private var accounts by mutableStateOf<List<SavedPassword>?>(null)
    private var allAccounts = emptyList<SavedPassword>()
    private var showAllAccounts by mutableStateOf(false)
    private var siteName: String? = null
    private var requestingAppName by mutableStateOf("")
    private var showAccountFallback by mutableStateOf(false)
    private var authenticationGeneration = 0
    private val biometricStore by lazy { BiometricSecretStore(this) }
    private var biometricAvailable by mutableStateOf(false)
    private var biometricAttempted = false
    private var activePrompt: BiometricPrompt? = null

    override fun onResume() {
        super.onResume()
        biometricAvailable = getSharedPreferences("local-password", MODE_PRIVATE)
            .getBoolean("biometric_unlock", false) && biometricStore.isEnrolled() &&
            BiometricManager.from(this).canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) ==
            BiometricManager.BIOMETRIC_SUCCESS
        maybePromptBiometric()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) maybePromptBiometric()
    }

    private fun maybePromptBiometric() {
        if (!biometricAttempted && window.decorView.hasWindowFocus()) promptBiometric()
    }

    private fun promptBiometric() {
        if (busy || activePrompt != null || accounts != null || !biometricAvailable || isFinishing ||
            !lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) return
        biometricAttempted = true
        authenticationGeneration++
        val generation = authenticationGeneration
        try {
            val cipher = biometricStore.decryptionCipher()
            val prompt = BiometricPrompt(this, ContextCompat.getMainExecutor(this),
                object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        if (generation != authenticationGeneration || activePrompt == null || isFinishing) return
                        activePrompt = null
                        try {
                            check(result.cryptoObject?.cipher === cipher)
                            unlockAndLoad(biometricStore.decrypt(cipher))
                        } catch (_: Exception) {
                            error = getString(R.string.biometric_unlock_is_unavailable_use_your)
                        }
                    }

                    override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                        if (generation != authenticationGeneration || activePrompt == null) return
                        activePrompt = null
                        status = getString(R.string.use_your_passphrase_or_recovery_key)
                    }
                })
            activePrompt = prompt
            error = ""
            prompt.authenticate(BiometricPrompt.PromptInfo.Builder()
                .setTitle(getString(R.string.unlock_local_password))
                .setSubtitle(siteName?.let { getString(R.string.use_a_saved_password_for, it) } ?: getString(R.string.choose_a_saved_login))
                .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                .setNegativeButtonText(getString(R.string.use_passphrase))
                .build(), BiometricPrompt.CryptoObject(cipher))
        } catch (_: Exception) {
            activePrompt = null
            error = getString(R.string.biometric_unlock_is_unavailable_use_your)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        installVaultText(this)
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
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
        target = AutofillTargetFields.from(structure)
        if (target.passwordId == null) {
            finishCancelled(getString(R.string.this_screen_does_not_have_a))
            return
        }
        siteName = target.webDomain
        requestingAppName = structure.activityComponent?.packageName?.let { packageName ->
            try {
                @Suppress("DEPRECATION")
                "${packageManager.getApplicationLabel(packageManager.getApplicationInfo(packageName, 0))} ($packageName)"
            } catch (_: Exception) {
                packageName
            }
        } ?: getString(R.string.the_requesting_app)
        val appearance = getSharedPreferences("local-password", MODE_PRIVATE)
            .getString("appearance", "light") ?: "light"
        setContent {
            LocalPasswordTheme(appearance) {
                BoxWithConstraints(modifier = Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.55f)).safeDrawingPadding().imePadding(), contentAlignment = Alignment.BottomCenter) {
                val panelMaxHeight = maxHeight
                Surface(modifier = Modifier.fillMaxWidth().heightIn(max = panelMaxHeight),
                    shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp),
                    color = MaterialTheme.colorScheme.surface) {
                AutofillAuthenticationScreen(
                    siteName = siteName,
                    requestingAppName = requestingAppName,
                    accounts = accounts,
                    showAllAccounts = showAllAccounts,
                    showAccountFallback = showAccountFallback,
                    secret = enteredSecret,
                    error = error,
                    status = status,
                    busy = busy,
                    onSecretChange = { enteredSecret = it },
                    onUnlock = { unlockAndLoad(enteredSecret) },
                    biometricAvailable = biometricAvailable,
                    onBiometricUnlock = ::promptBiometric,
                    onShowAll = { showAllAccounts = true; accounts = allAccounts },
                    onSelect = ::fill,
                    onCancel = { finishCancelled(null) },
                )
                }
                }
            }
        }
    }

    override fun onStop() {
        authenticationGeneration++
        val prompt = activePrompt
        activePrompt = null
        prompt?.cancelAuthentication()
        biometricAttempted = false
        enteredSecret = ""
        accounts = null
        allAccounts = emptyList()
        showAllAccounts = false
        showAccountFallback = false
        status = ""
        super.onStop()
    }

    private fun unlockAndLoad(secret: String) {
        if (busy || secret.isBlank()) return
        val generation = authenticationGeneration
        lifecycleScope.launch {
            busy = true
            error = ""
            status = getString(R.string.unlocking_vault)
            var encryptedBlob: ByteArray? = null
            try {
                encryptedBlob = withContext(Dispatchers.IO) { VaultFileStore.read(this@AutofillAuthenticationActivity) }
                val active = withContext(Dispatchers.Default) {
                    val opened = Vault.open(secret, encryptedBlob!!)
                    try {
                        opened.items.filter { !it.archived && it.password.isNotEmpty() }
                    } finally {
                        opened.dek.fill(0)
                    }
                }
                if (generation != authenticationGeneration) return@launch
                val matches = siteName?.let { domain ->
                    active.filter { entry -> SiteMatch.sameSite(entry.url, domain) }
                }
                allAccounts = active
                accounts = if (matches == null) active else matches
                showAccountFallback = matches != null && matches.isEmpty() && active.isNotEmpty()
                enteredSecret = ""
                status = if (accounts.isNullOrEmpty()) {
                    if (active.isEmpty()) getString(R.string.no_saved_passwords_are_available_to)
                    else getString(R.string.no_saved_login_matches, siteName)
                } else {
                    getString(R.string.choose_a_saved_login_to_fill)
                }
            } catch (exc: CancellationException) {
                throw exc
            } catch (exc: Exception) {
                if (generation != authenticationGeneration) return@launch
                error = if (exc is VaultException) exc.message ?: getString(R.string.could_not_unlock_the_vault)
                    else getString(R.string.could_not_open_the_vault_try)
                status = ""
            } finally {
                encryptedBlob?.fill(0)
                busy = false
            }
        }
    }

    @Suppress("DEPRECATION") // The RemoteViews dataset presentation is required on API 26+.
    private fun fill(item: SavedPassword) {
        val passwordId = target.passwordId ?: return finishCancelled(getString(R.string.password_field_is_unavailable))
        val presentation = android.widget.RemoteViews(packageName, R.layout.autofill_suggestion).apply {
            setTextViewText(R.id.autofill_label, getString(R.string.local_password_2, item.name))
        }
        try {
            val dataset = android.service.autofill.Dataset.Builder(presentation).apply {
                target.usernameId?.takeIf { item.username.isNotBlank() }?.let { id ->
                    setValue(id, AutofillValue.forText(item.username), presentation)
                }
                setValue(passwordId, AutofillValue.forText(item.password), presentation)
            }.build()
            setResult(RESULT_OK, Intent().putExtra(AutofillManager.EXTRA_AUTHENTICATION_RESULT, dataset))
            accounts = null
            allAccounts = emptyList()
            finish()
        } catch (_: Exception) {
            error = getString(R.string.android_could_not_fill_this_sign)
        }
    }

    private fun finishCancelled(message: String?) {
        if (message != null) status = message
        setResult(RESULT_CANCELED)
        finish()
    }
}

@androidx.compose.runtime.Composable
private fun AutofillAuthenticationScreen(
    siteName: String?,
    requestingAppName: String,
    accounts: List<SavedPassword>?,
    showAllAccounts: Boolean,
    showAccountFallback: Boolean,
    secret: String,
    error: String,
    status: String,
    busy: Boolean,
    onSecretChange: (String) -> Unit,
    onUnlock: () -> Unit,
    biometricAvailable: Boolean,
    onBiometricUnlock: () -> Unit,
    onShowAll: () -> Unit,
    onSelect: (SavedPassword) -> Unit,
    onCancel: () -> Unit,
) {
    val resources = LocalResources.current
    var selectedName by remember(accounts, showAllAccounts) {
        mutableStateOf(accounts?.singleOrNull()?.takeIf { !showAllAccounts }?.name)
    }
    val selectedAccount = accounts?.firstOrNull { it.name == selectedName }
    LazyColumn(
        modifier = Modifier.fillMaxWidth().wrapContentHeight().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Text(stringResource(R.string.local_password), color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
            Text(stringResource(R.string.use_saved_password), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            Text(
                if (siteName != null) stringResource(R.string.for_name, siteName)
                else stringResource(R.string.for_name, requestingAppName),
                style = MaterialTheme.typography.bodyLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                if (siteName != null) stringResource(R.string.site_reported_by_check_it_matches, requestingAppName)
                else stringResource(R.string.check_the_app_before_choosing_a),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (accounts == null) {
            item {
                if (biometricAvailable) {
                    Button(onClick = onBiometricUnlock, enabled = !busy,
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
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
                    modifier = Modifier.fillMaxWidth(),
                )
                if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
                if (status.isNotEmpty()) Text(status, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = onUnlock, enabled = !busy && secret.isNotBlank(), modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                    Text(if (busy) stringResource(R.string.unlocking) else stringResource(R.string.unlock_and_choose_login))
                }
            }
        } else {
            item {
                Text(status, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
                if (showAccountFallback && !showAllAccounts) {
                    TextButton(onClick = onShowAll) { Text(stringResource(R.string.show_all_saved_logins)) }
                }
            }
            if (showAllAccounts) {
                item {
                    Text(stringResource(R.string.these_logins_do_not_match_this),
                        color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
                }
            }
            items(accounts, key = { it.name }) { account ->
                val selected = account.name == selectedName
                Card(modifier = Modifier.fillMaxWidth()
                        .selectable(selected = selected, role = Role.RadioButton, onClick = { selectedName = account.name }),
                    colors = CardDefaults.cardColors(containerColor = if (selected)
                        MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surfaceContainer)) {
                    Row(Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        RadioButton(selected = selected, onClick = null)
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(account.username.ifBlank { account.name }, style = MaterialTheme.typography.titleMedium)
                            if (account.username.isNotBlank()) Text(account.name, style = MaterialTheme.typography.bodySmall)
                            Text("••••••••••••", style = MaterialTheme.typography.bodyLarge,
                                modifier = Modifier.semantics { contentDescription = resources.getString(R.string.password_hidden) })
                            if (account.url.isNotBlank()) Text(account.url, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
            if (accounts.isNotEmpty()) {
                item {
                    Button(onClick = { selectedAccount?.let(onSelect) }, enabled = selectedAccount != null,
                        modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
                        Text(stringResource(R.string.fill_login))
                    }
                    Text(stringResource(R.string.fills_the_form_you_choose_when), style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        item {
            TextButton(onClick = onCancel, enabled = !busy) { Text(stringResource(R.string.cancel)) }
        }
    }
}
