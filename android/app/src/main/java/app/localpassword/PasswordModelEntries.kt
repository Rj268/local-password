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

fun PasswordModel.beginRename(item: SavedPassword) {
    error = ""
    renaming = item
}

fun PasswordModel.cancelRename() {
    renaming = null
    error = ""
}

fun PasswordModel.confirmRename(newName: String) {
    if (opened == null) return
    val current = renaming ?: return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val label = withContext(Dispatchers.Default) { Vault.cleanName(newName) }
            if (label == current.name) {
                status = text(R.string.already_uses_that_name, current.name)
                renaming = null
                return@launch
            }
            val next = writer.update { items ->
                Vault.renameEntry(items, VaultWriter.entryNamed(items, current.name), label)
            } ?: return@launch
            if (selectedEntryName == current.name) selectedEntryName = label
            if (revealed == current.name) revealed = label
            renaming = null
            status = text(R.string.renamed_to, label)
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_rename_that_entry)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.beginCategory(item: SavedPassword) {
    error = ""
    categorizing = item
}

fun PasswordModel.cancelCategory() {
    categorizing = null
    error = ""
}

fun PasswordModel.confirmCategory(category: String) {
    if (opened == null) return
    val current = categorizing ?: return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val label = withContext(Dispatchers.Default) { Vault.cleanCategory(category) }
            if (label == current.category) {
                status = if (current.category.isNotEmpty()) {
                    text(R.string.already_uses_that_category, current.name)
                } else {
                    text(R.string.has_no_category, current.name)
                }
                categorizing = null
                return@launch
            }
            val next = writer.update { items ->
                Vault.setEntryCategory(items, VaultWriter.entryNamed(items, current.name), label)
            } ?: return@launch
            categorizing = null
            val stamped = next.first { it.name == current.name }
            status = if (stamped.category.isNotEmpty()) {
                text(R.string.set_category_on_to, stamped.name, stamped.category)
            } else {
                text(R.string.cleared_category_on, stamped.name)
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_update_that_category)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.beginUsername(item: SavedPassword) {
    error = ""
    editingUsername = item
}

fun PasswordModel.cancelUsername() {
    editingUsername = null
    error = ""
}

fun PasswordModel.confirmUsername(username: String) {
    if (opened == null) return
    val current = editingUsername ?: return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val label = withContext(Dispatchers.Default) { Vault.cleanUsername(username) }
            if (label == current.username) {
                status = if (current.username.isNotEmpty()) {
                    text(R.string.already_uses_that_username, current.name)
                } else {
                    text(R.string.has_no_username, current.name)
                }
                editingUsername = null
                return@launch
            }
            val next = writer.update { items ->
                Vault.setEntryUsername(items, VaultWriter.entryNamed(items, current.name), label)
            } ?: return@launch
            editingUsername = null
            val stamped = next.first { it.name == current.name }
            status = if (stamped.username.isNotEmpty()) {
                text(R.string.set_username_on_to, stamped.name, stamped.username)
            } else {
                text(R.string.cleared_username_on, stamped.name)
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_update_that_username)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.beginUrl(item: SavedPassword) {
    error = ""
    editingUrl = item
}

fun PasswordModel.cancelUrl() {
    editingUrl = null
    error = ""
}

fun PasswordModel.confirmUrl(url: String) {
    if (opened == null) return
    val current = editingUrl ?: return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val label = withContext(Dispatchers.Default) { Vault.cleanUrl(url) }
            if (label == current.url) {
                status = if (current.url.isNotEmpty()) {
                    text(R.string.already_uses_that_url, current.name)
                } else {
                    text(R.string.has_no_url, current.name)
                }
                editingUrl = null
                return@launch
            }
            val next = writer.update { items ->
                Vault.setEntryUrl(items, VaultWriter.entryNamed(items, current.name), label)
            } ?: return@launch
            editingUrl = null
            val stamped = next.first { it.name == current.name }
            status = if (stamped.url.isNotEmpty()) {
                text(R.string.set_url_on, stamped.name)
            } else {
                text(R.string.cleared_url_on, stamped.name)
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_update_that_url)
        } finally {
            busy = false
        }
    }
}

fun PasswordModel.beginNotes(item: SavedPassword) {
    error = ""
    editingNotes = item
}

fun PasswordModel.cancelNotes() {
    editingNotes = null
    error = ""
}

fun PasswordModel.confirmNotes(notes: String) {
    if (opened == null) return
    val current = editingNotes ?: return
    viewModelScope.launch {
        busy = true
        error = ""
        try {
            val label = withContext(Dispatchers.Default) { Vault.cleanNotes(notes) }
            if (label == current.notes) {
                status = if (current.notes.isNotEmpty()) {
                    text(R.string.already_uses_those_notes, current.name)
                } else {
                    text(R.string.has_no_notes, current.name)
                }
                editingNotes = null
                return@launch
            }
            val next = writer.update { items ->
                Vault.setEntryNotes(items, VaultWriter.entryNamed(items, current.name), label)
            } ?: return@launch
            editingNotes = null
            val stamped = next.first { it.name == current.name }
            status = if (stamped.notes.isNotEmpty()) {
                text(R.string.updated_notes_on, stamped.name)
            } else {
                text(R.string.cleared_notes_on, stamped.name)
            }
        } catch (exc: VaultException) {
            error = exc.message ?: text(R.string.could_not_update_those_notes)
        } finally {
            busy = false
        }
    }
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
        val matchesAttention = !needsAttentionOnly || healthReview.matches(item, pool, strength = healthStrength)
        val matchesCategory = categoryFilter == "all" || item.category == categoryFilter
        matchesQuery && matchesFavorite && matchesAttention && matchesCategory
    }
    return Vault.sortedSavedEntries(matches, savedSortMode, allItems = pool)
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

fun PasswordModel.passwordHealthSummary(): PasswordHealth = Vault.passwordHealthSummary(saved, strength = healthStrength)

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
