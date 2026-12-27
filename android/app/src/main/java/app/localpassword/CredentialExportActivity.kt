package app.localpassword

import android.content.Intent
import android.os.Bundle
import android.view.MotionEvent
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.compose.setContent
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.credentials.providerevents.IntentHandler
import androidx.credentials.providerevents.exception.ImportCredentialsCancellationException
import androidx.credentials.providerevents.exception.ImportCredentialsException
import androidx.credentials.providerevents.exception.ImportCredentialsUnknownCallerException
import androidx.credentials.providerevents.exception.ImportCredentialsUnknownErrorException
import androidx.credentials.providerevents.transfer.ImportCredentialsResponse
import androidx.credentials.providerevents.transfer.ProviderImportCredentialsRequest
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import java.security.SecureRandom
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * The screen Android opens when another password manager imports from Local Password: the
 * user picked Local Password in Android's list of apps to import from.
 *
 * Nothing leaves until the user has read which app is asking and unlocked the vault
 * (passphrase, recovery key or biometrics); the unlock is the approval. A request that does
 * not carry Local Password's own entry id from that list is refused without showing
 * anything. The copy goes straight to the asking app through the file Android gave it.
 */
class CredentialExportActivity : FragmentActivity() {
    private var request: ProviderImportCredentialsRequest? = null
    private var appName by mutableStateOf("")
    private var enteredSecret by mutableStateOf("")
    private var error by mutableStateOf("")
    private var covered by mutableStateOf(false)
    private var status by mutableStateOf("")
    private var busy by mutableStateOf(false)
    private var done = false
    private val biometricStore by lazy { BiometricSecretStore(this) }
    private var biometricAvailable by mutableStateOf(false)
    private var activePrompt: BiometricPrompt? = null
    private val unlocker = VaultUnlocker(
        read = { withContext(Dispatchers.IO) { VaultFileStore.read(this@CredentialExportActivity) } },
        wipeRead = true
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        CrashDiagnostics.install(this)
        installVaultText(this)
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        val asked = try {
            IntentHandler.retrieveProviderImportCredentialsRequest(intent)
        } catch (_: RuntimeException) {
            null
        }
        if (asked == null || !CredentialTransfer.isOurEntry(this, asked.credId)) {
            answerError(ImportCredentialsUnknownCallerException())
            return
        }
        if (!VaultFileStore.exists(this)) return fail(getString(R.string.create_a_vault_in_local_password_first))
        request = asked
        appName = PasskeyProvider.appName(this, asked.callingAppInfo)
        onBackPressedDispatcher.addCallback(
            this,
            object : OnBackPressedCallback(true) {
                override fun handleOnBackPressed() {
                    if (!busy) cancel()
                }
            }
        )
        val appearance = getSharedPreferences("local-password", MODE_PRIVATE).getString("appearance", "light") ?: "light"
        setContent {
            LocalPasswordTheme(appearance) {
                Box(
                    modifier = Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.55f)).safeDrawingPadding().imePadding(),
                    contentAlignment = Alignment.BottomCenter
                ) {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp),
                        color = MaterialTheme.colorScheme.surface
                    ) {
                        ExportScreen(
                            appName = appName,
                            secret = enteredSecret,
                            error = if (covered) stringResource(R.string.another_app_covers_this_screen) else error,
                            status = status,
                            busy = busy,
                            biometricAvailable = biometricAvailable,
                            onSecretChange = { enteredSecret = it },
                            onUnlock = { unlock(enteredSecret) },
                            onBiometricUnlock = ::promptBiometric,
                            onCancel = { cancel() }
                        )
                    }
                }
            }
        }
    }

    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        covered = CoveredScreen.refuses(event.flags)
        return covered || super.dispatchTouchEvent(event)
    }

    override fun onResume() {
        super.onResume()
        biometricAvailable = getSharedPreferences("local-password", MODE_PRIVATE).getBoolean("biometric_unlock", false) &&
            biometricStore.isEnrolled() &&
            BiometricManager.from(this).canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) ==
            BiometricManager.BIOMETRIC_SUCCESS
    }

    override fun onStop() {
        if (!busy) {
            unlocker.cancel()
            val prompt = activePrompt
            activePrompt = null
            prompt?.cancelAuthentication()
            enteredSecret = ""
        }
        super.onStop()
    }

    /** Biometrics only when the user taps for it: they must read who is asking first. */
    private fun promptBiometric() {
        if (busy || done || activePrompt != null || !biometricAvailable || isFinishing ||
            !lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        ) {
            return
        }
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
                            unlock(biometricStore.decrypt(cipher))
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
                    .setSubtitle(getString(R.string.send_logins_to, appName))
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

    private fun unlock(secret: String) {
        val asked = request ?: return
        if (busy || done || secret.isBlank()) return
        val attempt = unlocker.begin()
        lifecycleScope.launch {
            busy = true
            error = ""
            status = getString(R.string.unlocking_vault)
            try {
                val vault = unlocker.open(secret, attempt) ?: return@launch
                enteredSecret = ""
                status = getString(R.string.sending_logins)
                val sent = try {
                    withContext(Dispatchers.IO) {
                        val accountId = ByteArray(16).also { SecureRandom().nextBytes(it) }
                        val header = CredentialExchange.exportHeader(vault.items, accountId)
                        val wanted = CredentialTransfer.onlyTypes(header, asked.request.credentialTypes)
                        val count = wanted.getJSONArray("accounts").getJSONObject(0).getJSONArray("items").length()
                        IntentHandler.setImportCredentialsResponse(
                            this@CredentialExportActivity,
                            asked.uri,
                            Intent(),
                            ImportCredentialsResponse(wanted.toString())
                        )
                        count
                    }
                } finally {
                    vault.dek.fill(0)
                }
                done = true
                if (getSharedPreferences("local-password", MODE_PRIVATE).getBoolean(ActivityLog.PREF_ENABLED, false)) {
                    ActivityLog.note(ActivityLog.file(this@CredentialExportActivity), "export_app", mapOf("entries" to sent))
                }
                Toast.makeText(
                    this@CredentialExportActivity,
                    resources.getQuantityString(R.plurals.sent_logins_to, sent, sent, appName),
                    Toast.LENGTH_LONG
                ).show()
                setResult(RESULT_OK, Intent())
                finish()
            } catch (exc: CancellationException) {
                throw exc
            } catch (exc: Exception) {
                if (!unlocker.isCurrent(attempt)) return@launch
                error = if (exc is VaultException) {
                    exc.message ?: getString(R.string.could_not_unlock_the_vault)
                } else {
                    getString(R.string.could_not_send_logins)
                }
                status = ""
            } finally {
                busy = false
            }
        }
    }

    private fun answerError(exception: ImportCredentialsException) {
        val result = Intent()
        IntentHandler.setImportCredentialsException(result, exception)
        setResult(RESULT_OK, result)
        finish()
    }

    private fun fail(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show()
        answerError(ImportCredentialsUnknownErrorException(message))
    }

    private fun cancel() {
        unlocker.cancel()
        answerError(ImportCredentialsCancellationException())
    }
}

