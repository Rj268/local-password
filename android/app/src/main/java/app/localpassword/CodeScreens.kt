package app.localpassword

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.LocalActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import kotlinx.coroutines.delay

/** A code this close to its end is shown in the warning colour. */
private const val LAST_SECONDS = 5

/** The time in whole seconds, kept current while it is on screen. */
@Composable
internal fun rememberSeconds(): Long {
    var now by remember { mutableLongStateOf(System.currentTimeMillis() / 1000) }
    LaunchedEffect(Unit) {
        while (true) {
            now = System.currentTimeMillis() / 1000
            delay(1000 - System.currentTimeMillis() % 1000)
        }
    }
    return now
}

/** The login's first letter or digit, upper-cased, for the round badge in each row. */
internal fun badgeLetter(name: String): String = name.firstOrNull { it.isLetterOrDigit() }?.uppercase() ?: "•"

@Composable
internal fun LetterBadge(name: String) {
    val colors = MaterialTheme.colorScheme
    Box(
        modifier = Modifier.size(36.dp).clip(CircleShape).background(colors.primaryContainer),
        contentAlignment = Alignment.Center
    ) {
        Text(
            badgeLetter(name),
            style = MaterialTheme.typography.titleSmall,
            color = colors.onPrimaryContainer,
            modifier = Modifier.clearAndSetSemantics { }
        )
    }
}

/** The current code and the seconds it has left, at the right of a row. */
@Composable
internal fun CodeDigits(config: TotpConfig?, now: Long) {
    val colors = MaterialTheme.colorScheme
    if (config == null) {
        Text(stringResource(R.string.code_unreadable), color = colors.error, style = MaterialTheme.typography.bodyMedium)
        return
    }
    val (code, left) = Totp.code(config, now)
    Column(horizontalAlignment = Alignment.End) {
        Text(
            Totp.grouped(code),
            // Figures of one width, so the row does not move as the code changes.
            style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold, fontFeatureSettings = "tnum"),
            color = colors.onSurface,
            maxLines = 1
        )
        Text(
            stringResource(R.string.seconds_left, left),
            style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
            color = when {
                left > LAST_SECONDS -> colors.onSurfaceVariant
                colors.surface.luminance() > 0.5f -> CodeEndingLight
                else -> CodeEndingDark
            }
        )
    }
}

/** A login in the Codes view: tap it to copy its code. */
@Composable
internal fun CodeRow(item: SavedPassword, now: Long, enabled: Boolean, onCopy: () -> Unit, onOpen: () -> Unit) {
    val config = remember(item) { Totp.of(item) }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 64.dp)
            .clickable(
                enabled = enabled,
                onClickLabel = stringResource(if (config == null) R.string.view_details else R.string.copy_code),
                onClick = if (config == null) onOpen else onCopy
            )
            .padding(vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(AppSpacing.medium)
    ) {
        LetterBadge(item.name)
        NameAndAccount(item.name, item.username.ifBlank { item.url }, Modifier.weight(1f))
        CodeDigits(config, now)
    }
}

@Composable
private fun NameAndAccount(name: String, account: String, modifier: Modifier = Modifier) {
    Column(modifier) {
        Text(name, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
        if (account.isNotBlank()) {
            Text(
                account,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}

/** The screens for adding codes. Always on the page, so a chosen picture still arrives if the vault locked meanwhile. */
@Composable
internal fun CodeScreens(model: PasswordModel) {
    val pickPicture = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri: Uri? ->
        if (uri != null) model.readCodePicture(uri)
    }
    LaunchedEffect(model.waitingCode, model.unlocked) {
        if (model.unlocked) model.takeWaitingCode()
    }
    when (val step = model.codeStep) {
        null -> Unit

        is CodeStep.Scan -> ScanScreen(model, step.progress) {
            pickPicture.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
        }

        is CodeStep.Place -> PlaceScreen(model, step.setup)

        is CodeStep.Review -> ReviewScreen(model, step.progress)
    }
}

@Composable
private fun CodeScreen(title: String, onCancel: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    Dialog(
        onDismissRequest = onCancel,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false, dismissOnClickOutside = false)
    ) {
        Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            Column(Modifier.fillMaxSize().safeDrawingPadding()) {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = AppSpacing.small, vertical = AppSpacing.small),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    TextButton(onClick = onCancel) { Text(stringResource(R.string.cancel)) }
                    Text(
                        title,
                        style = MaterialTheme.typography.titleLarge,
                        modifier = Modifier.padding(horizontal = AppSpacing.small).semantics { heading() }
                    )
                }
                Column(
                    Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(AppSpacing.page),
                    verticalArrangement = Arrangement.spacedBy(AppSpacing.large),
                    content = content
                )
            }
        }
    }
}

