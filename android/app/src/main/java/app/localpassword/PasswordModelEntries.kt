package app.localpassword

import android.app.Application
import androidx.lifecycle.viewModelScope
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// Saved entries: replacing a password, history, favorites, the single-field editors, filters and health.
// Part of PasswordModel; see the note on that class.

fun PasswordModel.requestReplace(item: SavedPassword) {
    pendingReplace = item
}

fun PasswordModel.cancelReplace() {
    pendingReplace = null
}

fun PasswordModel.confirmReplace() {
    val item = pendingReplace ?: return
    if (opened == null) return
    pendingReplace = null
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val fresh = withContext(Dispatchers.Default) { Generator.strongReplacementPassword() }
            writer.update { items ->
                Vault.replaceEntryPassword(items, VaultWriter.entryNamed(items, item.name), fresh)
            } ?: return@launch
            revealed = item.name
            copy(fresh)
            status = text(R.string.replaced_the_password_for_and_copied, item.name)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_save_the_new_password)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.showHistory(item: SavedPassword) {
    historyFor = item
}

fun PasswordModel.cancelHistory() {
    historyFor = null
}

fun PasswordModel.copyPrevious(secret: String) {
    historyFor = null
    copy(secret)
    status = text(R.string.copied_a_previous_password)
}

fun PasswordModel.restorePrevious(index: Int) {
    val item = historyFor ?: return
    val currentOpen = opened ?: return
    val current = currentOpen.items.firstOrNull { it.name == item.name } ?: run {
        error = text(R.string.that_saved_password_is_gone)
        historyFor = null
        return
    }
    historyFor = null
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val next = writer.update { items ->
                val latest = VaultWriter.entryNamed(items, current.name)
                if (latest.history != current.history) {
                    throw VaultException(text(R.string.that_saved_password_changed_open_previous))
                }
                Vault.restoreEntryPassword(items, latest, index)
            } ?: return@launch
            val restored = next.first { it.name == current.name }
            revealed = restored.name
            copy(restored.password)
            status = text(R.string.restored_the_previous_password_for_and, restored.name)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_restore_that_password)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.toggleFavorite(item: SavedPassword) {
    val currentOpen = opened ?: return
    val current = currentOpen.items.firstOrNull { it.name == item.name } ?: run {
        error = text(R.string.that_saved_password_is_gone)
        return
    }
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val next = writer.update { items ->
                Vault.toggleEntryFavorite(items, VaultWriter.entryNamed(items, current.name))
            } ?: return@launch
            val stamped = next.first { it.name == current.name }
            status = if (stamped.favorite) {
                text(R.string.favorited, stamped.name)
            } else {
                text(R.string.cleared_favorite_on, stamped.name)
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_update_favorite)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.duplicateEntry(item: SavedPassword) {
    val currentOpen = opened ?: return
    val current = currentOpen.items.firstOrNull { it.name == item.name } ?: run {
        error = text(R.string.that_saved_password_is_gone)
        return
    }
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val next = writer.update { items ->
                Vault.duplicateEntry(items, VaultWriter.entryNamed(items, current.name))
            } ?: return@launch
            status = text(R.string.duplicated_as, next.first().name)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_duplicate_that_entry)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.beginEdit(item: SavedPassword) {
    editing = item
}

fun PasswordModel.cancelEdit() {
    editing = null
}

fun PasswordModel.saveEdit(updated: SavedPassword) {
    if (opened == null) return
    val previous = editing ?: return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            var stamped = previous
            writer.update { items ->
                val latest = VaultWriter.entryNamed(items, previous.name)
                val now = Vault.utcNow()
                val base = Totp.withKey(
                    latest.copy(
                        name = updated.name,
                        username = updated.username,
                        url = updated.url,
                        notes = updated.notes,
                        category = updated.category,
                        favorite = updated.favorite,
                        archived = updated.archived,
                        created = latest.created.ifEmpty { now }
                    ),
                    Totp.text(updated)
                )
                stamped = if (updated.password != latest.password) {
                    Vault.withChangedPassword(base, updated.password)
                } else {
                    Vault.normalizeEntry(base.copy(modified = now))
                }
                if (stamped.name != previous.name &&
                    items.any { it.name != previous.name && Vault.nameKey(it.name) == Vault.nameKey(stamped.name) }
                ) {
                    throw VaultException(text(R.string.another_saved_password_already_uses_that))
                }
                listOf(stamped) + items.filter { it.name != previous.name }
            } ?: return@launch
            if (selectedEntryName == previous.name) selectedEntryName = stamped.name
            if (revealed == previous.name) revealed = stamped.name
            editing = null
            status = text(R.string.updated, stamped.name)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.not_saved)
        } finally {
            busy = false
        }
    }
}

/** Saves a wallet seed phrase or another app's recovery words as a new entry. */
fun PasswordModel.addRecoveryWords(name: String, words: String, category: String, notes: String) {
    if (opened == null) return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val now = Vault.utcNow()
            val fresh = SavedPassword(
                Vault.cleanName(name),
                RecoveryWords.clean(words),
                notes = Vault.cleanNotes(notes),
                category = Vault.cleanCategory(category),
                created = now,
                modified = now,
                extras = RecoveryWords.marked(emptyMap())
            )
            writer.update { items -> Vault.addEntry(items, fresh) } ?: return@launch
            addingWords = false
            status = text(R.string.saved_entry, fresh.name)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.not_saved)
        } finally {
            busy = false
        }
    }
}

