package app.localpassword

import android.content.Context
import android.content.pm.PackageManager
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

    private fun signers(context: Context, packageName: String): List<String> = try {
        val manager = context.packageManager
        val certificates = if (Build.VERSION.SDK_INT >= 28) {
            val info = manager.getPackageInfo(packageName, PackageManager.GET_SIGNING_CERTIFICATES).signingInfo
            info?.apkContentsSigners.orEmpty().toList()
        } else {
            @Suppress("DEPRECATION")
            manager.getPackageInfo(packageName, PackageManager.GET_SIGNATURES).signatures.orEmpty().toList()
        }
        certificates.map { AutofillTrust.fingerprint(it.toByteArray()) }
    } catch (_: Exception) {
        emptyList()
    }

    fun origin(context: Context, packageName: String?, webDomain: String?): AutofillOrigin {
        val name = packageName.orEmpty()
        val trusted = webDomain != null && name.isNotEmpty() &&
            AutofillTrust.isTrustedBrowser(browsers(context), name, signers(context, name))
        return AutofillOrigin(name, webDomain, trusted)
    }
}