@Composable
private fun Problem(text: String) {
    if (text.isNotEmpty()) {
        Text(
            text,
            color = MaterialTheme.colorScheme.error,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
        )
    }
}

@Composable
private fun Hint(text: String) {
    Text(text, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
}

@Composable
private fun ScanScreen(model: PasswordModel, progress: ExportProgress, onPicture: () -> Unit) {
    val collecting = progress.parts.isNotEmpty()
    var typed by remember { mutableStateOf("") }
    CodeScreen(stringResource(R.string.scan_a_qr_code), model::cancelAddingCode) {
        Text(
            if (collecting) {
                pluralStringResource(R.plurals.export_parts_read, progress.parts.size, progress.size, progress.parts.size) + " " +
                    stringResource(R.string.choose_next_in_google_authenticator)
            } else {
                stringResource(R.string.point_the_camera_at_the_qr_code)
            }
        )
        CameraOrPermission(model)
        Problem(model.codeProblem)
        if (collecting) {
            OutlinedButton(onClick = model::reviewCodesSoFar, modifier = Modifier.fillMaxWidth()) {
                Text(stringResource(R.string.use_the_codes_so_far))
            }
        }
        OutlinedButton(onClick = onPicture, modifier = Modifier.fillMaxWidth()) { Text(stringResource(R.string.open_a_picture)) }
        if (!collecting) {
            OutlinedTextField(
                value = typed,
                onValueChange = { typed = it.takeCharacters(Totp.MAX_LENGTH) },
                label = { Text(stringResource(R.string.or_type_the_setup_key)) },
                singleLine = true,
                keyboardOptions = KeyboardOptions(
                    capitalization = KeyboardCapitalization.None,
                    autoCorrectEnabled = false,
                    keyboardType = KeyboardType.Ascii
                ),
                modifier = Modifier.fillMaxWidth()
            )
            if (typed.isNotBlank()) {
                Button(onClick = { model.codeTyped(typed) }, modifier = Modifier.fillMaxWidth()) {
                    Text(stringResource(R.string.next))
                }
            }
            Hint(stringResource(R.string.moving_from_google_authenticator))
        }
    }
}

/** The camera, or a button to allow it. The rest of the screen works without it. */
@Composable
private fun CameraOrPermission(model: PasswordModel) {
    val context = LocalContext.current
    val activity = LocalActivity.current
    if (!context.packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) return
    fun allowed() = ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
    var granted by remember { mutableStateOf(allowed()) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted = it }
    LaunchedEffect(Unit) { if (!granted) ask.launch(Manifest.permission.CAMERA) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { granted = allowed() }
    if (granted) {
        val label = stringResource(R.string.camera_picture)
        CodeCamera(
            Modifier.fillMaxWidth().aspectRatio(1f).clip(MaterialTheme.shapes.large).semantics { contentDescription = label },
            onText = model::codeSeen
        )
        return
    }
    Surface(color = MaterialTheme.colorScheme.surfaceContainer, shape = MaterialTheme.shapes.large, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(AppSpacing.large), verticalArrangement = Arrangement.spacedBy(AppSpacing.medium)) {
            Text(stringResource(R.string.camera_is_needed_to_scan))
            Button(onClick = {
                if (activity?.shouldShowRequestPermissionRationale(Manifest.permission.CAMERA) == true) {
                    ask.launch(Manifest.permission.CAMERA)
                } else {
                    // Android no longer shows its question after two refusals.
                    context.startActivity(
                        Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null))
                    )
                }
            }) { Text(stringResource(R.string.allow_the_camera)) }
        }
    }
}

