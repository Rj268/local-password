package app.localpassword

import android.content.Context
import android.os.Build
import java.io.File
import java.time.Instant
import java.time.temporal.ChronoUnit

/**
 * Opt-in local crash diagnostics. Nothing here touches the network.
 *
 * When turned on, a crash records where it happened: the exception class and each frame's
 * file, line, and method. The message and values are never recorded, because they can hold
 * passwords or entry names. Records stay in one app-private file until exported or turned off.
 */
object CrashDiagnostics {
    const val MAX_RECORDS = 20
    const val MAX_FRAMES = 30
    const val FILE_NAME = "diagnostics.jsonl"
    const val PREF_ENABLED = "crash_diagnostics"
    private const val PREFS = "local-password"
    private const val QUOTE = '\u0022'
    private const val BACKSLASH = '\u005c'

    @Volatile
    private var installed = false

    fun file(context: Context): File = File(context.filesDir, FILE_NAME)

    fun enabled(context: Context): Boolean = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(PREF_ENABLED, false)

    /** One JSON line holding code locations only, innermost frame first. */
    fun describe(error: Throwable, version: String, sdk: Int, nowMillis: Long): String {
        val time = Instant.ofEpochMilli(nowMillis).truncatedTo(ChronoUnit.SECONDS).toString()
        val frames = error.stackTrace.take(MAX_FRAMES).joinToString(",") { frame ->
            "[${quote(frame.fileName ?: "")},${frame.lineNumber.coerceAtLeast(0)},${quote("${frame.className}.${frame.methodName}")}]"
        }
        return "{\"time\":${quote(time)},\"version\":${quote(version)},\"platform\":\"android\",\"sdk\":$sdk," +
            "\"error\":${quote(error.javaClass.name)},\"frames\":[$frames]}"
    }

    fun read(file: File): List<String> = if (!file.isFile) {
        emptyList()
    } else {
        file.readLines(Charsets.UTF_8).filter { it.startsWith("{") && it.endsWith("}") }.takeLast(MAX_RECORDS)
    }

    @Synchronized
    fun append(file: File, record: String) {
        val records = (read(file) + record).takeLast(MAX_RECORDS)
        val temporary = File(file.parentFile, "$FILE_NAME.tmp")
        temporary.writeText(records.joinToString("") { "$it\n" }, Charsets.UTF_8)
        if (!temporary.renameTo(file)) {
            temporary.delete()
            throw java.io.IOException(file.path)
        }
    }

    @Synchronized
    fun clear(file: File) {
        file.delete()
        File(file.parentFile, "$FILE_NAME.tmp").delete()
    }

    /** Readable copy for a bug report. It is exactly what was recorded, plus the activity log when given. */
    fun exportText(records: List<String>, activity: List<String>? = null): String {
        val diagnostics = "\"local_password_diagnostics\":[\n${records.joinToString(",\n")}\n]"
        val log = activity?.let { ",\n\"local_password_activity\":[\n${it.joinToString(",\n")}\n]" } ?: ""
        return "{$diagnostics$log}\n"
    }

    /** Chain onto the process's crash handler; record only while [enabled] is true. */
    fun install(file: File, version: String, sdk: Int, enabled: () -> Boolean) {
        synchronized(this) {
            if (installed) return
            installed = true
        }
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, error ->
            try {
                if (enabled()) append(file, describe(error, version, sdk, System.currentTimeMillis()))
            } catch (_: Throwable) {
                // A diagnostics failure must never hide the original crash.
            }
            previous?.uncaughtException(thread, error)
        }
    }

    fun install(context: Context) {
        val app = context.applicationContext
        val version = try {
            @Suppress("DEPRECATION")
            app.packageManager.getPackageInfo(app.packageName, 0).versionName ?: ""
        } catch (_: Exception) {
            ""
        }
        install(file(app), version, Build.VERSION.SDK_INT) { enabled(app) }
    }

    internal fun resetForTest() {
        installed = false
    }

    private fun quote(text: String): String {
        val out = StringBuilder(text.length + 2).append(QUOTE)
        for (ch in text) {
            when {
                ch == QUOTE || ch == BACKSLASH -> out.append(BACKSLASH).append(ch)
                ch < ' ' -> out.append("\\u%04x".format(ch.code))
                else -> out.append(ch)
            }
        }
        return out.append(QUOTE).toString()
    }
}
