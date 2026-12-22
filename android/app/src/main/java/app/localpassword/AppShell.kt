package app.localpassword

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

@Composable
fun ScreenSurface(content: @Composable ColumnScope.() -> Unit) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
    ) {
        Column(Modifier.padding(AppSpacing.large), verticalArrangement = Arrangement.spacedBy(AppSpacing.medium), content = content)
    }
}

/** Navigation state belongs to the existing ViewModel; this shell owns only scroll position. */
@Composable
fun AppShell(
    section: String,
    onSectionChange: (String) -> Unit,
    detailKey: String? = null,
    snackbarHostState: SnackbarHostState? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    Scaffold(
        modifier = Modifier.imePadding(),
        snackbarHost = { snackbarHostState?.let { SnackbarHost(it) } },
        contentWindowInsets = WindowInsets.safeDrawing,
        bottomBar = {
            NavigationBar(containerColor = MaterialTheme.colorScheme.surfaceContainer) {
                listOf(
                    "saved" to stringResource(R.string.vault),
                    "create" to stringResource(R.string.create),
                    "checkup" to stringResource(R.string.checkup),
                    "settings" to stringResource(R.string.settings)
                ).forEach { (route, label) ->
                    NavigationBarItem(
                        selected = section == route,
                        onClick = { onSectionChange(route) },
                        icon = { DestinationIcon(route) },
                        label = { Text(label) },
                        alwaysShowLabel = true
                    )
                }
            }
        }
    ) { padding ->
        val listScroll = remember(section) { ScrollState(0) }
        val detailScroll = remember(detailKey) { ScrollState(0) }
        val scroll = if (detailKey != null) detailScroll else listScroll
        Column(
            Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding)
                .verticalScroll(scroll).padding(AppSpacing.page),
            verticalArrangement = Arrangement.spacedBy(AppSpacing.medium)
        ) {
            Text(
                when (section) {
                    "create" -> stringResource(R.string.create)
                    "saved" -> stringResource(R.string.vault)
                    "checkup" -> stringResource(R.string.checkup)
                    else -> stringResource(R.string.settings)
                },
                style = MaterialTheme.typography.headlineSmall,
                modifier = Modifier.semantics { heading() }
            )
            content()
        }
    }
}

/** Decorative icons, matching the iPhone's tabs: NavigationBarItem supplies the spoken label and selected state. */
@Composable
private fun DestinationIcon(route: String) {
    val drawing = when (route) {
        "saved" -> R.drawable.ic_tab_vault
        "create" -> R.drawable.ic_tab_create
        "checkup" -> R.drawable.ic_tab_checkup
        else -> R.drawable.ic_tab_settings
    }
    Icon(painterResource(drawing), contentDescription = null)
}
