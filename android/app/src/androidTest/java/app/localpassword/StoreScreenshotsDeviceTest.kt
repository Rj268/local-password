package app.localpassword

import android.app.LocaleManager
import android.os.Build
import android.os.LocaleList
import android.view.WindowManager
import androidx.lifecycle.ViewModelProvider
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import java.util.regex.Pattern
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * The Google Play screenshots, taken by .github/workflows/store-screenshots.yml on phone,
 * 7-inch and 10-inch emulators. Skipped unless that workflow asks for it with the
 * storeScreenshots instrumentation argument, so the nightly device tests do not run it.
 *
 * The app blocks screenshots with FLAG_SECURE. Only this test clears the flag, on the
 * window of the activity it started, in the isolated reviewtest install with a vault of
 * made-up logins; the app itself is unchanged.
 */
@RunWith(AndroidJUnit4::class)
class StoreScreenshotsDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val device = UiDevice.getInstance(instrumentation)
    private val secret = "Quiet-Harbor-Lantern-Orbit-73"
    private val folder = "/data/local/tmp/store-screenshots"

    private class Language(
        val tag: String,
        val folder: String,
        val logins: List<SavedPassword>,
        val opened: String,
        val firstListed: String
    )

    private val languages = listOf(
        Language(
            "en-US",
            "en-US",
            listOf(
                login("Example Bank", "alex.rivera", "https://bank.example.com", "Finance", favorite = true),
                login("Example Mail", "alex@example.com", "https://mail.example.com", "Personal", favorite = true),
                login("Home Wi-Fi", "", "", "Home"),
                login("Team Chat", "alex.rivera", "https://chat.example.com", "Work"),
                login("Cloud Storage", "alex@example.com", "https://files.example.com", "Personal"),
                login("Streaming", "alex@example.com", "https://watch.example.com", "Home")
            ),
            opened = "Example Mail",
            firstListed = "Example Bank"
        ),
        Language(
            "es-419",
            "es-419",
            listOf(
                login("Banco de ejemplo", "alex.rivera", "https://banco.example.com", "Finanzas", favorite = true),
                login("Correo de ejemplo", "alex@example.com", "https://correo.example.com", "Personal", favorite = true),
                login("Wi-Fi de casa", "", "", "Casa"),
                login("Chat del equipo", "alex.rivera", "https://chat.example.com", "Trabajo"),
                login("Almacenamiento en la nube", "alex@example.com", "https://archivos.example.com", "Personal"),
                login("Streaming", "alex@example.com", "https://ver.example.com", "Casa")
            ),
            opened = "Correo de ejemplo",
            firstListed = "Banco de ejemplo"
        )
    )

    @Before fun onlyWhenAskedInTheReviewInstall() {
        assumeTrue(
            "Run by store-screenshots.yml only",
            InstrumentationRegistry.getArguments().getString("storeScreenshots") == "true"
        )
        check(context.packageName == "app.localpassword.reviewtest") {
            "Store screenshots require the isolated reviewtest installation; never touch a real vault."
        }
        check(Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) { "Per-app languages need Android 13 or later." }
    }

    @Test fun takeTheStoreScreenshots() {
        shell("rm -rf $folder")
        shell("mkdir -p $folder")
        showCleanStatusBar()
        try {
            languages.forEach(::captureIn)
        } finally {
            setAppLanguage(null)
            shell("am broadcast -a com.android.systemui.demo -e command exit")
            VaultFileStore.file(context).delete()
        }
    }

    private fun captureIn(language: Language) {
        setAppLanguage(language.tag)
        context.getSharedPreferences("local-password", 0).edit().clear().commit()
        val (blob, opened) = Vault.create(secret, "one two three four five six seven eight", language.logins)
        opened.dek.fill(0)
        VaultFileStore.write(context, blob)

        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            lateinit var model: PasswordModel
            scenario.onActivity { activity ->
                activity.window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                model = ViewModelProvider(activity)[PasswordModel::class.java]
            }
            settle()

            // 1. The generator, with a fresh password showing.
            onMain {
                model.section = "create"
                model.generate()
            }
            waitFor("password generated") { onMain { model.current.isNotEmpty() && !model.generating } }
            capture(language, "1")

            // 2. The locked vault.
            onMain { model.section = "saved" }
            capture(language, "2")

            // 3. Unlocked: the Checkup tab with password health and setup steps.
            onMain { model.unlock(secret, thenSave = false) }
            waitFor("vault unlocked") { onMain { model.unlocked && !model.busy } }
            onMain { model.section = "checkup" }
            capture(language, "3")

            // 4. The list of logins.
            onMain { model.section = "saved" }
            bringNearTop(language.firstListed)
            capture(language, "4")

            // 5. One login opened.
            onMain { model.openEntry(language.opened) }
            capture(language, "5")

            // 6. Settings.
            onMain {
                model.closeEntry()
                model.section = "settings"
            }
            capture(language, "6")

            // The list and one login again in dark mode, in English only. They are for checking
            // the dark theme, so they stay out of the store folders.
            if (language.tag == "en-US") {
                onMain {
                    model.chooseAppearance("dark")
                    model.section = "saved"
                }
                captureTo("$folder/dark", "vault")
                onMain { model.openEntry(language.opened) }
                captureTo("$folder/dark", "login")
                onMain { model.closeEntry() }
            }

            onMain { model.lockVault() }
        }
        VaultFileStore.file(context).delete()
    }

    private fun login(name: String, username: String, url: String, category: String, favorite: Boolean = false) = SavedPassword(
        name = name,
        password = Generator.password(20, CharacterOptions().pool()),
        username = username,
        url = url,
        category = category,
        favorite = favorite,
        created = "2026-11-20",
        modified = "2026-12-01"
    )

    private fun setAppLanguage(tag: String?) {
        val locales = if (tag == null) LocaleList.getEmptyLocaleList() else LocaleList.forLanguageTags(tag)
        onMain { context.getSystemService(LocaleManager::class.java).applicationLocales = locales }
        settle()
    }

    /** Scrolls until [name] sits near the top of the screen, so the list of logins fills it. */
    private fun bringNearTop(name: String) {
        val width = device.displayWidth
        val height = device.displayHeight
        val goal = (height * 0.2).toInt()
        repeat(12) {
            val target = device.findObject(By.text(name))
            if (target != null) {
                val top = target.visibleBounds.top
                if (top - goal > height / 20) device.swipe(width / 2, top, width / 2, goal, 80)
                settle()
                return
            }
            device.swipe(width / 2, (height * 0.7).toInt(), width / 2, (height * 0.35).toInt(), 80)
            settle()
        }
        error("$name never appeared in the list")
    }

    /**
     * Puts the status bar in demo mode: 9:30, a full battery and full, working Wi-Fi. The
     * emulator's own Wi-Fi has no internet, which Android marks with "!", and with no network
     * at all a tablet shows a satellite icon instead. System UI can miss the first commands
     * while it is still starting, so they are sent again until the status bar shows the demo
     * clock and neither of those icons.
     */
    private fun showCleanStatusBar() {
        shell("settings put global sysui_demo_allowed 1")
        val demo = "am broadcast -a com.android.systemui.demo -e command"
        val demoClock = By.pkg("com.android.systemui").text(Pattern.compile("9:30.*"))
        val offlineIcon = By.pkg("com.android.systemui").desc(Pattern.compile("(?is).*(satellite|no internet).*"))
        repeat(10) {
            shell("$demo enter")
            shell("$demo clock -e hhmm 0930")
            shell("$demo battery -e level 100 -e plugged false")
            shell("$demo network -e wifi show -e level 4 -e fully true")
            shell("$demo network -e mobile hide")
            shell("$demo notifications -e visible false")
            if (device.wait(Until.hasObject(demoClock), 3_000) && !device.hasObject(offlineIcon)) return
        }
        check(device.hasObject(demoClock)) { "The status bar never showed the demo clock" }
        error("The status bar still shows a satellite or no-internet icon")
    }

    private fun capture(language: Language, name: String) = captureTo("$folder/${language.folder}", name)

    private fun captureTo(place: String, name: String) {
        settle()
        shell("mkdir -p $place")
        shell("screencap -p $place/$name.png")
    }

    private fun settle() {
        instrumentation.waitForIdleSync()
        device.waitForIdle()
        Thread.sleep(1_500)
    }

    private fun shell(command: String) {
        instrumentation.uiAutomation.executeShellCommand(command).use { output ->
            android.os.ParcelFileDescriptor.AutoCloseInputStream(output).readBytes()
        }
    }

    private fun <T> onMain(block: () -> T): T {
        var result: Result<T>? = null
        instrumentation.runOnMainSync { result = runCatching(block) }
        return result!!.getOrThrow()
    }

    private fun waitFor(what: String, condition: () -> Boolean) {
        val deadline = System.currentTimeMillis() + 30_000
        while (System.currentTimeMillis() < deadline) {
            if (condition()) return
            Thread.sleep(100)
        }
        error("Timed out waiting for $what")
    }
}
