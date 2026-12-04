package app.localpassword

import java.security.MessageDigest
import java.util.concurrent.ExecutionException
import java.util.concurrent.Executors
import java.util.concurrent.Future

/** Breach counts by password SHA-1, and how many distinct passwords could not be checked. */
data class BreachResults(val counts: Map<String, Int> = emptyMap(), val failed: Int = 0, val problem: Throwable? = null)

/**
 * Have I Been Pwned range checks, the same rules as the desktop's breach_check.py. Only the first five hex
 * characters of a password's SHA-1 are ever passed to [check]'s fetch function; matching the rest happens here.
 */
object BreachCheck {
    const val RANGE_URL = "https://api.pwnedpasswords.com/range/"

    /** A padded range is about 40 KB. Anything far larger is not a range response. */
    const val MAX_RANGE_BYTES = 2 * 1024 * 1024

    /** Range requests in flight at once: quicker for a large vault, still gentle on the service. */
    const val WORKERS = 4

    fun sha1Hex(password: String): String = MessageDigest.getInstance("SHA-1")
        .digest(password.toByteArray(Charsets.UTF_8))
        .joinToString("") { "%02X".format(it) }

    fun validPrefix(prefix: String): Boolean = prefix.length == 5 && prefix.uppercase().all { it in "0123456789ABCDEF" }

    /** Breach count for a SHA-1 suffix in a range response, or 0. An unreadable count still means found. */
    fun matchRange(body: String, suffix: String): Int {
        val want = suffix.trim().uppercase()
        for (raw in body.lineSequence()) {
            val line = raw.trim()
            val colon = line.indexOf(':')
            if (colon < 0 || line.substring(0, colon).trim().uppercase() != want) continue
            return line.substring(colon + 1).trim().toIntOrNull()?.coerceAtLeast(0) ?: 1
        }
        return 0
    }

    /**
     * Checks each distinct password, [workers] range requests at a time. A range that cannot be fetched does not
     * stop the others: its passwords count as failed, the first error is kept, and the counts found are returned.
     */
    fun check(passwords: List<String>, fetch: (String) -> String, workers: Int = WORKERS): BreachResults {
        val digests = passwords.map(::sha1Hex).distinct()
        val byPrefix = digests.groupBy { it.substring(0, 5) }
        if (byPrefix.isEmpty()) return BreachResults()
        val pool = Executors.newFixedThreadPool(workers.coerceIn(1, byPrefix.size))
        try {
            val futures: Map<String, Future<String>> = byPrefix.keys.associateWith { prefix -> pool.submit<String> { fetch(prefix) } }
            val counts = mutableMapOf<String, Int>()
            var failed = 0
            var problem: Throwable? = null
            for ((prefix, future) in futures) {
                val body = try {
                    future.get()
                } catch (error: ExecutionException) {
                    failed += byPrefix.getValue(prefix).size
                    if (problem == null) problem = error.cause ?: error
                    continue
                }
                for (digest in byPrefix.getValue(prefix)) counts[digest] = matchRange(body, digest.substring(5))
            }
            return BreachResults(digests.filter { it in counts }.associateWith { counts.getValue(it) }, failed, problem)
        } finally {
            pool.shutdownNow()
        }
    }
}
