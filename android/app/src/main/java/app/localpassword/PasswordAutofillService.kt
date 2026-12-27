package app.localpassword

import android.app.PendingIntent
import android.app.assist.AssistStructure
import android.content.Intent
import android.service.autofill.AutofillService
import android.service.autofill.Dataset
import android.service.autofill.FillCallback
import android.service.autofill.FillRequest
import android.service.autofill.FillResponse
import android.service.autofill.SaveCallback
import android.service.autofill.SaveInfo
import android.service.autofill.SaveRequest
import android.view.autofill.AutofillId
import android.widget.RemoteViews
import java.util.concurrent.atomic.AtomicInteger

class PasswordAutofillService : AutofillService() {
    override fun onCreate() {
        super.onCreate()
        CrashDiagnostics.install(this)
    }

    override fun onFillRequest(request: FillRequest, cancellationSignal: android.os.CancellationSignal, callback: FillCallback) {
        try {
            if (cancellationSignal.isCanceled) {
                callback.onSuccess(null)
                return
            }
            val structure = request.fillContexts.lastOrNull()?.structure
            val fields = structure?.let { AutofillTargetFields.from(it) }
            val requester = structure?.activityComponent?.packageName
            if (requester == packageName || fields == null || (fields.passwordId == null && fields.newPasswordId == null)) {
                callback.onSuccess(null)
                return
            }
            val response = FillResponse.Builder()
            fields.saveInfo()?.let(response::setSaveInfo)
            val passwordId = fields.passwordId
            if (passwordId != null) {
                val origin = BrowserTrust.origin(this, requester, fields.webDomain)
                val authIntent = Intent(this, AutofillAuthenticationActivity::class.java)
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                    if (android.os.Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                val authentication = PendingIntent.getActivity(
                    this,
                    requestIds.incrementAndGet(),
                    authIntent,
                    flags
                )
                val presentation = RemoteViews(packageName, R.layout.autofill_suggestion).apply {
                    setTextViewText(
                        R.id.autofill_label,
                        origin.site?.let { getString(R.string.use_saved_password_for_local_password, it) }
                            ?: getString(R.string.use_saved_password_local_password)
                    )
                }

                @Suppress("DEPRECATION") // RemoteViews constructor supports API 26+, our minimum SDK.
                val lockedDataset = Dataset.Builder(presentation)
                    .apply {
                        setValue(passwordId, null, presentation)
                        fields.usernameId?.let { setValue(it, null, presentation) }
                    }
                    .setAuthentication(authentication.intentSender)
                    .build()
                response.addDataset(lockedDataset)
            }
            callback.onSuccess(response.build())
        } catch (_: Exception) {
            callback.onFailure(getString(R.string.local_password_could_not_prepare_autofill))
        }
    }

    override fun onSaveRequest(request: SaveRequest, callback: SaveCallback) {
        try {
            val structures = request.fillContexts.map { it.structure }
            val forms = structures.map { AutofillTargetFields.from(it) }
            val form = forms.lastOrNull { it.newPasswordValue.isNotEmpty() } ?: forms.lastOrNull { it.passwordValue.isNotEmpty() }
            if (form == null) {
                callback.onFailure(getString(R.string.there_was_no_password_to_save))
                return
            }
            val requester = structures.lastOrNull()?.activityComponent?.packageName
            if (requester == null || requester == packageName) {
                callback.onFailure(getString(R.string.there_was_no_password_to_save))
                return
            }
            val origin = BrowserTrust.origin(this, requester, form.webDomain)
            // Some sign-ins ask for the username on a page before the password.
            val username = form.usernameValue.ifBlank {
                forms.lastOrNull { it.usernameValue.isNotBlank() && it.webDomain.equals(form.webDomain, ignoreCase = true) }
                    ?.usernameValue.orEmpty()
            }
            val password = form.newPasswordValue.ifEmpty { form.passwordValue }
            val token = PendingAutofillSaves.put(PendingAutofillSave(origin, username, password))
            val intent = Intent(this, AutofillAuthenticationActivity::class.java)
                .putExtra(AutofillAuthenticationActivity.EXTRA_SAVE_TOKEN, token)
            if (android.os.Build.VERSION.SDK_INT >= 28) {
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                val pending = PendingIntent.getActivity(this, requestIds.incrementAndGet(), intent, flags)
                callback.onSuccess(pending.intentSender)
            } else {
                startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                callback.onSuccess()
            }
        } catch (_: Exception) {
            callback.onFailure(getString(R.string.local_password_could_not_save_this_login))
        }
    }

    companion object {
        private val requestIds = AtomicInteger()
    }
}

internal data class AutofillTargetFields(
    val usernameId: AutofillId?,
    val passwordId: AutofillId?,
    val webDomain: String?,
    val newPasswordId: AutofillId? = null,
    val saveUsernameId: AutofillId? = usernameId,
    val usernameValue: String = "",
    val passwordValue: String = "",
    val newPasswordValue: String = ""
) {
    /** Asks Android to offer saving when the form is submitted; null when there is no password to save. */
    fun saveInfo(): SaveInfo? {
        val password = newPasswordId ?: passwordId ?: return null
        val type = SaveInfo.SAVE_DATA_TYPE_PASSWORD or if (saveUsernameId != null) SaveInfo.SAVE_DATA_TYPE_USERNAME else 0
        return SaveInfo.Builder(type, arrayOf(password))
            .apply { saveUsernameId?.let { setOptionalIds(arrayOf(it)) } }
            .setFlags(SaveInfo.FLAG_SAVE_ON_ALL_VIEWS_INVISIBLE)
            .build()
    }

    companion object {
        fun from(structure: AssistStructure): AutofillTargetFields {
            val fields = mutableListOf<ScreenField<AutofillId>>()

            fun visit(node: AssistStructure.ViewNode, inheritedDomain: String?) {
                val domain = node.webDomain?.trim()?.takeIf { it.isNotEmpty() } ?: inheritedDomain
                node.autofillId?.let { id ->
                    val value = node.autofillValue?.takeIf { it.isText }?.textValue?.toString().orEmpty()
                    val field = ScreenField(id, node.inputType, node.autofillHints.orEmpty().toList(), domain, value)
                    if (AutofillFieldRules.isLoginField(field)) fields += field
                }
                for (index in 0 until node.childCount) visit(node.getChildAt(index), domain)
            }

            for (index in 0 until structure.windowNodeCount) {
                visit(structure.getWindowNodeAt(index).rootViewNode, null)
            }
            val form = AutofillFieldRules.signInForm(fields)
            return AutofillTargetFields(
                form.username?.id,
                form.password?.id,
                form.domain,
                form.newPassword?.id,
                form.saveUsername?.id,
                form.saveUsername?.value.orEmpty(),
                form.password?.value.orEmpty(),
                form.newPassword?.value.orEmpty()
            )
        }
    }
}
