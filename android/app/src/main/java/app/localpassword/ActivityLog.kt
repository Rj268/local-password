package app.localpassword

import android.content.Context
import java.io.File
import java.time.Instant
import java.time.temporal.ChronoUnit

/**
 * Opt-in local activity log: what sync, imports and transfers did, as counts and times only.
 *
 * Support questions such as why a deleted login came back otherwise leave nothing to look at.
 * When turned on, each sync, import and vault transfer adds one line: when it happened, what
 * kind of event it was, and how many logins it added, changed, removed, renamed or skipped.
 * Never a name, username, address, password or file path. Lines stay in one app-private file
 * until exported with the diagnostics or turned off. The desktop app keeps the same events
 * and counts (activity_log.py).
 */
object ActivityLog {
    const val MAX_RECORDS = 200
    const val FILE_NAME = "activity.jsonl"
    const val PREF_ENABLED = "activity_log"

    /** What can happen, and the counts each event may carry. Nothing else is written. */
    val EVENTS = setOf("sync", "import_vault", "import_csv", "receive_vault", "send_vault", "import_app", "export_app")
    val COUNTS = setOf(
        "added", "updated", "removed", "matched", "renamed", "skipped", "conflicts", "kept",
        "devices", "other_passphrase", "unreadable", "entries"
    )

    fun file(context: Context): File = File(context.filesDir, FILE_NAME)

    /** One JSON line. Refuses events and counts it does not know, so nothing else can slip in. */
    fun entry(event: String, counts: Map<String, Int>, nowMillis: Long): String {
        require(event in EVENTS)
        require(COUNTS.containsAll(counts.keys))
        require(counts.values.all { it >= 0 })
        val time = Instant.ofEpochMilli(nowMillis).truncatedTo(ChronoUnit.SECONDS).toString()
        val fields = counts.filterValues { it > 0 }.toSortedMap().entries.joinToString("") { (key, value) -> ",\"$key\":$value" }
        return "{\"time\":\"$time\",\"event\":\"$event\"$fields}"
    }

    /** Adds one line. A logging failure never interrupts what was being logged. */
    fun note(file: File, event: String, counts: Map<String, Int> = emptyMap(), nowMillis: Long = System.currentTimeMillis()) {
        try {
            append(file, entry(event, counts, nowMillis))
        } catch (_: java.io.IOException) {
        }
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
}
