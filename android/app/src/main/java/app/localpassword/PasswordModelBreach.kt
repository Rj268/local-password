package app.localpassword

import androidx.lifecycle.viewModelScope
import java.text.NumberFormat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Breach checks: off until the person asks, and only the 5-character hash prefixes leave the phone. */
internal fun PasswordModel.digestOf(item: SavedPassword): String =
    breachDigests.getOrPut(item.password) { BreachCheck.sha1Hex(item.password) }

fun PasswordModel.breachCount(item: SavedPassword): Int =
    if (breachCounts.isEmpty() || RecoveryWords.isRecoveryWords(item)) 0 else breachCounts[digestOf(item)] ?: 0

fun PasswordModel.isBreached(item: SavedPassword): Boolean = breachCount(item) > 0

fun PasswordModel.breachWarning(item: SavedPassword): String {
    val count = breachCount(item)
    return if (count > 0) plural(R.plurals.breach_found, count, NumberFormat.getInstance().format(count)) else ""
}

fun PasswordModel.requestBreachCheck() {
    when {
        !unlocked -> error = text(R.string.unlock_the_vault_before_checking_for_breaches)
        breachCheckRunning -> status = text(R.string.a_breach_check_is_already_running)
        RecoveryWords.passwordEntries(Vault.activeSavedEntries(saved)).isEmpty() -> status = text(R.string.nothing_saved_to_check_yet)
        else -> askBreachCheck = true
    }
}

fun PasswordModel.checkBreaches(fetch: (String) -> String = BreachService::fetchRange) {
    askBreachCheck = false
    if (!unlocked || breachCheckRunning) return
    // Recovery words never leave the phone, not even as a hash prefix.
    val passwords = RecoveryWords.passwordEntries(Vault.activeSavedEntries(saved)).map { it.password }
    if (passwords.isEmpty()) return
    breachCheckRunning = true
    error = ""
    status = text(R.string.checking_for_breaches)
    viewModelScope.launch {
        val results = try {
            withContext(Dispatchers.IO) { BreachCheck.check(passwords, fetch) }
        } finally {
            breachCheckRunning = false
        }
        // Locked while the check ran: keep nothing.
        if (!unlocked) return@launch
        val problem = (results.problem as? BreachProblem)?.messageId ?: R.string.could_not_finish_the_breach_check
        if (results.counts.isEmpty()) {
            error = text(problem)
            return@launch
        }
        breachCounts = breachCounts + results.counts
        val checked = results.counts.size
        val hits = results.counts.values.count { it > 0 }
        var message = if (hits == 0) {
            plural(R.plurals.breach_none_found, checked)
        } else {
            plural(R.plurals.breach_some_found, checked, hits)
        }
        if (results.failed > 0) message += " " + plural(R.plurals.breach_not_checked, results.failed, text(problem))
        if (hits > 0) {
            needsAttentionOnly = true
            healthReview = HealthReview.BREACHED
        }
        status = message
    }
}
