@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package app.localpassword

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import kotlin.math.roundToInt
import kotlinx.coroutines.delay

@Composable
fun CreatePane(model: PasswordModel, onJoinDevices: () -> Unit = {}) {
    val resources = LocalResources.current
    val options = CharacterOptions(
        model.uppercase,
        model.lowercase,
        model.digits,
        model.symbols,
        model.excludeAmbiguous,
        model.excludedCharacters
    )
    LaunchedEffect(options, model.length, model.wordCount, model.wordsMode, model.autoGenerate) {
        delay(350)
        model.regenerateIfOptionsChanged()
    }
    val colors = MaterialTheme.colorScheme
    ScreenSurface {
        Text(stringResource(R.string.generated_password), style = MaterialTheme.typography.titleLarge)
        Text(
            when {
                model.current.isEmpty() -> stringResource(R.string.your_next_password_starts_here)
                model.showGenerated -> model.current
                else -> "••••••••••••••••"
            },
            style = MaterialTheme.typography.titleLarge.copy(fontFamily = FontFamily.Monospace),
            color = colors.onPrimaryContainer,
            modifier = Modifier.fillMaxWidth().background(colors.primaryContainer, MaterialTheme.shapes.medium)
                .padding(AppSpacing.large)
                .semantics {
                    if (model.current.isNotEmpty() &&
                        !model.showGenerated
                    ) {
                        contentDescription = resources.getString(R.string.generated_password_hidden)
                    }
                }
        )
        if (model.current.isNotEmpty()) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
                Text(
                    if (model.strength ==
                        "Weak"
                    ) {
                        stringResource(R.string.weak)
                    } else {
                        stringResource(R.string.strong)
                    },
                    style = MaterialTheme.typography.labelLarge,
                    color = if (model.strength == "Weak") colors.error else colors.primary
                )
                Text(model.bitsLabel, style = MaterialTheme.typography.bodyMedium)
            }
            LinearProgressIndicator(
                progress = { model.fraction },
                modifier = Modifier.fillMaxWidth(),
                color = if (model.strength == "Weak") colors.error else colors.primary
            )
            Text(
                stringResource(R.string.estimate_for_the_displayed_password, model.note),
                style = MaterialTheme.typography.bodySmall,
                color = colors.onSurfaceVariant
            )
            FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
                TextButton(onClick = { model.showGenerated = !model.showGenerated }) {
                    Text(if (model.showGenerated) stringResource(R.string.hide_password) else stringResource(R.string.show_password))
                }
                TextButton(onClick = { model.copy(model.current) }, enabled = !model.generating) { Text(stringResource(R.string.copy)) }
            }
        }
        if (model.error.isNotEmpty()) {
            Text(model.error, color = colors.error, style = MaterialTheme.typography.bodyMedium)
        }
        Button(
            onClick = model::generate,
            enabled = !model.busy && !model.generating,
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
        ) {
            Text(
                if (model.generating) {
                    stringResource(R.string.generating)
                } else if (model.current.isEmpty()) {
                    stringResource(R.string.generate_password)
                } else {
                    stringResource(R.string.generate_another)
                }
            )
        }
        OutlinedButton(
            onClick = {
                model.error = ""
                model.askSaveName = true
            },
            enabled = model.current.isNotEmpty() && !model.busy && !model.generating,
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
        ) { Text(stringResource(R.string.save_to_vault)) }
    }
    ScreenSurface {
        Text(stringResource(R.string.generator_options), style = MaterialTheme.typography.titleLarge)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
            FilterChip(selected = !model.wordsMode, onClick = {
                model.wordsMode = false
            }, label = { Text(stringResource(R.string.characters)) })
            FilterChip(selected = model.wordsMode, onClick = { model.wordsMode = true }, label = { Text(stringResource(R.string.words)) })
        }
        val value = if (model.wordsMode) model.wordCount else model.length
        val maximum = if (model.wordsMode) 20 else 128
        val label = if (model.wordsMode) stringResource(R.string.word_count) else stringResource(R.string.password_length)
        fun change(value: Int) {
            if (model.wordsMode) model.wordCount = value else model.length = value
        }
        FlowRow(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(
                stringResource(R.string.setting_value, label, value),
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.align(Alignment.CenterVertically)
            )
            Row {
                TextButton(
                    onClick = { change(value - 1) },
                    enabled = value > 1,
                    modifier = Modifier.semantics { contentDescription = resources.getString(R.string.decrease, label) }
                ) { Text("−") }
                TextButton(
                    onClick = { change(value + 1) },
                    enabled = value < maximum,
                    modifier = Modifier.semantics { contentDescription = resources.getString(R.string.increase, label) }
                ) { Text("+") }
            }
        }
        Slider(
            value = value.toFloat(),
            onValueChange = { change(it.roundToInt()) },
            valueRange = 1f..maximum.toFloat(),
            steps = maximum - 2,
            modifier = Modifier.semantics { contentDescription = label }
        )
        if (!model.wordsMode) {
            GeneratorToggle(stringResource(R.string.uppercase_a_z), model.uppercase) { model.uppercase = it }
            GeneratorToggle(stringResource(R.string.lowercase_a_z), model.lowercase) { model.lowercase = it }
            GeneratorToggle(stringResource(R.string.numbers_0_9), model.digits) { model.digits = it }
            GeneratorToggle(stringResource(R.string.symbols), model.symbols) { model.symbols = it }
            Text(stringResource(R.string.symbols_include_quotes_backticks_and_backslashes), style = MaterialTheme.typography.bodySmall)
            GeneratorToggle(stringResource(R.string.exclude_ambiguous_characters), model.excludeAmbiguous) { model.excludeAmbiguous = it }
            Text(stringResource(R.string.omits_0_o_o_1_l), style = MaterialTheme.typography.bodySmall)
            OutlinedTextField(
                value = model.excludedCharacters,
                onValueChange = { model.excludedCharacters = it },
                label = {
                    Text(stringResource(R.string.also_exclude))
                },
                supportingText = { Text(stringResource(R.string.characters_a_website_does_not_accept)) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
        }
        GeneratorToggle(stringResource(R.string.regenerate_when_options_change), model.autoGenerate) { model.autoGenerate = it }
        Text(
            if (model.autoGenerate) {
                stringResource(R.string.after_the_first_result_changing_options)
            } else {
                stringResource(R.string.options_apply_when_you_next_choose)
            },
            style = MaterialTheme.typography.bodySmall,
            color = colors.onSurfaceVariant
        )
    }
    if (!model.hasVault()) {
        ScreenSurface {
            JoinOtherDevices(enabled = !model.busy, onJoinDevices = onJoinDevices)
        }
    }
    if (model.askSaveName) {
        AlertDialog(
            onDismissRequest = { model.askSaveName = false },
            title = { Text(stringResource(R.string.save_to_vault)) },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(AppSpacing.medium)) {
                    OutlinedTextField(
                        value = model.name,
                        onValueChange = { model.name = it },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        label = {
                            Text(stringResource(R.string.name))
                        },
                        placeholder = { Text(stringResource(R.string.email_bank_router)) }
                    )
                    Text(stringResource(R.string.saving_under_an_existing_name_replaces), style = MaterialTheme.typography.bodySmall)
                    Text(
                        stringResource(R.string.if_you_lose_both_the_vault),
                        style = MaterialTheme.typography.bodySmall
                    )
                    if (model.error.isNotEmpty()) Text(model.error, color = colors.error)
                }
            },
            confirmButton = {
                TextButton(
                    onClick = model::submitGeneratedName,
                    enabled = model.name.isNotBlank() && !model.busy
                ) { Text(stringResource(R.string.continue_action)) }
            },
            dismissButton = { TextButton(onClick = { model.askSaveName = false }) { Text(stringResource(R.string.cancel)) } }
        )
    }
}

@Composable
private fun GeneratorToggle(label: String, checked: Boolean, onCheckedChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 48.dp)
            .toggleable(value = checked, role = Role.Switch, onValueChange = onCheckedChange),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(AppSpacing.small)
    ) {
        Text(label, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
        Switch(checked = checked, onCheckedChange = null)
    }
}
