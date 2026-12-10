package app.localpassword

import java.time.LocalDate

/** Local review hints only; these checks estimate guessability and do not establish breach status. */
enum class HealthReview {
    ALL,
    WEAK,
    REUSED,
    OLDER,

    /** Found by a breach check the person ran this session; [matches] is told which ones. */
    BREACHED;

    fun matches(
        item: SavedPassword,
        peers: List<SavedPassword>,
        today: LocalDate? = null,
        strength: StrengthCheck = StrengthCheck.DEFAULT,
        breached: (SavedPassword) -> Boolean = { false }
    ): Boolean = !RecoveryWords.isRecoveryWords(item) &&
        when (this) {
            ALL -> Vault.entryNeedsAttention(item, peers, today, strength, breached)
            WEAK -> strength.isWeak(item)
            REUSED -> peers.count { it.password == item.password && !RecoveryWords.isRecoveryWords(it) } > 1
            OLDER -> Vault.entryIsStale(item, today = today)
            BREACHED -> breached(item)
        }
}
