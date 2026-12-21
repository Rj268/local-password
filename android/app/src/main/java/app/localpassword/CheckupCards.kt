@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package app.localpassword

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SuggestionChip
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import java.time.LocalDate

/**
 * The Checkup tab: password health, Get set up and Security checkup. Everything is worked
 * out on this device (see [Checkup]); the desktop Checkup page shows the same lines.
 */
@Composable
fun CheckupPane(model: PasswordModel, onImportCsv: () -> Unit, onJoinDevices: () -> Unit) {
    when {
        !model.hasVault() -> ScreenSurface {
            Text(stringResource(R.string.checkup_empty))
            Button(onClick = { model.section = "create" }) { Text(stringResource(R.string.create_a_password)) }
            ImportFromAnotherApp(enabled = !model.busy, onImportCsv = onImportCsv)
            JoinOtherDevices(enabled = !model.busy, onJoinDevices = onJoinDevices)
        }

        !model.unlocked -> ScreenSurface {
            Text(stringResource(R.string.checkup_locked))
            Button(
                onClick = { model.askUnlock = true },
                enabled = !model.busy,
                modifier = Modifier.fillMaxWidth()
            ) { Text(stringResource(R.string.unlock_vault)) }
        }

        else -> {
            if (model.saved.any { !it.archived }) HealthCard(model)
            SetupAndCheckupCards(model)
        }
    }
}

@Composable
private fun CardTitle(text: String) {
    Text(text, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
}

/** One line of password health; each finding opens the Vault filtered to those logins. */
@Composable
private fun HealthCard(model: PasswordModel) {
    val colors = MaterialTheme.colorScheme
    val health = model.passwordHealthSummary()
    fun review(reason: HealthReview) {
        model.closeEntry()
        model.reviewHealth(reason)
        model.section = "saved"
    }
    ScreenSurface {
        CardTitle(stringResource(R.string.password_health))
        Text(
            if (health.attentionCount == 0) {
                stringResource(R.string.health_nothing_to_review)
            } else {
                pluralStringResource(R.plurals.health_to_review, health.attentionCount, health.attentionCount)
            }
        )
        if (health.attentionCount > 0) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
                listOf(
                    Triple(HealthReview.WEAK, health.weakCount, stringResource(R.string.potentially_weak, health.weakCount)),
                    Triple(HealthReview.REUSED, health.reuseCount, stringResource(R.string.reuse_groups, health.reuseCount)),
                    Triple(HealthReview.OLDER, health.staleCount, stringResource(R.string.older_entries, health.staleCount)),
                    Triple(HealthReview.BREACHED, health.breachedCount, stringResource(R.string.breached_entries, health.breachedCount))
                ).filter { it.second > 0 }.forEach { (reason, _, label) ->
                    SuggestionChip(onClick = { review(reason) }, label = { Text(label) })
                }
            }
            Button(onClick = { review(HealthReview.ALL) }) { Text(stringResource(R.string.review_in_vault)) }
        }
        Text(
            stringResource(R.string.local_estimates_not_a_breach_check, Vault.STALE_PASSWORD_DAYS),
            style = MaterialTheme.typography.bodySmall,
            color = colors.onSurfaceVariant
        )
    }
}

/** Get set up (until every step is done or it is hidden) and Security checkup. */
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
            CardTitle(stringResource(R.string.get_set_up))
            Text(stringResource(R.string.setup_progress, done, steps.size), color = colors.onSurfaceVariant)
            steps.forEach { (key, finished) ->
                val (title, hint) = when (key) {
                    Checkup.STEP_RECOVERY_KEY -> R.string.setup_step_recovery_key to R.string.setup_step_recovery_key_hint
                    Checkup.STEP_COPY -> R.string.setup_step_copy to R.string.setup_step_copy_hint
                    else -> R.string.setup_step_autofill to R.string.setup_step_autofill_hint
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(AppSpacing.small),
                    verticalAlignment = Alignment.Top
                ) {
                    // The mark sits on the step's title line.
                    Text(
                        if (finished) "✓" else "○",
                        style = MaterialTheme.typography.bodyLarge,
                        color = if (finished) colors.primary else colors.onSurfaceVariant,
                        modifier = Modifier.clearAndSetSemantics { }
                    )
                    Column(Modifier.weight(1f)) {
                        // TalkBack hears "Done: …" or "To do: …"; sighted people see the mark.
                        val spoken = stringResource(if (finished) R.string.setup_done else R.string.setup_to_do, stringResource(title))
                        Text(
                            stringResource(title),
                            style = MaterialTheme.typography.bodyLarge,
                            modifier = Modifier.semantics { contentDescription = spoken }
                        )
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
        CardTitle(stringResource(R.string.security_checkup))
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
    }
}
