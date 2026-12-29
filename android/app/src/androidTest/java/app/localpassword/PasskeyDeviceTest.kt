package app.localpassword

import android.app.Activity
import android.app.PendingIntent
import android.app.slice.SliceItem
import android.content.Intent
import android.content.pm.PackageManager
import android.credentials.CreateCredentialResponse
import android.credentials.CredentialOption
import android.credentials.GetCredentialResponse
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.Messenger
import android.os.Parcelable
import android.service.credentials.BeginGetCredentialOption
import android.service.credentials.BeginGetCredentialRequest
import android.service.credentials.BeginGetCredentialResponse
import android.service.credentials.CallingAppInfo
import android.service.credentials.CreateCredentialRequest
import android.service.credentials.CredentialProviderService
import android.service.credentials.GetCredentialRequest
import androidx.annotation.RequiresApi
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.SdkSuppress
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.spec.X509EncodedKeySpec
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * A browser makes a passkey in Local Password and signs in with it. The requests are the ones Android 14 and later send
 * in the name of the installed Chrome, and [PasskeySheetFixtureActivity] opens the screens as Android's sheet does. Only
 * that sheet and the browser itself are left out.
 */
@RunWith(AndroidJUnit4::class)
@SdkSuppress(minSdkVersion = 34)
class PasskeyDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val device = UiDevice.getInstance(instrumentation)
    private val secret = "review-test-passphrase"

    @Before fun startWithOneLogin() {
        check(context.packageName == "app.localpassword.reviewtest") {
            "Device tests require the isolated reviewtest installation; never seed a real vault."
        }
        val login = SavedPassword("Shop", "Synthetic-Shop-Password-42!")
        val (blob, opened) = Vault.create(secret, "one two three four five six seven eight", listOf(login))
        opened.dek.fill(0)
        VaultFileStore.write(context, blob)
    }

    @Test fun aBrowserMakesAPasskeyAndSignsInWithIt() {
        assumeTrue("Chrome is not installed on this device", installed(CHROME))

        val made = open(PasskeyActivity.MODE_CREATE, AndroidRequests.create(context.packageManager, CHROME, CREATE), unlock = true)
        val registration = AndroidRequests.registration(made)
        val id = registration.getString("id")
        val attested = registration.getJSONObject("response")
        val key = X509EncodedKeySpec(PasskeySigning.fromB64url(attested.getString("publicKey")))
        val publicKey = KeyFactory.getInstance("EC").generatePublic(key)
        val told = JSONObject(String(PasskeySigning.fromB64url(attested.getString("clientDataJSON"))))
        assertEquals("https://forum.example", told.getString("origin"))
        assertEquals("webauthn.create", told.getString("type"))
        val saved = items().flatMap { Passkeys.passkeysOf(it.extras) }.single()
        assertEquals(id, saved.getString("credential_id"))
        assertEquals("forum.example", saved.getString("rp_id"))
        assertTrue("The other login is kept", items().any { it.name == "Shop" && it.password == "Synthetic-Shop-Password-42!" })

        val offered = open(PasskeyActivity.MODE_UNLOCK, AndroidRequests.beginGet(context.packageManager, CHROME, GET), unlock = true)
        val pick = AndroidRequests.onlyEntry(offered)

        // Chrome sends the hash of what it wants signed. The vault is still unlocked for this one sign-in.
        val hash = MessageDigest.getInstance("SHA-256").digest("what the browser wants signed".toByteArray())
        val signed = open(pick, AndroidRequests.get(context.packageManager, CHROME, GET, hash), unlock = false)
        val assertion = AndroidRequests.assertion(signed)
        assertEquals(id, assertion.getString("id"))
        val response = assertion.getJSONObject("response")
        val authData = PasskeySigning.fromB64url(response.getString("authenticatorData"))
        assertTrue(
            "The website can check the signature",
            PasskeySigning.verify(publicKey, authData, hash, PasskeySigning.fromB64url(response.getString("signature")))
        )
    }

    @Test fun anAppThatIsNotABrowserGetsNoPasskey() {
        val asked = AndroidRequests.create(context.packageManager, instrumentation.context.packageName, CREATE)
        val answer = open(PasskeyActivity.MODE_CREATE, asked, unlock = false)
        assertFalse(answer.hasExtra(CredentialProviderService.EXTRA_CREATE_CREDENTIAL_RESPONSE))
        assertTrue(answer.hasExtra(CredentialProviderService.EXTRA_CREATE_CREDENTIAL_EXCEPTION))
        assertFalse("Nothing is saved", items().any { Passkeys.passkeysOf(it.extras).isNotEmpty() })
    }

    private fun installed(app: String) = runCatching { context.packageManager.getPackageInfo(app, 0) }.isSuccess

    private fun items(): List<SavedPassword> {
        val opened = Vault.open(secret, VaultFileStore.read(context))
        opened.dek.fill(0)
        return opened.items
    }

    private fun open(mode: String, request: Intent, unlock: Boolean): Intent =
        open(PasskeyProvider.pendingIntent(context, PasskeyActivity.intent(context, mode)), request, unlock)

    /** Opens one of the app's passkey screens as Android does, unlocks the vault there if it asks, and returns the answer. */
    private fun open(screen: PendingIntent, request: Intent, unlock: Boolean): Intent {
        val answers = ArrayBlockingQueue<Pair<Int, Intent?>>(1)
        val test = Messenger(
            Handler(Looper.getMainLooper()) { message ->
                answers.offer(message.what to message.data.getParcelable(SHEET_ANSWER, Intent::class.java))
            }
        )
        context.startActivity(
            Intent()
                .setClassName(instrumentation.context.packageName, PasskeySheetFixtureActivity::class.java.name)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
                .putExtra(SHEET_SCREEN, screen)
                .putExtra(SHEET_REQUEST, request)
                .putExtra(SHEET_TEST, test)
        )
        if (unlock) {
            device.find(By.clazz("android.widget.EditText")).text = secret
            device.tapButton("Unlock")
        }
        val (code, answer) = checkNotNull(answers.poll(60, TimeUnit.SECONDS)) { "The passkey screen gave no answer" }
        assertEquals(Activity.RESULT_OK, code)
        return checkNotNull(answer)
    }

    private companion object {
        const val CHROME = "com.android.chrome"
        const val CREATE = """{"rp":{"id":"forum.example","name":"Forum"},"challenge":"Zmlyc3QtY2hhbGxlbmdl",
            "user":{"id":"dXNlci0x","name":"sam","displayName":"Sam"},"pubKeyCredParams":[{"type":"public-key","alg":-7}]}"""
        const val GET = """{"rpId":"forum.example","challenge":"c2Vjb25kLWNoYWxsZW5nZQ","userVerification":"required"}"""
    }
}

