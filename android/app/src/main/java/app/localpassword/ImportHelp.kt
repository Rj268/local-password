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
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink

internal class CsvExportSteps(val manager: String, @StringRes val name: Int, @StringRes val steps: Int, val help: String)

// Each manager's CSV export uses columns Vault.parsePasswordCsv already reads; CsvExportStepsTest pins those headers.
// The steps follow each maker's own help page, which the name links to; the browser opens only on a tap.
internal val CSV_EXPORT_STEPS = listOf(
    CsvExportSteps("Chrome", R.string.csv_manager_chrome, R.string.csv_steps_chrome, "https://support.google.com/chrome/answer/13068232"),
    CsvExportSteps(
        "Microsoft Edge",
        R.string.csv_manager_edge,
        R.string.csv_steps_edge,
        "https://support.microsoft.com/en-us/edge/export-passwords-in-microsoft-edge"
    ),
    CsvExportSteps(
        "Firefox",
        R.string.csv_manager_firefox,
        R.string.csv_steps_firefox,
        "https://support.mozilla.org/kb/export-login-data-firefox"
    ),
    CsvExportSteps(
        "Bitwarden",
        R.string.csv_manager_bitwarden,
        R.string.csv_steps_bitwarden,
        "https://bitwarden.com/help/export-your-data/"
    ),
    CsvExportSteps("1Password", R.string.csv_manager_1password, R.string.csv_steps_1password, "https://support.1password.com/export/"),
    CsvExportSteps(
        "LastPass",
        R.string.csv_manager_lastpass,
        R.string.csv_steps_lastpass,
        "https://community.lastpass.com/kb/articles/40-export-vault-data-from-lastpass-as-a-generic-csv-file%EF%BB%BF"
    ),
    CsvExportSteps(
        "KeePassXC",
        R.string.csv_manager_keepassxc,
        R.string.csv_steps_keepassxc,
        "https://keepassxc.org/docs/KeePassXC_UserGuide"
    )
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
            val linkStyle = TextLinkStyles(SpanStyle(color = MaterialTheme.colorScheme.primary, textDecoration = TextDecoration.Underline))
            CSV_EXPORT_STEPS.forEach { step ->
                val name = stringResource(step.name)
                val steps = stringResource(step.steps)
                Text(
                    buildAnnotatedString {
                        withLink(LinkAnnotation.Url(step.help, linkStyle)) { append(name) }
                        append(": ")
                        append(steps)
                    }
                )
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
