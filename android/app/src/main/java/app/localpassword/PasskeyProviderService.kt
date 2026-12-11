package app.localpassword

import android.os.CancellationSignal
import android.os.OutcomeReceiver
import androidx.annotation.RequiresApi
import androidx.credentials.exceptions.ClearCredentialException
import androidx.credentials.exceptions.CreateCredentialException
import androidx.credentials.exceptions.GetCredentialException
import androidx.credentials.provider.Action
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
 * locked here, so this only offers Local Password when a trusted browser asks;
 * [PasskeyActivity] checks the website, unlocks the vault and does the rest, and explains
 * any problem (no vault yet, a request it cannot use) instead of Local Password missing. Other apps get nothing: only browsers can speak for a website without going online.
 */
@RequiresApi(34)
class PasskeyProviderService : CredentialProviderService() {
    override fun onBeginCreateCredentialRequest(
        request: BeginCreateCredentialRequest,
        cancellationSignal: CancellationSignal,
        callback: OutcomeReceiver<BeginCreateCredentialResponse, CreateCredentialException>
    ) {
        val create = request as? BeginCreatePublicKeyCredentialRequest
        val origin = PasskeyProvider.origin(this, request.callingAppInfo)
        // Only a trusted browser gets an answer. For one, Local Password is offered even
        // without a vault or with a request it cannot use: the screen then says why,
        // instead of Local Password silently missing from Android's list.
        if (create == null || origin == null) {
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
        if (origin == null || options.isEmpty()) {
            callback.onResult(BeginGetCredentialResponse())
            return
        }
        val unlock = AuthenticationAction(
            getString(R.string.unlock_local_password),
            PasskeyProvider.pendingIntent(this, PasskeyActivity.intent(this, PasskeyActivity.MODE_UNLOCK))
        )
        // Android's sign-in suggestions (form autofill) show only the preferred provider's
        // actions while it is locked, not its unlock entry, so the same unlock is offered as one.
        val choose = Action(
            getString(R.string.use_a_passkey_from_local_password),
            PasskeyProvider.pendingIntent(this, PasskeyActivity.intent(this, PasskeyActivity.MODE_CHOOSE))
        )
        callback.onResult(BeginGetCredentialResponse(authenticationActions = listOf(unlock), actions = listOf(choose)))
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
