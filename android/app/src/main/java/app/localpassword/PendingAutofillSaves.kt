package app.localpassword

import java.util.UUID

internal data class PendingAutofillSave(
    val origin: AutofillOrigin,
    val username: String,
    val password: String,
)

/**
 * Logins Android asked to save, held in this process until the save screen is done
 * with them. Only a random token travels in the Intent, so the password never sits in a
 * PendingIntent held by the system. Unclaimed logins are dropped after [TTL_MS].
 */
internal object PendingAutofillSaves {
    const val TTL_MS = 10 * 60 * 1000L
    private const val MAX_PENDING = 5
    private val pending = LinkedHashMap<String, Pair<Long, PendingAutofillSave>>()

    @Synchronized
    fun put(save: PendingAutofillSave, now: Long = System.currentTimeMillis()): String {
        prune(now)
        while (pending.size >= MAX_PENDING) pending.remove(pending.keys.first())
        val token = UUID.randomUUID().toString()
        pending[token] = now to save
        return token
    }

    /** The login for [token]; null when it expired or was removed. */
    @Synchronized
    fun get(token: String?, now: Long = System.currentTimeMillis()): PendingAutofillSave? {
        prune(now)
        return token?.let { pending[it]?.second }
    }

    @Synchronized
    fun remove(token: String?) {
        if (token != null) pending.remove(token)
    }

    private fun prune(now: Long) {
        pending.entries.removeAll { now - it.value.first > TTL_MS }
    }
}