@Composable
private fun ExportScreen(
    appName: String,
    secret: String,
    error: String,
    status: String,
    busy: Boolean,
    biometricAvailable: Boolean,
    onSecretChange: (String) -> Unit,
    onUnlock: () -> Unit,
    onBiometricUnlock: () -> Unit,
    onCancel: () -> Unit
) {
    Column(
        modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text(
            stringResource(R.string.send_logins_to, appName),
            style = MaterialTheme.typography.titleLarge,
            fontWeight = FontWeight.SemiBold
        )
        Text(stringResource(R.string.send_logins_explained, appName), style = MaterialTheme.typography.bodyMedium)
        Text(
            stringResource(R.string.send_logins_only_if_you_started),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        OutlinedTextField(
            value = secret,
            onValueChange = onSecretChange,
            label = { Text(stringResource(R.string.passphrase_or_recovery_key)) },
            singleLine = true,
            enabled = !busy,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            modifier = Modifier.fillMaxWidth()
        )
        if (error.isNotEmpty()) {
            Text(
                error,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Assertive }
            )
        }
        if (status.isNotEmpty()) {
            Text(status, style = MaterialTheme.typography.bodySmall, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Button(onClick = onUnlock, enabled = !busy && secret.isNotBlank()) { Text(stringResource(R.string.unlock_and_send)) }
            if (biometricAvailable) {
                TextButton(onClick = onBiometricUnlock, enabled = !busy) { Text(stringResource(R.string.unlock_with_biometrics)) }
            }
            TextButton(onClick = onCancel, enabled = !busy) { Text(stringResource(R.string.cancel)) }
        }
    }
}
