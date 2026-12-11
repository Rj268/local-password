package app.localpassword

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.compose.setContent
import androidx.annotation.RequiresApi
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
import androidx.compose.material3.OutlinedButton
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
import androidx.credentials.CreatePublicKeyCredentialRequest
import androidx.credentials.CreatePublicKeyCredentialResponse
import androidx.credentials.GetCredentialResponse
import androidx.credentials.GetPublicKeyCredentialOption
import androidx.credentials.PublicKeyCredential
import androidx.credentials.exceptions.CreateCredentialCancellationException
import androidx.credentials.exceptions.CreateCredentialUnknownException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialUnknownException
import androidx.credentials.exceptions.domerrors.InvalidStateError
import androidx.credentials.exceptions.publickeycredential.CreatePublicKeyCredentialDomException
import androidx.credentials.provider.BeginGetCredentialResponse
import androidx.credentials.provider.BeginGetPublicKeyCredentialOption
import androidx.credentials.provider.CallingAppInfo
import androidx.credentials.provider.CredentialEntry
import androidx.credentials.provider.PendingIntentHandler
import androidx.credentials.provider.PublicKeyCredentialEntry
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * The passkey screen Android opens from [PasskeyProviderService]. Every passkey action
 * starts with unlocking the vault (passphrase, recovery key or biometrics), which is also
 * the user's approval and why answers carry the user-verified flag.
 *
 * - [MODE_CREATE]: the user chose Local Password to save a new passkey.
 * - [MODE_UNLOCK]: the user chose the unlock action in the sign-in sheet; the
 *   matching passkeys go back to Android's list, kept unlocked for [PasskeySessions.TTL_MS].
 * - [MODE_SIGN]: the user picked one of those passkeys; it signs the sign-in.
 * - [MODE_CHOOSE]: the user chose Local Password's action, which is what Android shows in a
 *   website's sign-in suggestions (form autofill) while the vault is locked. After the
 *   unlock the user picks the passkey here, and it signs the sign-in.
 */
@RequiresApi(34)
class PasskeyActivity : FragmentActivity() {
    private var mode = MODE_UNLOCK
    private var origin = ""
    private var site by mutableStateOf("")
    private var appName by mutableStateOf("")
    private var account by mutableStateOf("")
    private var enteredSecret by mutableStateOf("")
    private var error by mutableStateOf("")
    private var status by mutableStateOf("")
    private var busy by mutableStateOf(false)
    private var vaultOpen = false
    private var opened: OpenVault? = null
    private val biometricStore by lazy { BiometricSecretStore(this) }
    private var biometricAvailable by mutableStateOf(false)
    private var biometricAttempted = false
    private var activePrompt: BiometricPrompt? = null

