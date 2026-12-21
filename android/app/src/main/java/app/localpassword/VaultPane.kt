@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package app.localpassword

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

@Composable
fun SavedPane(model: PasswordModel, onImportCsv: () -> Unit, onJoinDevices: () -> Unit = {}) {
    val colors = MaterialTheme.colorScheme
    // Resolve by name against live ViewModel data; never retain a snapshot of a password in navigation.
    val selected = if (model.unlocked) model.saved.firstOrNull { it.name == model.selectedEntryName } else null
    LaunchedEffect(model.selectedEntryName, selected?.name, model.unlocked) {
        if (model.selectedEntryName != null && selected == null) model.closeEntry()
    }
    BackHandler(enabled = selected != null) { model.closeEntry() }
    if (selected != null) {
        TextButton(onClick = model::closeEntry) { Text(stringResource(R.string.back_to_vault)) }
        ScreenSurface {
            CredentialDetailsContent(model, selected, colors.onSurface, colors.onSurfaceVariant)
        }
    } else {
        ScreenSurface {
            Text(stringResource(R.string.saved_passwords), style = MaterialTheme.typography.titleLarge)
            when {
                !model.hasVault() -> {
                    Text(stringResource(R.string.save_your_first_password_to_set))
                    Button(onClick = { model.section = "create" }) { Text(stringResource(R.string.create_a_password)) }
                    Text(stringResource(R.string.moving_from_another_password_manager_import))
                    ImportFromAnotherApp(enabled = !model.busy, onImportCsv = onImportCsv)
                    JoinOtherDevices(enabled = !model.busy, onJoinDevices = onJoinDevices)
                }

                !model.unlocked -> {
                    Text(stringResource(R.string.unlock_with_your_passphrase_or_recovery))
                    Button(
                        onClick = { model.askUnlock = true },
                        enabled = !model.busy,
                        modifier = Modifier.fillMaxWidth()
                    ) { Text(stringResource(R.string.unlock_vault)) }
                }

                else -> {
                    if (model.lastRemoved != null) {
                        Text(stringResource(R.string.entry_removed_you_can_undo_this))
                        TextButton(onClick = model::undoRemove, enabled = !model.busy) { Text(stringResource(R.string.undo_removal)) }
                    }
                    if (model.saved.any { !it.archived }) SetupAndCheckupCards(model)
                    VaultList(model, onImportCsv)
                }
            }
        }
    }
    SavedPaneDialogs(model, colors.onSurfaceVariant, colors.onSurface)
}