private enum class PlaceIn { SUGGESTED, OTHER, NEW }

@Composable
private fun PlaceScreen(model: PasswordModel, setup: CodeSetup) {
    val colors = MaterialTheme.colorScheme
    val now = rememberSeconds()
    val config = remember(setup) { Totp.parse(setup.stored) }
    val match = remember(setup) { WebsiteCodes.suggested(model.saved, setup) }
    val others = remember(setup) { WebsiteCodes.loginsFor(model.saved, setup).filter { it.name != match?.name } }
    var place by remember(setup) {
        mutableStateOf(
            when {
                match != null -> PlaceIn.SUGGESTED
                setup.title.isNotEmpty() || others.isEmpty() -> PlaceIn.NEW
                else -> PlaceIn.OTHER
            }
        )
    }
    var other by remember(setup) { mutableStateOf<String?>(null) }
    var newName by remember(setup) { mutableStateOf(WebsiteCodes.newLoginName(model.saved, setup)) }
    val into = when (place) {
        PlaceIn.SUGGESTED -> match
        PlaceIn.OTHER -> others.firstOrNull { it.name == other }
        PlaceIn.NEW -> null
    }
    CodeScreen(stringResource(R.string.add_code), model::cancelAddingCode) {
        Surface(color = colors.surfaceContainer, shape = MaterialTheme.shapes.large, modifier = Modifier.fillMaxWidth()) {
            Row(
                Modifier.padding(AppSpacing.large),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(AppSpacing.medium)
            ) {
                NameAndAccount(
                    setup.title.ifEmpty { stringResource(R.string.vault_website_code) },
                    if (setup.issuer.isEmpty()) "" else setup.account,
                    Modifier.weight(1f)
                )
                CodeDigits(config, now)
            }
        }
        Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.small)) {
            Text(stringResource(R.string.add_it_to), style = MaterialTheme.typography.labelLarge, color = colors.onSurfaceVariant)
            Surface(
                color = colors.surface,
                shape = MaterialTheme.shapes.large,
                border = androidx.compose.foundation.BorderStroke(1.dp, colors.outlineVariant),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.selectableGroup()) {
                    if (match != null) {
                        PlaceOption(place == PlaceIn.SUGGESTED, { place = PlaceIn.SUGGESTED }) {
                            LetterBadge(match.name)
                            NameAndAccount(match.name, match.username)
                        }
                        HorizontalDivider(color = colors.outlineVariant)
                    }
                    if (others.isNotEmpty()) {
                        PlaceOption(place == PlaceIn.OTHER, { place = PlaceIn.OTHER }) { Text(stringResource(R.string.another_login)) }
                        if (place == PlaceIn.OTHER) LoginPicker(others, other) { other = it }
                        HorizontalDivider(color = colors.outlineVariant)
                    }
                    PlaceOption(place == PlaceIn.NEW, { place = PlaceIn.NEW }) { Text(stringResource(R.string.a_new_login)) }
                    if (place == PlaceIn.NEW) {
                        OutlinedTextField(
                            value = newName,
                            onValueChange = { newName = it },
                            label = { Text(stringResource(R.string.name)) },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                                .padding(start = AppSpacing.large, end = AppSpacing.large, bottom = AppSpacing.large)
                        )
                    }
                }
            }
        }
        if (into != null && SignIn.hasCode(into.extras)) {
            Text(
                stringResource(R.string.login_already_has_a_code, into.name),
                color = if (colors.surface.luminance() > 0.5f) CodeEndingLight else CodeEndingDark
            )
        } else if (setup.title.isNotEmpty()) {
            Hint(stringResource(R.string.site_will_ask_for_the_code_above, setup.title))
        } else {
            Hint(stringResource(R.string.the_website_will_ask_for_the_code_above))
        }
        Problem(model.codeProblem)
        Button(
            onClick = { model.saveCode(setup, into?.name, newName) },
            enabled = !model.busy && (into != null || (place == PlaceIn.NEW && newName.isNotBlank())),
            modifier = Modifier.fillMaxWidth()
        ) { Text(stringResource(R.string.save_and_copy_code)) }
    }
}

