package app.localpassword

/** What happens to open secrets when Local Password leaves the screen. */
object BackgroundLock {
    enum class Action { NONE, LOCK_APP, LOCK_VAULT }

    const val APP_LOCK_DEFAULT_SECONDS = 0
    const val VAULT_LOCK_DEFAULT_SECONDS = 300
    val OPTIONS = listOf(0, 60, 300, 900)

    /**
     * App lock hides the whole app. Without it, saved passwords still lock so an
     * unattended or stolen unlocked phone does not keep the vault open indefinitely.
     */
    fun action(appLockEnabled: Boolean, appLocked: Boolean, vaultUnlocked: Boolean): Action = when {
        appLockEnabled -> if (appLocked) Action.NONE else Action.LOCK_APP
        vaultUnlocked -> Action.LOCK_VAULT
        else -> Action.NONE
    }

    /**
     * A delay the user picked always wins. Otherwise app lock keeps its historical
     * immediate lock, and vault-only locking waits long enough for a quick trip to a
     * browser, file picker, or authenticator app.
     */
    fun delaySeconds(stored: Int?, appLockEnabled: Boolean): Int {
        if (stored != null && stored in OPTIONS) return stored
        return if (appLockEnabled) APP_LOCK_DEFAULT_SECONDS else VAULT_LOCK_DEFAULT_SECONDS
    }
}
