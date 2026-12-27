package app.localpassword

import java.io.File
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

class AutofillTrustTest {
    private val chromeCert = "F0:FD:6C:5B:41:0F:25:CB:25:C3:B5:33:46:C8:97:2F:AE:30:F8:EE:74:11:DF:91:04:80:AD:6B:2D:60:DB:83"
    private val browsers = mapOf("com.android.chrome" to setOf(chromeCert))
    private val bank = SavedPassword("Bank", "secret", username = "ana", url = "https://www.bank.example/login")

    private val bundled: Map<String, Set<String>> by lazy {
        val asset = generateSequence(File("").absoluteFile) { it.parentFile }
            .map { File(it, "app/src/main/assets/trusted_browsers.json") }
            .first { it.isFile }
        AutofillTrust.parseBrowsers(asset.readText())
    }

    @Test
    fun aBrowserIsTrustedOnlyWithItsOwnCertificate() {
        assertTrue(AutofillTrust.isTrustedBrowser(browsers, "com.android.chrome", listOf(chromeCert.lowercase().replace(":", ""))))
        assertFalse(AutofillTrust.isTrustedBrowser(browsers, "com.android.chrome", listOf("00:11")))
        assertFalse(AutofillTrust.isTrustedBrowser(browsers, "com.android.chrome", listOf(chromeCert, "00:11")))
        assertFalse(AutofillTrust.isTrustedBrowser(browsers, "com.android.chrome", emptyList()))
        assertFalse(AutofillTrust.isTrustedBrowser(browsers, "com.example.phish", listOf(chromeCert)))
    }

    @Test
    fun theBundledAllowlistHasTheMainBrowsersWithFullFingerprints() {
        for (name in listOf(
            "com.android.chrome",
            "org.mozilla.firefox",
            "com.microsoft.emmx",
            "com.brave.browser",
            "com.sec.android.app.sbrowser"
        )) {
            assertTrue(bundled[name].orEmpty().isNotEmpty(), name)
        }
        assertTrue(chromeCert in bundled.getValue("com.android.chrome"))
        bundled.values.flatten().forEach { assertEquals(95, it.length, it) }
    }

    @Test
    fun aDomainFromAnAppThatIsNotATrustedBrowserMatchesNothing() {
        val phish = AutofillOrigin("com.example.phish", "bank.example", trustedBrowser = false)
        assertNull(phish.site)
        assertEquals("bank.example", phish.unverifiedDomain)
        assertFalse(AutofillTrust.matches(bank, phish))
        assertTrue(AutofillTrust.matches(bank, AutofillOrigin("com.android.chrome", "bank.example", trustedBrowser = true)))
    }

    @Test
    fun appsMatchTheLoginsLinkedToThem() {
        val origin = AutofillOrigin("com.bank.app", null, trustedBrowser = false)
        assertFalse(AutofillTrust.matches(bank, origin))
        val linked = AutofillTrust.withLinkedApp(bank, origin)
        assertTrue(AutofillTrust.matches(linked, origin))
        assertEquals(linked, AutofillTrust.withLinkedApp(linked, origin))
        val other = AutofillTrust.withLinkedApp(linked, AutofillOrigin("com.other", null, trustedBrowser = false))
        assertEquals(listOf("com.bank.app", "com.other"), AutofillTrust.linkedApps(other))
    }

    @Test
    fun anAppWithTheSameNameButAnotherSignerIsNotTheLinkedApp() {
        val real = AutofillOrigin("com.bank.app", null, trustedBrowser = false, signers = listOf("AA:01"))
        val copy = real.copy(signers = listOf("BB:02"))
        val linked = AutofillTrust.withLinkedApp(bank, real)
        assertEquals(AppLink.SAME, AutofillTrust.appLink(linked, real))
        assertEquals(AppLink.OTHER_SIGNER, AutofillTrust.appLink(linked, copy))
        assertFalse(AutofillTrust.matches(linked, copy))
        assertNull(AutofillTrust.existing(listOf(linked), copy, "ana"))
        assertEquals(AppLink.NONE, AutofillTrust.appLink(linked, copy.copy(packageName = "com.bank")))
        // A renewed certificate comes with the ones before it; an unreadable one is no proof of a copy.
        assertTrue(AutofillTrust.matches(linked, real.copy(signers = listOf("CC:03", "AA:01"))))
        assertTrue(AutofillTrust.matches(linked, real.copy(signers = emptyList())))
        // Once the user fills it there anyway, both are remembered.
        val both = AutofillTrust.withLinkedApp(linked, copy)
        assertTrue(AutofillTrust.matches(both, real) && AutofillTrust.matches(both, copy))
        assertEquals(listOf("com.bank.app"), AutofillTrust.linkedApps(both))
    }