@Composable
private fun PlaceOption(selected: Boolean, onSelect: () -> Unit, content: @Composable RowScope.() -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 56.dp)
            .selectable(selected = selected, role = Role.RadioButton, onClick = onSelect)
            .padding(horizontal = AppSpacing.large, vertical = AppSpacing.small),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(AppSpacing.medium)
    ) {
        RadioButton(selected = selected, onClick = null)
        content()
    }
}

@Composable
private fun LoginPicker(logins: List<SavedPassword>, chosen: String?, onChoose: (String) -> Unit) {
    var query by remember { mutableStateOf("") }
    val needle = query.trim()
    val shown = logins.filter { it.name.contains(needle, ignoreCase = true) || it.username.contains(needle, ignoreCase = true) }
    Column(Modifier.padding(start = AppSpacing.large, end = AppSpacing.large, bottom = AppSpacing.medium)) {
        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            label = { Text(stringResource(R.string.search_logins)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )
        LazyColumn(Modifier.fillMaxWidth().heightIn(max = 260.dp).selectableGroup()) {
            items(shown, key = { it.name }) { item ->
                val selected = item.name == chosen
                Row(
                    Modifier.fillMaxWidth().heightIn(min = 52.dp).clip(MaterialTheme.shapes.small)
                        .background(
                            if (selected) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surface
                        )
                        .selectable(selected = selected, role = Role.RadioButton) { onChoose(item.name) }
                        .padding(horizontal = AppSpacing.small, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) { NameAndAccount(item.name, item.username) }
            }
        }
    }
}

@Composable
private fun ReviewScreen(model: PasswordModel, progress: ExportProgress) {
    val colors = MaterialTheme.colorScheme
    val placed = remember(progress, model.saved) { WebsiteCodes.placeAll(model.saved, progress.setups) }
    val adding = placed.count { !it.already }
    CodeScreen(stringResource(R.string.codes_from_google_authenticator), model::cancelAddingCode) {
        if (adding == 0) {
            Text(stringResource(if (placed.isEmpty()) R.string.there_are_no_codes_to_add else R.string.all_these_codes_are_saved))
        }
        Column {
            placed.forEachIndexed { index, one ->
                if (index > 0) HorizontalDivider(color = colors.outlineVariant)
                Row(
                    Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(AppSpacing.medium)
                ) {
                    NameAndAccount(one.name, one.setup.account, Modifier.weight(1f))
                    Text(
                        stringResource(
                            when {
                                one.already -> R.string.code_already_saved
                                one.isNew -> R.string.code_new_login
                                else -> R.string.code_existing_login
                            }
                        ),
                        color = colors.onSurfaceVariant,
                        style = MaterialTheme.typography.bodyMedium
                    )
                }
            }
        }
        if (progress.skipped > 0) {
            Text(pluralStringResource(R.plurals.codes_left_out, progress.skipped, progress.skipped), color = colors.error)
        }
        Problem(model.codeProblem)
        if (adding > 0) {
            Hint(stringResource(R.string.try_a_code_before_you_remove_anything))
            Button(onClick = { model.addCodes(progress) }, enabled = !model.busy, modifier = Modifier.fillMaxWidth()) {
                Text(pluralStringResource(R.plurals.add_codes, adding, adding))
            }
        }
    }
}