/** Search, then Filters and More on one row, a one-line health summary, and the logins. */
@Composable
private fun VaultList(model: PasswordModel, onImportCsv: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    var showFilters by rememberSaveable { mutableStateOf(false) }
    var showHealth by rememberSaveable { mutableStateOf(false) }
    var showMore by remember { mutableStateOf(false) }
    OutlinedTextField(
        value = model.savedQuery,
        onValueChange = { model.savedQuery = it },
        modifier = Modifier.fillMaxWidth(),
        singleLine = true,
        label = { Text(stringResource(R.string.search_vault)) },
        placeholder = { Text(stringResource(R.string.name_username_website_notes_or_category)) },
        trailingIcon = {
            if (model.savedQuery.isNotEmpty()) {
                TextButton(onClick = { model.savedQuery = "" }) { Text(stringResource(R.string.clear)) }
            }
        }
    )
    val activeFilters = listOf(
        model.favoritesOnly,
        model.needsAttentionOnly,
        model.archivedOnly,
        model.categoryFilter != "all",
        model.savedSortMode != Vault.SAVED_SORT_NAME
    ).count { it }
    val matches = model.filteredSaved()
    FlowRow(
        horizontalArrangement = Arrangement.spacedBy(AppSpacing.small),
        itemVerticalAlignment = Alignment.CenterVertically
    ) {
        FilterChip(
            selected = showFilters || activeFilters > 0,
            onClick = { showFilters = !showFilters },
            label = {
                Text(
                    if (activeFilters == 0) stringResource(R.string.filters) else stringResource(R.string.filters_active, activeFilters)
                )
            }
        )
        Box {
            FilterChip(selected = showMore, onClick = { showMore = true }, label = { Text(stringResource(R.string.more)) })
            DropdownMenu(expanded = showMore, onDismissRequest = { showMore = false }) {
                DropdownMenuItem(
                    text = { Text(stringResource(R.string.add_recovery_words)) },
                    enabled = !model.busy,
                    onClick = {
                        showMore = false
                        model.error = ""
                        model.addingWords = true
                    }
                )
                DropdownMenuItem(
                    text = {
                        Text(stringResource(if (model.breachCheckRunning) R.string.checking_for_breaches else R.string.check_breaches))
                    },
                    enabled = !model.busy && !model.breachCheckRunning,
                    onClick = {
                        showMore = false
                        model.requestBreachCheck()
                    }
                )
            }
        }
        if (activeFilters > 0) {
            AssistChip(
                onClick = model::clearVaultFilters,
                label = { Text(stringResource(R.string.clear_filters)) },
                leadingIcon = { Text("✕") }
            )
        }
        Text(
            pluralStringResource(R.plurals.entry_count, matches.size, matches.size),
            style = MaterialTheme.typography.labelLarge,
            color = colors.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = AppSpacing.small)
        )
    }
    if (showFilters) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
            FilterChip(selected = model.favoritesOnly, onClick = {
                model.favoritesOnly = !model.favoritesOnly
            }, label = { Text(stringResource(R.string.favorites)) })
            FilterChip(
                selected = model.needsAttentionOnly && model.healthReview == HealthReview.ALL,
                onClick = {
                    if (model.needsAttentionOnly && model.healthReview == HealthReview.ALL) {
                        model.needsAttentionOnly = false
                    } else {
                        model.reviewHealth(HealthReview.ALL)
                    }
                },
                label = { Text(stringResource(R.string.needs_attention)) }
            )
            FilterChip(selected = model.archivedOnly, onClick = {
                model.archivedOnly = !model.archivedOnly
            }, label = { Text(stringResource(R.string.archived_2)) })
        }
        Text(stringResource(R.string.sort_by), style = MaterialTheme.typography.labelLarge)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
            listOf(
                Vault.SAVED_SORT_NAME to stringResource(R.string.name),
                Vault.SAVED_SORT_RECENT to stringResource(R.string.recent),
                Vault.SAVED_SORT_CHANGED to stringResource(R.string.changed)
            ).forEach { (mode, label) ->
                FilterChip(selected = model.savedSortMode == mode, onClick = {
                    model.savedSortMode = mode
                }, label = { Text(label) })
            }
        }
        if (model.categories().isNotEmpty()) {
            Text(stringResource(R.string.category), style = MaterialTheme.typography.labelLarge)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
                FilterChip(selected = model.categoryFilter == "all", onClick = {
                    model.categoryFilter = "all"
                }, label = { Text(stringResource(R.string.all_categories)) })
                model.categories().forEach { category ->
                    FilterChip(selected = model.categoryFilter == category, onClick = {
                        model.categoryFilter = category
                    }, label = { Text(category) })
                }
            }
        }
    }
    val health = model.passwordHealthSummary()
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 40.dp)
            .clickable(onClickLabel = stringResource(if (showHealth) R.string.show_less else R.string.learn_more)) {
                showHealth = !showHealth
            },
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            stringResource(R.string.password_health) + ": " +
                if (health.attentionCount == 0) {
                    stringResource(R.string.no_findings_from_these_local_checks)
                } else {
                    stringResource(R.string.active_entries_to_review, health.attentionCount)
                },
            style = MaterialTheme.typography.bodyMedium,
            color = colors.onSurfaceVariant,
            modifier = Modifier.weight(1f)
        )
        Text(if (showHealth) "▴" else "▾", color = colors.primary)
    }
    if (showHealth) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
            listOfNotNull(
                HealthReview.WEAK to stringResource(R.string.potentially_weak, health.weakCount),
                HealthReview.REUSED to stringResource(R.string.reuse_groups, health.reuseCount),
                HealthReview.OLDER to stringResource(R.string.older_entries, health.staleCount),
                if (health.breachedCount >
                    0
                ) {
                    HealthReview.BREACHED to stringResource(R.string.breached_entries, health.breachedCount)
                } else {
                    null
                }
            ).forEach { (reason, label) ->
                FilterChip(
                    selected = model.needsAttentionOnly && model.healthReview == reason,
                    onClick = { model.reviewHealth(reason) },
                    label = { Text(label) }
                )
            }
        }
        Text(
            stringResource(R.string.local_estimates_not_a_breach_check, Vault.STALE_PASSWORD_DAYS),
            style = MaterialTheme.typography.bodySmall,
            color = colors.onSurfaceVariant
        )
    }
    if (model.askBreachCheck) {
        AlertDialog(
            onDismissRequest = { model.askBreachCheck = false },
            title = { Text(stringResource(R.string.check_your_logins_for_breaches)) },
            text = { Text(stringResource(R.string.breach_check_explanation)) },
            confirmButton = { Button(onClick = { model.checkBreaches() }) { Text(stringResource(R.string.check)) } },
            dismissButton = {
                TextButton(onClick = { model.askBreachCheck = false }) { Text(stringResource(R.string.cancel)) }
            }
        )
    }
    if (matches.isEmpty()) {
        Text(
            if (model.saved.isEmpty()) {
                stringResource(
                    R.string.no_passwords_saved_yet
                )
            } else {
                stringResource(R.string.no_entries_match_these_filters)
            }
        )
        if (model.saved.isEmpty()) ImportFromAnotherApp(enabled = !model.busy, onImportCsv = onImportCsv)
        if (model.savedQuery.isNotBlank() || activeFilters > 0) {
            TextButton(onClick = model::resetVaultFilters) { Text(stringResource(R.string.clear_search_and_filters)) }
        }
    }
    Column {
        matches.forEachIndexed { index, item ->
            if (index > 0) HorizontalDivider(color = colors.outlineVariant)
            CredentialRow(
                item,
                enabled = !model.busy,
                onOpen = { model.openEntry(item.name) },
                onFavorite = { model.toggleFavorite(item) }
            )
        }
    }
}

