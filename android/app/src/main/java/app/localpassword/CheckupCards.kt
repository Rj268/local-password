package app.localpassword

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import java.time.LocalDate

/**
 * Get set up and Security checkup, shown above password health while the vault is open and
 * has logins. Both are worked out on this device (see [Checkup]); the desktop dashboard
 * shows the same steps and lines.
 */
@Composable
fun SetupAndCheckupCards(model: PasswordModel) {
    val context = LocalContext.current
    val colors = MaterialTheme.colorScheme
    // syncFolderName is observable state, so choosing or turning off a folder updates the cards.
    val syncOn = model.syncFolderName.isNotEmpty() || model.folderSettings.folder.isNotEmpty()
    val steps = Checkup.setupSteps(
        hasRecoveryKey = model.hasRecoveryKey(),
        lastCopy = model.lastCopy,
        syncOn = syncOn,
        autofillOn = model.autofillEnabled
    )
    val done = steps.count { it.second }
    if (done < steps.size && !model.setupHidden) {
        ScreenSurface {
            Text(stringResource(R.string.get_set_up), style = MaterialTheme.typography.titleMedium)
            Text(stringResource(R.string.setup_progress, done, steps.size))
            steps.forEach { (key, finished) ->
                val (title, hint) = when (key) {
                    Checkup.STEP_RECOVERY_KEY -> R.string.setup_step_recovery_key to R.string.setup_step_recovery_key_hint
                    Checkup.STEP_COPY -> R.string.setup_step_copy to R.string.setup_step_copy_hint
                    else -> R.string.setup_step_autofill to R.string.setup_step_autofill_hint
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(AppSpacing.small),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(Modifier.weight(1f)) {
                        // The state is part of the text so TalkBack says whether the step is done.
                        Text(stringResource(if (finished) R.string.setup_done else R.string.setup_to_do, stringResource(title)))
                        Text(stringResource(hint), style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant)
                    }
                    if (!finished && key == Checkup.STEP_COPY) {
                        OutlinedButton(onClick = { model.section = "settings" }) { Text(stringResource(R.string.open_settings)) }
                    } else if (!finished && key == Checkup.STEP_AUTOFILL) {
                        OutlinedButton(onClick = { openAutofillSettings(context, model) }) { Text(stringResource(R.string.turn_on)) }
                    }
                }
            }
            TextButton(onClick = model::hideSetup) { Text(stringResource(R.string.hide)) }
        }
    }
    val days = Checkup.copyAgeDays(model.lastCopy, LocalDate.now())
    ScreenSurface {
        Text(stringResource(R.string.security_checkup), style = MaterialTheme.typography.titleMedium)
        Text(
            when (days) {
                null -> stringResource(R.string.checkup_no_copy)
                0 -> stringResource(R.string.checkup_copy_today)
                else -> pluralStringResource(R.plurals.checkup_copy_days, days, days)
            },
            color = if (Checkup.copyNeedsAttention(days)) colors.error else colors.onSurface
        )
        Text(stringResource(if (syncOn) R.string.checkup_sync_on else R.string.checkup_sync_off))
        val withPasskeys = model.saved.filter { !it.archived }.map { Passkeys.passkeysOf(it.extras).size }.filter { it > 0 }
        val passkeys = withPasskeys.sum()
        Text(
            if (passkeys == 0) {
                stringResource(R.string.checkup_no_passkeys)
            } else {
                pluralStringResource(R.plurals.checkup_passkeys, withPasskeys.size, passkeys, withPasskeys.size)
            }
        )
        Text(
            stringResource(R.string.checkup_passwords_below),
            style = MaterialTheme.typography.bodySmall,
            color = colors.onSurfaceVariant
        )
    }
}
