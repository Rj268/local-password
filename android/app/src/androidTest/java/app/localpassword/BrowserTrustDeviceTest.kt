package app.localpassword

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
    }
}
