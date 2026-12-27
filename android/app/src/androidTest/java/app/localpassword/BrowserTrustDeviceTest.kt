package app.localpassword

import android.os.ParcelFileDescriptor
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class BrowserTrustDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    @Test
    fun installedChromeIsTrustedToReportTheSite() {
        val installed = runCatching { context.packageManager.getPackageInfo("com.android.chrome", 0) }.isSuccess
        assumeTrue("Chrome is not installed on this device", installed)
        val origin = BrowserTrust.origin(context, "com.android.chrome", "www.example.com")
        assertTrue(origin.trustedBrowser)
        assertEquals("www.example.com", origin.site)
    }

    @Test
    fun anAppThatIsNotABrowserCannotClaimASite() {
        val origin = BrowserTrust.origin(context, instrumentation.context.packageName, "bank.example")
        assertFalse(origin.trustedBrowser)
        assertNull(origin.site)
        assertEquals("bank.example", origin.unverifiedDomain)
        assertTrue("Its signer is known", origin.signers.isNotEmpty())
    }

    @Test
    fun theSignersOfOtherAppsCanBeRead() {
        // Android 11 and later hide other apps unless the manifest asks to see them.
        val query = "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER"
        val lines = ParcelFileDescriptor.AutoCloseInputStream(instrumentation.uiAutomation.executeShellCommand(query))
            .bufferedReader().use { it.readLines() }
        val apps = lines.map { it.trim() }.filter { '/' in it }.map { it.substringBefore('/') }.toSet() - context.packageName
        assertTrue("Apps with an icon: $apps", apps.size >= 3)
        for (app in apps) {
            assertTrue(app, BrowserTrust.origin(context, app, null).signers.isNotEmpty())
            assertTrue(app, context.packageManager.getApplicationInfo(app, 0).loadLabel(context.packageManager).isNotEmpty())
        }
    }
}
