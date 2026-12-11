package app.localpassword

import java.util.UUID

/**
 * Passkeys unlocked for one sign-in, held in this process between the unlock screen and
 * the moment the user picks one in Android's list. Only a random token travels in the
 * Intent, so no private key sits in a PendingIntent held by the system. A session is used
 * once and dropped after [TTL_MS]; after that the user unlocks again.
 */
internal object PasskeySessions {
    const val TTL_MS = 60 * 1000L
    private const val MAX_SESSIONS = 3
    private val sessions = LinkedHashMap<String, Pair<Long, Map<String, String>>>()

    /** Keeps [passkeys] (credential ID to passkey JSON) for one sign-in; returns its token. */
    @Synchronized
    fun put(passkeys: Map<String, String>, now: Long = System.currentTimeMillis()): String {
        prune(now)
        while (sessions.size >= MAX_SESSIONS) sessions.remove(sessions.keys.first())
        val token = UUID.randomUUID().toString()
        sessions[token] = now to passkeys
        return token
    }

    /** The passkey [credentialId] from [token]'s session, which ends here; null when it expired. */
    @Synchronized
    fun take(token: String?, credentialId: String?, now: Long = System.currentTimeMillis()): String? {
        prune(now)
        if (token == null || credentialId == null) return null
        return sessions.remove(token)?.second?.get(credentialId)
    }

    @Synchronized
    fun clear() {
        sessions.clear()
    }

    private fun prune(now: Long) {
        sessions.entries.removeAll { now - it.value.first > TTL_MS || now < it.value.first }
    }
}
