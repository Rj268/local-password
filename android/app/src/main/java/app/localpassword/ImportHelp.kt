package app.localpassword

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription

// Each manager's CSV export uses columns Vault.parsePasswordCsv already reads; CsvExportStepsTest pins those headers.
internal val CSV_EXPORT_STEPS = listOf(
    "Chrome or Edge" to "Open password settings, then choose Export passwords.",
    "Firefox" to "Open Passwords (about:logins), open its menu, then choose Export passwords.",
    "Bitwarden" to "Choose Tools, then Export vault, with the .csv file format.",
    "1Password" to "Choose File, then Export, with the CSV format.",
    "LastPass" to "Open Advanced options, then choose Export.",
    "KeePassXC" to "Choose Database, then Export, then CSV file.",
)

internal const val CSV_EXPORT_NOTE =
    "If a menu has moved, look for Export in that app's settings. " +
        "The export file is not encrypted, so delete it after importing."

@Composable
fun ImportFromAnotherApp(enabled: Boolean, onImportCsv: () -> Unit) {
    var showSteps by rememberSaveable { mutableStateOf(false) }
    Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
        Button(onClick = onImportCsv, enabled = enabled) { Text("Import passwords") }
        TextButton(
            onClick = { showSteps = !showSteps },
            modifier = Modifier.semantics { stateDescription = if (showSteps) "Expanded" else "Collapsed" },
        ) { Text("How to export from another password manager") }
        if (showSteps) {
            CSV_EXPORT_STEPS.forEach { (manager, steps) -> Text("$manager: $steps") }
            Text(CSV_EXPORT_NOTE, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