/**
 * Android's side of the exchange. It stands apart from the test class because Android 13 and earlier do not have these
 * classes, and JUnit looks at every function of a test class before it knows that the class is left out there.
 */
@RequiresApi(34)
private object AndroidRequests {
    private const val PASSKEY = "androidx.credentials.TYPE_PUBLIC_KEY_CREDENTIAL"
    private const val JSON = "androidx.credentials.BUNDLE_KEY_REQUEST_JSON"
    private const val HASH = "androidx.credentials.BUNDLE_KEY_CLIENT_DATA_HASH"
    private const val SUBTYPE = "androidx.credentials.BUNDLE_KEY_SUBTYPE"
    private const val CREATE = "androidx.credentials.BUNDLE_VALUE_SUBTYPE_CREATE_PUBLIC_KEY_CREDENTIAL_REQUEST"
    private const val GET = "androidx.credentials.BUNDLE_VALUE_SUBTYPE_GET_PUBLIC_KEY_CREDENTIAL_OPTION"

    private fun caller(packages: PackageManager, app: String): CallingAppInfo {
        val signing = PackageManager.PackageInfoFlags.of(PackageManager.GET_SIGNING_CERTIFICATES.toLong())
        return CallingAppInfo(app, checkNotNull(packages.getPackageInfo(app, signing).signingInfo), "https://forum.example")
    }

    private fun data(subtype: String, json: String) = Bundle().apply {
        putString(SUBTYPE, subtype)
        putString(JSON, json)
    }

    private fun with(name: String, request: Parcelable) = Intent().putExtra(name, request)

    fun create(packages: PackageManager, app: String, json: String): Intent = with(
        CredentialProviderService.EXTRA_CREATE_CREDENTIAL_REQUEST,
        CreateCredentialRequest(caller(packages, app), PASSKEY, data(CREATE, json))
    )

    fun beginGet(packages: PackageManager, app: String, json: String): Intent = with(
        CredentialProviderService.EXTRA_BEGIN_GET_CREDENTIAL_REQUEST,
        BeginGetCredentialRequest.Builder()
            .setCallingAppInfo(caller(packages, app))
            .addBeginGetCredentialOption(BeginGetCredentialOption("1", PASSKEY, data(GET, json)))
            .build()
    )

    fun get(packages: PackageManager, app: String, json: String, hash: ByteArray): Intent {
        val wanted = data(GET, json).apply { putByteArray(HASH, hash) }
        val option = CredentialOption.Builder(PASSKEY, wanted, data(GET, json)).build()
        return with(
            CredentialProviderService.EXTRA_GET_CREDENTIAL_REQUEST,
            GetCredentialRequest(caller(packages, app), listOf(option))
        )
    }

    fun registration(answer: Intent): JSONObject {
        val name = CredentialProviderService.EXTRA_CREATE_CREDENTIAL_RESPONSE
        val made = checkNotNull(answer.getParcelableExtra(name, CreateCredentialResponse::class.java)) { "No passkey: ${answer.extras}" }
        return JSONObject(checkNotNull(made.data.getString("androidx.credentials.BUNDLE_KEY_REGISTRATION_RESPONSE_JSON")))
    }

    /** What the user taps in Android's list when only one passkey fits. Android describes it as a slice, in all versions. */
    @Suppress("DEPRECATION")
    fun onlyEntry(answer: Intent): PendingIntent {
        val name = CredentialProviderService.EXTRA_BEGIN_GET_CREDENTIAL_RESPONSE
        val offered = checkNotNull(answer.getParcelableExtra(name, BeginGetCredentialResponse::class.java)) { "No list: ${answer.extras}" }
        return offered.credentialEntries.single().slice.items.first { it.format == SliceItem.FORMAT_ACTION }.action
    }

    fun assertion(answer: Intent): JSONObject {
        val name = CredentialProviderService.EXTRA_GET_CREDENTIAL_RESPONSE
        val signed = checkNotNull(answer.getParcelableExtra(name, GetCredentialResponse::class.java)) { "No sign-in: ${answer.extras}" }
        return JSONObject(checkNotNull(signed.credential.data.getString("androidx.credentials.BUNDLE_KEY_AUTHENTICATION_RESPONSE_JSON")))
    }
}
