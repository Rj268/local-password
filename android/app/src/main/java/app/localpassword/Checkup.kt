package app.localpassword

import java.time.LocalDate
import java.time.format.DateTimeParseException
import java.time.temporal.ChronoUnit

/**
 * Get set up and Security checkup: what the Vault screen suggests next, worked out on this device.
 *
 * Nothing here goes online. The checkup reads what the app already knows: the day the vault last
 * left this device (an export, or a sync that reached the folder), whether a sync folder is chosen,
 * and the local password-health counts. The desktop app uses the same rules (vault_checkup.py);
 * its third step is the weekly update check, which Android leaves to the app store.
 */
object Checkup {
    /** A copy older than this is flagged: a lost or broken phone would lose the changes since. */
    const val COPY_REMINDER_DAYS = 30
    const val PREF_LAST_COPY = "last_copy"
    const val PREF_SETUP_HIDDEN = "setup_hidden"

    const val STEP_RECOVERY_KEY = "recovery_key"
    const val STEP_COPY = "copy"
    const val STEP_AUTOFILL = "autofill"

    /** Days since the vault last left this device, or null when it never has. */
    fun copyAgeDays(lastCopy: String, today: LocalDate): Int? {
        if (lastCopy.isEmpty()) return null
        val day = try {
            LocalDate.parse(lastCopy)
        } catch (_: DateTimeParseException) {
            return null
        }
        return ChronoUnit.DAYS.between(day, today).toInt().coerceAtLeast(0)
    }

    /** The new last-copy value when today is not stored yet; null when nothing needs saving. */
    fun copyRecorded(lastCopy: String, today: LocalDate): String? {
        val stamp = today.toString()
        return if (lastCopy == stamp) null else stamp
    }

    fun copyNeedsAttention(days: Int?): Boolean = days == null || days > COPY_REMINDER_DAYS

    /** The three Get set up steps, in order, each with whether it is done. */
    fun setupSteps(hasRecoveryKey: Boolean, lastCopy: String, syncOn: Boolean, autofillOn: Boolean): List<Pair<String, Boolean>> = listOf(
        STEP_RECOVERY_KEY to hasRecoveryKey,
        STEP_COPY to (syncOn || lastCopy.isNotEmpty()),
        STEP_AUTOFILL to autofillOn
    )
}