/** Saves changes to the recovery words entry being edited. */
fun PasswordModel.saveRecoveryWordsEdit(
    name: String,
    words: String,
    category: String,
    notes: String,
    favorite: Boolean,
    archived: Boolean
) {
    val previous = editing ?: return
    val cleaned = try {
        RecoveryWords.clean(words)
    } catch (exc: VaultException) {
        error = exc.message ?: text(R.string.not_saved)
        return
    }
    saveEdit(
        previous.copy(
            name = name,
            password = cleaned,
            username = "",
            url = "",
            category = category,
            notes = notes,
            favorite = favorite,
            archived = archived,
            extras = RecoveryWords.marked(previous.extras) - Totp.KEY
        )
    )
}

fun PasswordModel.filteredSaved(): List<SavedPassword> {
    val needle = savedQuery.trim().lowercase(Locale.getDefault())
    val pool = if (archivedOnly) saved.filter { it.archived } else Vault.activeSavedEntries(saved)
    val matches = pool.filter { item ->
        val matchesQuery = needle.isEmpty() || listOf(
            item.name,
            item.username,
            item.url,
            item.notes,
            item.category
        ).any { it.lowercase(Locale.getDefault()).contains(needle) }
        val matchesFavorite = !favoritesOnly || item.favorite
        val matchesAttention =
            !needsAttentionOnly || healthReview.matches(item, pool, strength = healthStrength, breached = { isBreached(it) })
        val matchesCategory = categoryFilter == "all" || item.category == categoryFilter
        val matchesCodes = !codesOnly || (SignIn.hasCode(item.extras) && !RecoveryWords.isRecoveryWords(item))
        matchesQuery && matchesFavorite && matchesAttention && matchesCategory && matchesCodes
    }
    return Vault.sortedSavedEntries(matches, savedSortMode)
}

fun PasswordModel.toggleArchived(item: SavedPassword) {
    val currentOpen = opened ?: return
    val current = currentOpen.items.firstOrNull { it.name == item.name } ?: run {
        error = text(R.string.that_saved_password_is_gone)
        return
    }
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val next = writer.update { items ->
                Vault.toggleEntryArchived(items, VaultWriter.entryNamed(items, current.name))
            } ?: return@launch
            val stamped = next.first { it.name == current.name }
            status = if (stamped.archived) {
                text(R.string.archived, stamped.name)
            } else {
                text(R.string.unarchived, stamped.name)
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_update_archive)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.reuseWarning(item: SavedPassword): String = Vault.reuseWarningFor(item, saved)

fun PasswordModel.strengthWarning(item: SavedPassword): String = Vault.strengthWarningFor(item, healthStrength)

fun PasswordModel.reusedPasswordCount(): Int = Vault.reusedPasswordGroups(saved).size

fun PasswordModel.weakPasswordCount(): Int = Vault.weakPasswordNames(saved, healthStrength).size

fun PasswordModel.passwordHealthSummary(): PasswordHealth =
    Vault.passwordHealthSummary(saved, strength = healthStrength, breached = { isBreached(it) })

fun PasswordModel.staleWarning(item: SavedPassword): String = Vault.staleWarningFor(item)

fun PasswordModel.openUrl(url: String) {
    val target = Vault.browseableUrl(url) ?: run {
        error = text(R.string.that_url_could_not_be_opened)
        return
    }
    try {
        val intent = android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse(target))
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
        getApplication<Application>().startActivity(intent)
        status = text(R.string.opening, target)
        error = ""
    } catch (_: Exception) {
        error = text(R.string.that_url_could_not_be_opened)
    }
}

fun PasswordModel.categories(): List<String> =
    saved.map { it.category }.filter { it.isNotEmpty() }.distinct().sortedBy { it.lowercase(Locale.getDefault()) }

fun PasswordModel.requestDeletePasskey(item: SavedPassword, credentialId: String) {
    pendingPasskeyDelete = item.name to credentialId
}

fun PasswordModel.cancelDeletePasskey() {
    pendingPasskeyDelete = null
}

/**
 * Deletes one passkey, recording it so synced devices delete it too. A login with no password, no
 * website code and no other passkey would be empty, so deleting its last passkey removes the login, with Undo.
 */
fun PasswordModel.confirmDeletePasskey() {
    val (name, credentialId) = pendingPasskeyDelete ?: return
    if (opened == null) return
    pendingPasskeyDelete = null
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            var site = ""
            var removed: SavedPassword? = null
            writer.update { items ->
                val latest = VaultWriter.entryNamed(items, name)
                val keys = Passkeys.passkeysOf(latest.extras)
                val passkey = keys.firstOrNull { it.optString("credential_id") == credentialId }
                    ?: throw VaultException(text(R.string.that_passkey_is_gone))
                site = passkey.optString("rp_id")
                if (latest.password.isEmpty() && keys.size == 1 && !SignIn.hasCode(latest.extras)) {
                    removed = latest
                    Vault.removeEntry(items, latest)
                } else {
                    val changed = latest.copy(extras = Passkeys.withoutPasskey(latest.extras, credentialId, Vault.utcNow()))
                    listOf(changed) + items.filter { it.name != name }
                }
            } ?: return@launch
            val gone = removed
            if (gone != null) {
                lastRemoved = gone
                if (revealed == name) revealed = null
                status = text(R.string.removed_undo_to_put_it_back, name)
            } else {
                status = text(R.string.deleted_the_passkey_for, site, name)
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_delete_the_passkey)
        } finally {
            busy = false
        }
    }
}
