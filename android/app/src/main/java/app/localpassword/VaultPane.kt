@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package app.localpassword

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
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
                    val health = model.passwordHealthSummary()
                    Text(stringResource(R.string.password_health), style = MaterialTheme.typography.titleMedium)
                    Text(
                        if (health.attentionCount == 0) {
                            stringResource(R.string.no_findings_from_these_local_checks)
                        } else {
                            stringResource(R.string.active_entries_to_review, health.attentionCount)
                        }
                    )
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
                        listOfNotNull(
                            HealthReview.WEAK to stringResource(R.string.potentially_weak, health.weakCount),
                            HealthReview.REUSED to stringResource(R.string.reuse_groups, health.reuseCount),
                            HealthReview.OLDER to stringResource(R.string.older_entries, health.staleCount),
                            if (health.breachedCount > 0) {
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
                    OutlinedButton(
                        onClick = {
                            model.error = ""
                            model.addingWords = true
                        },
                        enabled = !model.busy
                    ) { Text(stringResource(R.string.add_recovery_words)) }
                    OutlinedButton(
                        onClick = model::requestBreachCheck,
                        enabled = !model.busy && !model.breachCheckRunning
                    ) {
                        Text(
                            stringResource(
                                if (model.breachCheckRunning) R.string.checking_for_breaches else R.string.check_breaches
                            )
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
                    OutlinedTextField(
                        value = model.savedQuery,
                        onValueChange = { model.savedQuery = it },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                        label = { Text(stringResource(R.string.search_vault)) },
                        supportingText = { Text(stringResource(R.string.name_username_website_notes_or_category)) },
                        trailingIcon = {
                            if (model.savedQuery.isNotEmpty()) {
                                TextButton(onClick = {
                                    model.savedQuery = ""
                                }) { Text(stringResource(R.string.clear)) }
                            }
                        }
                    )
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
                        FilterChip(selected = model.favoritesOnly, onClick = {
                            model.favoritesOnly = !model.favoritesOnly
                        }, label = { Text(stringResource(R.string.favorites)) })
                        FilterChip(
                            selected = model.needsAttentionOnly && model.healthReview == HealthReview.ALL,
                            onClick = {
                                if (model.needsAttentionOnly &&
                                    model.healthReview == HealthReview.ALL
                                ) {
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
                    val matches = model.filteredSaved()
                    Text(
                        pluralStringResource(R.plurals.entry_count, matches.size, matches.size),
                        style = MaterialTheme.typography.labelLarge
                    )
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
                        if (model.savedQuery.isNotBlank() || model.favoritesOnly || model.needsAttentionOnly || model.archivedOnly ||
                            model.categoryFilter != "all"
                        ) {
                            TextButton(onClick = model::resetVaultFilters) { Text(stringResource(R.string.clear_search_and_filters)) }
                        }
                    }
                    matches.forEach { item ->
                        CredentialRow(
                            item,
                            enabled = !model.busy,
                            onOpen = { model.openEntry(item.name) },
                            onFavorite = { model.toggleFavorite(item) }
                        )
                    }
                }
            }
        }
    }
    SavedPaneDialogs(model, colors.onSurfaceVariant, colors.onSurface)
}

@Composable
private fun CredentialRow(item: SavedPassword, enabled: Boolean, onOpen: () -> Unit, onFavorite: () -> Unit) {
    val resources = LocalResources.current
    Surface(
        onClick = onOpen,
        enabled = enabled,
        shape = MaterialTheme.shapes.medium,
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        modifier = Modifier.fillMaxWidth()
    ) {
        Row(Modifier.padding(AppSpacing.medium), horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(item.name, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                val subtitle = listOf(item.username.ifBlank { item.url }, item.category).filter { it.isNotBlank() }.joinToString(" · ")
                if (subtitle.isNotEmpty()) {
                    Text(
                        subtitle,
                        style = MaterialTheme.typography.bodyMedium,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Text(
                    if (item.archived) stringResource(R.string.archived_view_details) else stringResource(R.string.view_details),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.primary
                )
            }
            TextButton(
                onClick = onFavorite,
                enabled = enabled,
                modifier = Modifier.semantics {
                    contentDescription =
                        if (item.favorite) {
                            resources.getString(
                                R.string.remove_from_favorites,
                                item.name
                            )
                        } else {
                            resources.getString(R.string.add_to_favorites, item.name)
                        }
                }
            ) {
                Text(if (item.favorite) "★" else "☆", style = MaterialTheme.typography.titleLarge)
            }
        }
    }
}
