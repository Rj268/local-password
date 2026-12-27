package app.localpassword

import android.content.Context
import android.content.pm.PackageManager
import android.content.pm.Signature
import android.os.Build

/** Decides whether the app asking Autofill is a browser whose reported web domain can be believed. */
internal object BrowserTrust {
    @Volatile private var browsers: Map<String, Set<String>>? = null

    private fun browsers(context: Context): Map<String, Set<String>> = browsers ?: synchronized(this) {
        browsers ?: try {
            AutofillTrust.parseBrowsers(context.assets.open("trusted_browsers.json").bufferedReader().use { it.readText() })
        } catch (_: Exception) {
            emptyMap()
        }.also { browsers = it }
    }

    /** The app's certificates in use now, then those it proves it was signed with before. */
    private fun signers(context: Context, packageName: String): Pair<List<String>, List<String>> = try {
        val manager = context.packageManager
        val (current, earlier) = if (Build.VERSION.SDK_INT >= 28) {
            val info = manager.getPackageInfo(packageName, PackageManager.GET_SIGNING_CERTIFICATES).signingInfo
            val history = info?.takeIf { !it.hasMultipleSigners() }?.signingCertificateHistory
            info?.apkContentsSigners.orEmpty().toList() to history.orEmpty().toList()
        } else {
            @Suppress("DEPRECATION")
            manager.getPackageInfo(packageName, PackageManager.GET_SIGNATURES).signatures.orEmpty().toList() to emptyList()
        }
        fun prints(certificates: List<Signature>) = certificates.map { AutofillTrust.fingerprint(it.toByteArray()) }
        prints(current) to prints(earlier) - prints(current).toSet()
    } catch (_: Exception) {
        emptyList<String>() to emptyList()
    }

    fun origin(context: Context, packageName: String?, webDomain: String?): AutofillOrigin {
        val name = packageName.orEmpty()
        val (current, earlier) = signers(context, name)
        val trusted = webDomain != null && AutofillTrust.isTrustedBrowser(browsers(context), name, current)
        return AutofillOrigin(name, webDomain, trusted, current + earlier)
    }
}
