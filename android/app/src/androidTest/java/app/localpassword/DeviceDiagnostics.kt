package app.localpassword

import android.app.Instrumentation
import android.os.ParcelFileDescriptor
import android.util.Log
import androidx.test.uiautomator.UiDevice
import java.io.ByteArrayOutputStream

internal fun Instrumentation.shell(command: String): String =
    ParcelFileDescriptor.AutoCloseInputStream(uiAutomation.executeShellCommand(command))
        .bufferedReader().use { it.readText().trim() }

/**
 * Writes what was on screen, and what Android's autofill and window manager knew, to logcat
 * (tag [TAG]) when a device test fails, so the CI log shows why a wait ran out.
 */
internal object DeviceDiagnostics {
    const val TAG = "DeviceDiagnostics"

    fun dump(instrumentation: Instrumentation, failure: Throwable) {
        runCatching {
            log("Failed: $failure")
            val hierarchy = ByteArrayOutputStream()
            runCatching { UiDevice.getInstance(instrumentation).dumpWindowHierarchy(hierarchy) }
            log("Window hierarchy:\n$hierarchy")
            val windows = instrumentation.shell("dumpsys window windows").lines()
                .filter { line -> listOf("Window #", "mCurrentFocus", "mFocusedApp", "imeLayeringTarget", "isVisible").any { it in line } }
            log("Windows:\n" + windows.joinToString("\n"))
            val tasks = instrumentation.shell("dumpsys activity activities").lines()
                .filter { line -> "localpassword" in line && ("Task" in line || "ActivityRecord" in line || "Hist" in line) }
            log("Activities:\n" + tasks.joinToString("\n"))
            log("Autofill:\n" + instrumentation.shell("dumpsys autofill"))
        }
    }

    // logcat cuts long messages, so write a line at a time.
    private fun log(text: String) = text.lines().forEach { Log.i(TAG, it.ifEmpty { " " }) }
}