/** The login's first letter or digit, upper-cased, for the round badge in each row. */
private fun badgeLetter(name: String): String = name.firstOrNull { it.isLetterOrDigit() }?.uppercase() ?: "•"

@Composable
private fun CredentialRow(item: SavedPassword, enabled: Boolean, onOpen: () -> Unit, onFavorite: () -> Unit) {
    val resources = LocalResources.current
    val colors = MaterialTheme.colorScheme
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 56.dp)
            .clickable(
                enabled = enabled,
                onClickLabel = stringResource(if (item.archived) R.string.archived_view_details else R.string.view_details),
                onClick = onOpen
            )
            .padding(vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(AppSpacing.medium)
    ) {
        Box(
            modifier = Modifier.size(36.dp).clip(CircleShape).background(colors.primaryContainer),
            contentAlignment = Alignment.Center
        ) {
            Text(
                badgeLetter(item.name),
                style = MaterialTheme.typography.titleSmall,
                color = colors.onPrimaryContainer,
                modifier = Modifier.clearAndSetSemantics { }
            )
        }
        Column(Modifier.weight(1f)) {
            Text(item.name, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            val subtitle = listOf(
                if (item.archived) stringResource(R.string.archived_2) else "",
                item.username.ifBlank { item.url }.ifBlank { item.category }
            ).filter { it.isNotBlank() }.joinToString(" · ")
            if (subtitle.isNotEmpty()) {
                Text(
                    subtitle,
                    style = MaterialTheme.typography.bodyMedium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    color = colors.onSurfaceVariant
                )
            }
        }
        TextButton(
            onClick = onFavorite,
            enabled = enabled,
            modifier = Modifier.semantics {
                contentDescription =
                    if (item.favorite) {
                        resources.getString(R.string.remove_from_favorites, item.name)
                    } else {
                        resources.getString(R.string.add_to_favorites, item.name)
                    }
            }
        ) {
            Text(if (item.favorite) "★" else "☆", style = MaterialTheme.typography.titleLarge)
        }
    }
}
