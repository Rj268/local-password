package app.localpassword

import java.time.LocalDate

/** Local review hints only; these checks estimate guessability and do not establish breach status. */
enum class HealthReview {
    ALL,
    WEAK,
    REUSED,
    OLDER;

    fun matches(
        item: SavedPassword,
        peers: List<SavedPassword>,
        today: LocalDate? = null,
        strength: StrengthCheck = StrengthCheck.DEFAULT
    ): Boolean = when (this) {
        ALL -> Vault.entryNeedsAttention(item, peers, today, strength)
        WEAK -> strength.isWeak(item)
        REUSED -> peers.count { it.password == item.password } > 1
        OLDER -> Vault.entryIsStale(item, today = today)
    }
}