    @Test
    fun aLinkFromAnOlderVersionLearnsTheSignerAtTheNextFill() {
        val old = bank.copy(extras = mapOf(AutofillTrust.APPS_KEY to listOf("com.bank.app")))
        val real = AutofillOrigin("com.bank.app", null, trustedBrowser = false, signers = listOf("AA:01"))
        assertTrue(AutofillTrust.matches(old, real))
        val learned = AutofillTrust.withLinkedApp(old, real)
        assertEquals(AppLink.OTHER_SIGNER, AutofillTrust.appLink(learned, real.copy(signers = listOf("BB:02"))))
        // 1.39.0 looks for the package name in this list.
        assertEquals(listOf("com.bank.app", "com.bank.app@AA:01"), learned.extras[AutofillTrust.APPS_KEY])
    }

    @Test
    fun linkedAppsSurviveTheVault() {
        val origin = AutofillOrigin("com.bank.app", null, false, listOf("AA:01"))
        val linked = AutofillTrust.withLinkedApp(bank, origin)
        val (blob, _) = Vault.create("correct horse battery", "alpha bravo charlie delta echo foxtrot golf hotel", listOf(linked))
        val reopened = Vault.open("correct horse battery", blob).items.single()
        assertEquals(listOf("com.bank.app"), AutofillTrust.linkedApps(reopened))
        assertTrue(AutofillTrust.matches(reopened, origin))
        assertFalse(AutofillTrust.matches(reopened, origin.copy(signers = listOf("BB:02"))))
    }

    @Test
    fun savingFromABrowserStoresTheSiteAndFromAnAppLinksTheApp() {
        val browser = AutofillOrigin("com.android.chrome", "www.shop.example", trustedBrowser = true)
        val saved = AutofillTrust.addLogin(emptyList(), browser, "shop.example", " ana ", "pw-1").single()
        assertEquals("https://www.shop.example", saved.url)
        assertEquals("ana", saved.username)
        assertEquals(emptyList<String>(), AutofillTrust.linkedApps(saved))

        val app = AutofillOrigin("com.shop.app", "shop.example", trustedBrowser = false)
        val fromApp = AutofillTrust.addLogin(emptyList(), app, "Shop", "ana", "pw-1").single()
        assertEquals("", fromApp.url)
        assertEquals(listOf("com.shop.app"), AutofillTrust.linkedApps(fromApp))
    }

    @Test
    fun anExistingLoginIsFoundBySiteAndUsernameAndUpdatedWithHistory() {
        val origin = AutofillOrigin("com.android.chrome", "bank.example", trustedBrowser = true)
        val items = listOf(bank, SavedPassword("Other", "x", username = "ana", url = "https://other.example"))
        assertEquals("Bank", AutofillTrust.existing(items, origin, "ANA ")?.name)
        assertNull(AutofillTrust.existing(items, origin, "bob"))
        assertNull(AutofillTrust.existing(listOf(bank.copy(archived = true)), origin, "ana"))
        val updated = AutofillTrust.updatePassword(items, "Bank", "new-secret").first { it.name == "Bank" }
        assertEquals("new-secret", updated.password)
        assertEquals("secret", updated.history.single().password)
        assertThrows<VaultException> { AutofillTrust.updatePassword(items, "Gone", "x") }
    }

    @Test
    fun newLoginsGetAFreeNameAndBadInputIsRefused() {
        val items = listOf(bank, SavedPassword("bank 2", "x"))
        assertEquals("Bank 3", AutofillTrust.freeName(items, "Bank"))
        assertEquals("Mail", AutofillTrust.freeName(items, " Mail "))
        val origin = AutofillOrigin("com.android.chrome", "bank.example", trustedBrowser = true)
        assertThrows<VaultException> { AutofillTrust.addLogin(items, origin, "Bank", "ana", "pw") }
        assertThrows<VaultException> { AutofillTrust.addLogin(items, origin, "New", "ana", "") }
        assertThrows<VaultException> { AutofillTrust.addLogin(items, origin, "", "ana", "pw") }
    }

    @Test
    fun fingerprintsAreColonSeparatedSha256() {
        assertEquals(
            "BA:78:16:BF:8F:01:CF:EA:41:41:40:DE:5D:AE:22:23:B0:03:61:A3:96:17:7A:9C:B4:10:FF:61:F2:00:15:AD",
            AutofillTrust.fingerprint("abc".toByteArray())
        )
    }
}
