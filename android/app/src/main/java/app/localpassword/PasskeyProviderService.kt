package app.localpassword

import android.os.CancellationSignal
import android.os.OutcomeReceiver
import androidx.annotation.RequiresApi
import androidx.credentials.exceptions.ClearCredentialException
import androidx.credentials.exceptions.CreateCredentialException
import androidx.credentials.exceptions.GetCredentialException
import androidx.credentials.provider.AuthenticationAction
import androidx.credentials.provider.BeginCreateCredentialRequest
import androidx.credentials.provider.BeginCreateCredentialResponse
import androidx.credentials.provider.BeginCreatePublicKeyCredentialRequest
import androidx.credentials.provider.BeginGetCredentialRequest
import androidx.credentials.provider.BeginGetCredentialResponse
import androidx.credentials.provider.BeginGetPublicKeyCredentialOption
import androidx.credentials.provider.CreateEntry
import androidx.credentials.provider.CredentialProviderService
import androidx.credentials.provider.ProviderClearCredentialStateRequest

/**
 * Offers Local Password in Android's passkey sheet (Android 14 and later). The vault is
 * locked here, so this only offers Local Password when a trusted browser asks
 * for a website that may use passkeys; [PasskeyActivity] unlocks the vault and does the
 * rest. Other apps get nothing: only browsers can speak for a website without going online.
 */
@RequiresApi(34)
class PasskeyProviderService : CredentialProviderService() {
    private fun allowed(check: () -> Unit): Boolean = try {
        check()
        true
    } catch (_: PasskeyException) {
        false
    } catch (_: Exception) {
        false
    }

    override fun onBeginCreateCredentialRequest(
        request: BeginCreateCredentialRequest,
        cancellationSignal: CancellationSignal,
        callback: OutcomeReceiver<BeginCreateCredentialResponse, CreateCredentialException>
    ) {
        val create = request as? BeginCreatePublicKeyCredentialRequest
        val origin = PasskeyProvider.origin(this, request.callingAppInfo)
        val usable = create != null && origin != null && VaultFileStore.exists(this) &&
            allowed { PasskeyRequests.parseCreate(create.requestJson, origin, PasskeyProvider.rules(this)) }
        if (!usable) {
            callback.onResult(BeginCreateCredentialResponse())
            return
        }
        val entry = CreateEntry.Builder(
            getString(R.string.app_name),
            PasskeyProvider.pendingIntent(this, PasskeyActivity.intent(this, PasskeyActivity.MODE_CREATE))
        ).setDescription(getString(R.string.passkey_saved_in_your_encrypted_vault)).build()
        callback.onResult(BeginCreateCredentialResponse(createEntries = listOf(entry)))
    }

    override fun onBeginGetCredentialRequest(
        request: BeginGetCredentialRequest,
        cancellationSignal: CancellationSignal,
        callback: OutcomeReceiver<BeginGetCredentialResponse, GetCredentialException>
    ) {
        val origin = PasskeyProvider.origin(this, request.callingAppInfo)
        val options = request.beginGetCredentialOptions.filterIsInstance<BeginGetPublicKeyCredentialOption>()
        val usable = origin != null && VaultFileStore.exists(this) &&
            options.any { option -> allowed { PasskeyRequests.parseGet(option.requestJson, origin, PasskeyProvider.rules(this)) } }
        if (!usable) {
            callback.onResult(BeginGetCredentialResponse())
            return
        }
        val unlock = AuthenticationAction(
            getString(R.string.unlock_local_password),
            PasskeyProvider.pendingIntent(this, PasskeyActivity.intent(this, PasskeyActivity.MODE_UNLOCK))
        )
        callback.onResult(BeginGetCredentialResponse(authenticationActions = listOf(unlock)))
    }

    override fun onClearCredentialStateRequest(
        request: ProviderClearCredentialStateRequest,
        cancellationSignal: CancellationSignal,
        callback: OutcomeReceiver<Void?, ClearCredentialException>
    ) {
        // Nothing is remembered between sign-ins except the short-lived unlocked session.
        PasskeySessions.clear()
        callback.onResult(null)
    }
}