    private var create: PasskeyRequests.Create? = null
    private var getOptions: List<Pair<BeginGetPublicKeyCredentialOption, PasskeyRequests.Get>> = emptyList()
    private var signOption: GetPublicKeyCredentialOption? = null
    private var signRequest: PasskeyRequests.Get? = null
    private var choices by mutableStateOf<List<PasskeyRequests.Match>>(emptyList())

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
        read = { withContext(Dispatchers.IO) { VaultFileStore.read(this@PasskeyActivity) } },
        wipeRead = true
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        CrashDiagnostics.install(this)
        installVaultText(this)
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        mode = intent.getStringExtra(EXTRA_MODE) ?: MODE_UNLOCK
        if (!readRequest()) return
        if (!VaultFileStore.exists(this)) return fail(getString(R.string.create_a_vault_in_local_password_first))
        if (mode == MODE_SIGN) {
            val saved = PasskeySessions.take(intent.getStringExtra(EXTRA_TOKEN), intent.getStringExtra(EXTRA_CREDENTIAL))
            if (saved != null) {
                sign(JSONObject(saved))
                return
            }
        }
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
                        PasskeyScreen(
                            title = if (mode == MODE_CREATE) {
                                stringResource(R.string.save_a_passkey_for, site)
                            } else {
                                stringResource(R.string.sign_in_to_with_a_passkey, site)
                            },
                            notice = stringResource(R.string.passkey_asked_by, appName, origin),
                            account = account,
                            choices = choices.map { it.passkey.optString("user_name").ifEmpty { it.itemName } },
                            onChoose = { index -> choices.getOrNull(index)?.let { sign(it.passkey) } },
                            secret = enteredSecret,
                            error = error,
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

    /** Reads what Android sent; false (and the screen closes) when it can't be answered. */
    private fun readRequest(): Boolean {
        try {
            val rules = PasskeyProvider.rules(this)
            val info: CallingAppInfo
            when (mode) {
                MODE_CREATE -> {
                    val request = PendingIntentHandler.retrieveProviderCreateCredentialRequest(intent)
                        ?: return failed(getString(R.string.passkey_request_not_usable))
                    val calling = request.callingRequest as? CreatePublicKeyCredentialRequest
                        ?: return failed(getString(R.string.passkey_request_not_usable))
                    info = request.callingAppInfo
                    origin = PasskeyProvider.origin(this, info) ?: return failed(getString(R.string.passkey_request_not_usable))
                    val parsed = PasskeyRequests.parseCreate(calling.requestJson, origin, rules)
                    create = parsed
                    site = parsed.rpId
                    account = parsed.userName.ifEmpty { parsed.userDisplayName }
                }

                MODE_SIGN, MODE_CHOOSE -> {
                    val request = PendingIntentHandler.retrieveProviderGetCredentialRequest(intent)
                        ?: return failed(getString(R.string.passkey_request_not_usable))
                    val option = request.credentialOptions.filterIsInstance<GetPublicKeyCredentialOption>().firstOrNull()
                        ?: return failed(getString(R.string.passkey_request_not_usable))
                    info = request.callingAppInfo
                    origin = PasskeyProvider.origin(this, info) ?: return failed(getString(R.string.passkey_request_not_usable))
                    val parsed = PasskeyRequests.parseGet(option.requestJson, origin, rules)
                    signOption = option
                    signRequest = parsed
                    site = parsed.rpId
                }

                else -> {
                    val request = PendingIntentHandler.retrieveBeginGetCredentialRequest(intent)
                        ?: return failed(getString(R.string.passkey_request_not_usable))
                    val calling = request.callingAppInfo ?: return failed(getString(R.string.passkey_request_not_usable))
                    info = calling
                    origin = PasskeyProvider.origin(this, info) ?: return failed(getString(R.string.passkey_request_not_usable))
                    getOptions =
                        request.beginGetCredentialOptions.filterIsInstance<BeginGetPublicKeyCredentialOption>().mapNotNull { option ->
                            try {
                                option to PasskeyRequests.parseGet(option.requestJson, origin, rules)
                            } catch (_: PasskeyException) {
                                null
                            }
                        }
                    site = getOptions.firstOrNull()?.second?.rpId ?: return failed(getString(R.string.passkey_request_not_usable))
                }
            }
            appName = PasskeyProvider.appName(this, info)
            return true
        } catch (_: PasskeyException) {
            return failed(getString(R.string.passkey_request_not_usable))
        } catch (_: RuntimeException) {
            return failed(getString(R.string.passkey_request_not_usable))
        }
    }

    private fun failed(message: String): Boolean {
        fail(message)
        return false
    }

    override fun onResume() {
        super.onResume()
        biometricAvailable = getSharedPreferences("local-password", MODE_PRIVATE).getBoolean("biometric_unlock", false) &&
            biometricStore.isEnrolled() &&
            BiometricManager.from(this).canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) ==
            BiometricManager.BIOMETRIC_SUCCESS
        maybePromptBiometric()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) maybePromptBiometric()
    }

    override fun onStop() {
        unlocker.cancel()
        val prompt = activePrompt
        activePrompt = null
        prompt?.cancelAuthentication()
        biometricAttempted = false
        enteredSecret = ""
        // Unlocked passkeys waiting for a pick are not kept once the screen is left.
        choices = emptyList()
        if (!busy) forgetVault()
        super.onStop()
    }

    override fun onDestroy() {
        forgetVault()
        super.onDestroy()
    }

    private fun forgetVault() {
        opened?.dek?.fill(0)
        opened = null
        vaultOpen = false
    }

    private fun maybePromptBiometric() {
        if (!biometricAttempted && window.decorView.hasWindowFocus()) promptBiometric()
    }

    private fun promptBiometric() {
        if (busy || vaultOpen || activePrompt != null || !biometricAvailable || isFinishing ||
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
                    .setSubtitle(
                        if (mode ==
                            MODE_CREATE
                        ) {
                            getString(R.string.save_a_passkey_for, site)
                        } else {
                            getString(R.string.sign_in_to_with_a_passkey, site)
                        }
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

    private fun unlock(secret: String) {
        if (busy || secret.isBlank()) return
        val attempt = unlocker.begin()
        lifecycleScope.launch {
            busy = true
            error = ""
            status = getString(R.string.unlocking_vault)
            var next: (() -> Unit)? = null
            try {
                val vault = unlocker.open(secret, attempt) ?: return@launch
                forgetVault()
                opened = vault
                vaultOpen = true
                enteredSecret = ""
                status = ""
                next = when (mode) {
                    MODE_CREATE -> ({ save(vault.items) })
                    MODE_SIGN -> ({ signFrom(vault.items) })
                    MODE_CHOOSE -> ({ choose(vault.items) })
                    else -> ({ offer(vault.items) })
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
                next?.invoke()
            }
        }
    }

    /** MODE_UNLOCK: hands Android the passkeys that match, for the user to pick one. */
    private fun offer(items: List<SavedPassword>) {
        val entries = mutableListOf<CredentialEntry>()
        val unlocked = LinkedHashMap<String, String>()
        // The session keeps this map, filled below, so the picks can name it by token.
        val token = PasskeySessions.put(unlocked)
        for ((option, request) in getOptions) {
            for (match in PasskeyRequests.matches(items, request)) {
                val id = match.passkey.getString("credential_id")
                unlocked[id] = match.passkey.toString()
                val user = match.passkey.optString("user_name").ifEmpty { match.itemName }
                val pick = intent(this, MODE_SIGN).putExtra(EXTRA_TOKEN, token).putExtra(EXTRA_CREDENTIAL, id)
                entries += PublicKeyCredentialEntry.Builder(this, user, PasskeyProvider.pendingIntent(this, pick), option)
                    .setDisplayName(match.passkey.optString("user_display_name").ifEmpty { match.itemName })
                    .build()
            }
        }
        forgetVault()
        if (entries.isEmpty()) {
            PasskeySessions.take(token, "")
            Toast.makeText(this, getString(R.string.no_passkey_for_is_saved, site), Toast.LENGTH_LONG).show()
        }
        val result = Intent()
        PendingIntentHandler.setBeginGetCredentialResponse(result, BeginGetCredentialResponse(credentialEntries = entries))
        setResult(RESULT_OK, result)
        finish()
    }

    /** MODE_CHOOSE: signs with the only matching passkey, or lists them for the user to pick. */
    private fun choose(items: List<SavedPassword>) {
        val request = signRequest ?: return fail(getString(R.string.passkey_request_not_usable))
        val matches = PasskeyRequests.matches(items, request)
        forgetVault()
        when (matches.size) {
            0 -> fail(getString(R.string.no_passkey_for_is_saved, site))
            1 -> sign(matches.single().passkey)
            else -> choices = matches
        }
    }

    /** MODE_SIGN after an unlock: the session had expired, so the passkey comes from the vault. */
    private fun signFrom(items: List<SavedPassword>) {
        val request = signRequest ?: return fail(getString(R.string.passkey_request_not_usable))
        val match = PasskeyRequests.find(items, request.rpId, intent.getStringExtra(EXTRA_CREDENTIAL).orEmpty())
        forgetVault()
        if (match == null) return fail(getString(R.string.no_passkey_for_is_saved, site))
        sign(match.passkey)
    }

    private fun sign(passkey: JSONObject) {
        val request = signRequest
        val option = signOption
        val id = passkey.optString("credential_id")
        if (request == null || option == null || passkey.optString("rp_id") != request.rpId ||
            (request.allowed.isNotEmpty() && id !in request.allowed)
        ) {
            return fail(getString(R.string.passkey_request_not_usable))
        }
        val answer = try {
            PasskeyRequests.signIn(passkey, request, origin, option.clientDataHash)
        } catch (_: Exception) {
            return fail(getString(R.string.passkey_request_not_usable))
        }
        val result = Intent()
        PendingIntentHandler.setGetCredentialResponse(result, GetCredentialResponse(PublicKeyCredential(answer.toString())))
        setResult(RESULT_OK, result)
        finish()
    }

    /** MODE_CREATE: makes the passkey, saves it in the vault, then answers the website. */
    private fun save(items: List<SavedPassword>) {
        val request = create ?: return fail(getString(R.string.passkey_request_not_usable))
        if (PasskeyRequests.alreadySaved(items, request)) {
            forgetVault()
            val result = Intent()
            PendingIntentHandler.setCreateCredentialException(
                result,
                CreatePublicKeyCredentialDomException(InvalidStateError(), getString(R.string.passkey_already_saved))
            )
            Toast.makeText(this, R.string.passkey_already_saved, Toast.LENGTH_LONG).show()
            setResult(RESULT_OK, result)
            finish()
            return
        }
        lifecycleScope.launch {
            busy = true
            status = getString(R.string.saving_passkey)
            var savedIn = ""
            try {
                val passkey = PasskeySigning.newPasskey(
                    request.rpId,
                    request.rpName,
                    request.userHandle,
                    request.userName,
                    request.userDisplayName,
                    Vault.utcNow()
                )
                val saved = writer.update { current ->
                    PasskeyRequests.withPasskey(current, passkey).also { savedIn = it.second }.first
                }
                if (saved == null) {
                    fail(getString(R.string.local_password_could_not_save_this_passkey))
                    return@launch
                }
                val answer = PasskeyRequests.registration(passkey, request, origin)
                val result = Intent()
                PendingIntentHandler.setCreateCredentialResponse(result, CreatePublicKeyCredentialResponse(answer.toString()))
                Toast.makeText(this@PasskeyActivity, getString(R.string.passkey_saved_in, savedIn), Toast.LENGTH_SHORT).show()
                setResult(RESULT_OK, result)
                finish()
            } catch (exc: CancellationException) {
                throw exc
            } catch (exc: VaultException) {
                error = exc.message ?: getString(R.string.local_password_could_not_save_this_passkey)
                status = ""
            } catch (_: Exception) {
                fail(getString(R.string.local_password_could_not_save_this_passkey))
            } finally {
                busy = false
                forgetVault()
            }
        }
    }

    /** Closes with an error Android shows to the website (as a failed request). */
    private fun fail(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show()
        val result = Intent()
        when (mode) {
            MODE_CREATE -> PendingIntentHandler.setCreateCredentialException(result, CreateCredentialUnknownException(message))

            MODE_SIGN, MODE_CHOOSE -> PendingIntentHandler.setGetCredentialException(result, GetCredentialUnknownException(message))

            else -> {
                setResult(RESULT_CANCELED)
                finish()
                return
            }
        }
        setResult(RESULT_OK, result)
        finish()
    }

    private fun cancel() {
        val result = Intent()
        when (mode) {
            MODE_CREATE -> PendingIntentHandler.setCreateCredentialException(result, CreateCredentialCancellationException())

            MODE_SIGN, MODE_CHOOSE -> PendingIntentHandler.setGetCredentialException(result, GetCredentialCancellationException())

            else -> {
                setResult(RESULT_CANCELED)
                finish()
                return
            }
        }
        setResult(RESULT_OK, result)
        finish()
    }

    companion object {
        const val MODE_CREATE = "create"
        const val MODE_UNLOCK = "unlock"
        const val MODE_SIGN = "sign"
        const val MODE_CHOOSE = "choose"
        private const val EXTRA_MODE = "app.localpassword.extra.PASSKEY_MODE"
        private const val EXTRA_TOKEN = "app.localpassword.extra.PASSKEY_TOKEN"
        private const val EXTRA_CREDENTIAL = "app.localpassword.extra.PASSKEY_CREDENTIAL"

        fun intent(context: Context, mode: String): Intent = Intent(context, PasskeyActivity::class.java).putExtra(EXTRA_MODE, mode)
    }
}

@Composable
private fun PasskeyScreen(
    title: String,
    notice: String,
    account: String,
    choices: List<String>,
    onChoose: (Int) -> Unit,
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
        Text(title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
        if (account.isNotEmpty()) Text(stringResource(R.string.passkey_for_account, account), style = MaterialTheme.typography.bodyMedium)
        Text(notice, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        if (choices.isNotEmpty()) {
            Text(stringResource(R.string.choose_a_passkey), style = MaterialTheme.typography.titleMedium)
            choices.forEachIndexed { index, name ->
                OutlinedButton(onClick = { onChoose(index) }, modifier = Modifier.fillMaxWidth()) { Text(name) }
            }
            TextButton(onClick = onCancel) { Text(stringResource(R.string.cancel)) }
            return@Column
        }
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
            Button(onClick = onUnlock, enabled = !busy && secret.isNotBlank()) { Text(stringResource(R.string.unlock)) }
            if (biometricAvailable) {
                TextButton(onClick = onBiometricUnlock, enabled = !busy) { Text(stringResource(R.string.unlock_with_biometrics)) }
            }
            TextButton(onClick = onCancel) { Text(stringResource(R.string.cancel)) }
        }
    }
}
