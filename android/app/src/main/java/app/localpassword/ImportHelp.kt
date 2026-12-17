package app.localpassword

import androidx.annotation.StringRes
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription

internal class CsvExportSteps(val manager: String, @StringRes val name: Int, @StringRes val steps: Int)

// Each manager's CSV export uses columns Vault.parsePasswordCsv already reads; CsvExportStepsTest pins those headers.
internal val CSV_EXPORT_STEPS = listOf(
    CsvExportSteps("Chrome or Edge", R.string.csv_manager_chrome_or_edge, R.string.csv_steps_chrome_or_edge),
    CsvExportSteps("Firefox", R.string.csv_manager_firefox, R.string.csv_steps_firefox),
    CsvExportSteps("Bitwarden", R.string.csv_manager_bitwarden, R.string.csv_steps_bitwarden),
    CsvExportSteps("1Password", R.string.csv_manager_1password, R.string.csv_steps_1password),
    CsvExportSteps("LastPass", R.string.csv_manager_lastpass, R.string.csv_steps_lastpass),
    CsvExportSteps("KeePassXC", R.string.csv_manager_keepassxc, R.string.csv_steps_keepassxc)
)

@Composable
fun ImportFromAnotherApp(enabled: Boolean, onImportCsv: () -> Unit) {
    var showSteps by rememberSaveable { mutableStateOf(false) }
    val expanded = stringResource(R.string.expanded)
    val collapsed = stringResource(R.string.collapsed)
    Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
        Button(onClick = onImportCsv, enabled = enabled) { Text(stringResource(R.string.import_passwords)) }
        TextButton(
            onClick = { showSteps = !showSteps },
            modifier = Modifier.semantics { stateDescription = if (showSteps) expanded else collapsed }
        ) { Text(stringResource(R.string.how_to_export_from_another_password_manager)) }
        if (showSteps) {
            CSV_EXPORT_STEPS.forEach { step ->
                Text(stringResource(R.string.csv_manager_steps, stringResource(step.name), stringResource(step.steps)))
            }
            Text(
                stringResource(R.string.csv_export_note),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

/** For a phone with no vault: get the vault the user's other devices share through a sync folder. */
@Composable
fun JoinOtherDevices(enabled: Boolean, onJoinDevices: () -> Unit) {
    Text(stringResource(R.string.join_other_devices_hint))
    OutlinedButton(onClick = onJoinDevices, enabled = enabled) { Text(stringResource(R.string.join_my_other_devices)) }
}
