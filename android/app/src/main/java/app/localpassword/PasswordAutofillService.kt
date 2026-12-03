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
import java.util.Locale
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
            val fields = structures.map { AutofillTargetFields.from(it) }
            val password = fields.lastOrNull { it.newPasswordValue.isNotEmpty() }?.newPasswordValue
                ?: fields.lastOrNull { it.passwordValue.isNotEmpty() }?.passwordValue
            if (password.isNullOrEmpty()) {
                callback.onFailure(getString(R.string.there_was_no_password_to_save))
                return
            }
            val requester = structures.lastOrNull()?.activityComponent?.packageName
            if (requester == null || requester == packageName) {
                callback.onFailure(getString(R.string.there_was_no_password_to_save))
                return
            }
            val domain = fields.lastOrNull { it.webDomain != null }?.webDomain
            val origin = BrowserTrust.origin(this, requester, domain)
            val username = fields.lastOrNull { it.usernameValue.isNotBlank() }?.usernameValue.orEmpty()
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
            var username: AutofillId? = null
            var saveUsername: AutofillId? = null
            var password: AutofillId? = null
            var newPassword: AutofillId? = null
            var domain: String? = null
            var usernameValue = ""
            var passwordValue = ""
            var newPasswordValue = ""

            fun text(node: AssistStructure.ViewNode): String = node.autofillValue?.takeIf { it.isText }?.textValue?.toString().orEmpty()

            fun visit(node: AssistStructure.ViewNode, inheritedDomain: String?) {
                val nodeDomain = node.webDomain?.trim()?.takeIf { it.isNotEmpty() } ?: inheritedDomain
                val id = node.autofillId
                val hints = node.autofillHints.orEmpty().map { it.lowercase(Locale.ROOT) }
                if (id != null) {
                    if (password == null && AutofillFieldRules.isPassword(node.inputType, hints)) {
                        password = id
                        passwordValue = text(node)
                        domain = nodeDomain
                    } else if (newPassword == null && AutofillFieldRules.isNewPassword(hints)) {
                        newPassword = id
                        newPasswordValue = text(node)
                        if (domain == null) domain = nodeDomain
                    }
                    if (username == null && AutofillFieldRules.isUsername(node.inputType, hints)) username = id
                    if (saveUsername == null && AutofillFieldRules.isSaveUsername(node.inputType, hints)) {
                        saveUsername = id
                        usernameValue = text(node)
                    }
                }

                for (index in 0 until node.childCount) visit(node.getChildAt(index), nodeDomain)
            }

            for (index in 0 until structure.windowNodeCount) {
                visit(structure.getWindowNodeAt(index).rootViewNode, null)
            }
            return AutofillTargetFields(
                username,
                password,
                domain,
                newPassword,
                saveUsername,
                usernameValue,
                passwordValue,
                newPasswordValue
            )
        }
    }
}
