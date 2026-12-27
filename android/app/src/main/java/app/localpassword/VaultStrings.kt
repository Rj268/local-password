// Keys are the vault module's exact English messages; keep them on one line.
@file:Suppress("ktlint:standard:max-line-length")

package app.localpassword

import android.content.Context

/** Shows the vault module's English messages from string resources, so they follow the app language. */
internal class AndroidVaultMessages(context: Context) : VaultMessages {
    private val context = context.applicationContext

    override fun text(english: String): String = VAULT_TEXT[english]?.let(context::getString) ?: english

    override fun plural(one: String, other: String, count: Int): String =
        VAULT_PLURALS[one]?.let { context.resources.getQuantityString(it, count) } ?: super.plural(one, other, count)
}

internal fun installVaultText(context: Context) {
    if (VaultText.messages !is AndroidVaultMessages) VaultText.messages = AndroidVaultMessages(context)
}

// Keyed by the exact English text in the vault module; VaultTextCatalogTest keeps this in step with it.
internal val VAULT_TEXT: Map<String, Int> = mapOf(
    "These exclusions leave no characters. Enable a character type or remove an exclusion." to
        R.string.vault_these_exclusions_leave_no_characters_enable,
    "Choose at least one character type." to R.string.vault_choose_at_least_one_character_type,
    "Password length must be between 1 and 1024." to R.string.vault_password_length_must_be_between_1,
    "Word count must be between 1 and 20." to R.string.vault_word_count_must_be_between_1,
    "The passphrase word list is empty." to R.string.vault_the_passphrase_word_list_is_empty,
    "about %1\$s bits" to R.string.vault_about_bits,
    "Very weak" to R.string.vault_very_weak,
    "Weak" to R.string.vault_weak,
    "Fair" to R.string.vault_fair,
    "Strong" to R.string.vault_strong,
    "Very strong" to R.string.vault_very_strong,
    "Use at least %1\$s characters for the passphrase." to R.string.vault_use_at_least_characters_for_the,
    "That passphrase is on lists of common passwords. Choose something else." to R.string.vault_that_passphrase_is_on_lists_of,
    "That passphrase is too easy to guess (about %1\$s bits; %2\$s needed). Try four or more random words." to
        R.string.vault_that_passphrase_is_too_easy_to,
    "Too weak" to R.string.vault_too_weak,
    "Acceptable" to R.string.vault_acceptable,
    "%1\$s: about %2\$s bits (estimate)." to R.string.vault_about_bits_estimate,
    "To check you have the recovery key, type %1\$s from what you wrote down." to R.string.vault_to_check_you_have_the_recovery,
    " and " to R.string.vault_and,
    "word %1\$s" to R.string.vault_word,
    "That passphrase or recovery key did not unlock the vault." to R.string.vault_that_passphrase_or_recovery_key_did,
    "The vault file is damaged." to R.string.vault_the_saved_password_file_is_damaged,
    "This vault was saved by a newer version of Local Password. Update this app to open it." to
        R.string.vault_this_vault_was_saved_by_a_newer_version,
    "This phone does not have enough free memory to open this vault. Close other apps and try again." to
        R.string.vault_this_phone_does_not_have_enough_memory,
    "Last used %1\$s" to R.string.vault_last_used,
    "Not used yet" to R.string.vault_not_used_yet,
    "Enter the recovery words to save." to R.string.vault_enter_the_recovery_words_to_save,
    "That is more than %1\$s words. Save each set of recovery words as its own entry." to R.string.vault_that_is_more_than_words,
    "Created %1\$s" to R.string.vault_created,
    "Changed %1\$s" to R.string.vault_changed,
    "That login is gone." to R.string.vault_that_saved_password_is_gone,
    "This login has only a passkey, so there is no password to copy." to R.string.vault_this_login_has_only_a_passkey,
    "A login already uses that name. Choose a different name, or use Edit in Vault to update it. Nothing was replaced." to
        R.string.vault_a_saved_password_already_uses_that,
    "Another login already uses that name." to R.string.vault_another_saved_password_already_uses_that,
    "That CSV file is not UTF-8 text. Export it again as UTF-8." to R.string.vault_that_csv_file_is_not_utf8,
    "That CSV file is empty." to R.string.vault_that_csv_file_is_empty,
    "Those logins could not be read. Try the transfer again." to R.string.vault_those_logins_could_not_be_read,
    "That transfer is too large to import." to R.string.vault_that_transfer_is_too_large,
    "These logins use a newer transfer format. Update Local Password and try again." to
        R.string.vault_these_logins_use_a_newer_format,
    "That transfer has more than %1\$s items." to R.string.vault_that_transfer_has_more_than_items,
    "Imported %1\$s" to R.string.vault_imported_number,
    "That CSV file has no header row." to R.string.vault_that_csv_file_has_no_header,
    "That CSV file needs a password column." to R.string.vault_that_csv_file_needs_a_password,
    "No password rows were found in that CSV file." to R.string.vault_no_password_rows_were_found_in,
    "There are no logins to export." to R.string.vault_there_are_no_saved_passwords_to,
    "Same password as %1\$s." to R.string.vault_same_password_as,
    "Same password as %1\$s and %2\$s." to R.string.vault_same_password_as_and,
    "%1\$s password (about %2\$s bits): it follows a common password or pattern." to R.string.vault_password_about_bits_it_follows_a,
    "%1\$s password (about %2\$s bits)." to R.string.vault_password_about_bits,
    "Not changed since %1\$s." to R.string.vault_not_changed_since,
    "That previous password is gone." to R.string.vault_that_previous_password_is_gone,
    "That is already the current password." to R.string.vault_that_is_already_the_current_password,
    "The username must be 200 characters or fewer." to R.string.vault_the_username_must_be_200_characters,
    "The URL must be 500 characters or fewer." to R.string.vault_the_url_must_be_500_characters,
    "Notes must be 2000 characters or fewer." to R.string.vault_notes_must_be_2000_characters_or,
    "The category must be 40 characters or fewer." to R.string.vault_the_category_must_be_40_characters,
    "That passphrase did not unlock the vault." to R.string.vault_that_passphrase_did_not_unlock_the,
    "The recovery key is not complete." to R.string.vault_the_recovery_key_is_not_complete,
    "The name must be a single line." to R.string.vault_the_name_must_be_a_single,
    "Name this password so you can recognize it later." to R.string.vault_name_this_password_so_you_can,
    "The name must be 80 characters or fewer." to R.string.vault_the_name_must_be_80_characters,
    "A password must be a single line." to R.string.vault_a_saved_password_must_be_a,
    "Too many wrong pairing codes, so the offer stopped. Nothing was sent. Start a new offer to try again." to
        R.string.vault_too_many_wrong_pairing_codes_so,
    "The pairing code is 6 digits." to R.string.vault_the_pairing_code_is_6_digits,
    "Could not offer the vault on this network." to R.string.vault_could_not_offer_the_vault_on,
    "The offer timed out after two minutes, so its code no longer works and nothing was sent. Start a new one to get a new code." to
        R.string.vault_the_offer_timed_out,
    "port %1\$s" to R.string.vault_port,
    "Could not listen for the other device." to R.string.vault_could_not_listen_for_the_other,
    "No device is offering a vault." to R.string.vault_no_device_is_offering_a_vault,
    "No device is waiting to add this one. On a device that has your vault, choose Add a device, keep it open, and check that both devices are on the same Wi-Fi." to
        R.string.vault_no_device_waiting_to_add,
    "This device cannot look for others on the network. Use Receive vault and type the address instead." to
        R.string.vault_cannot_look_for_others,
    "That pairing code was refused." to R.string.vault_that_pairing_code_was_refused,
    "The other device closed the connection." to R.string.vault_the_other_device_closed_the_connection,
    "The other device refused the connection. If it has Local Password 1.32 or earlier, update it, then try again." to
        R.string.vault_the_other_device_refused_the_connection,
    "Could not reach the other device." to R.string.vault_could_not_reach_the_other_device,
    "That two-factor key was not recognized. Paste the setup key or the otpauth:// link the site shows." to
        R.string.vault_that_two_factor_key_was_not_recognized,
    "That QR code is not for two-factor sign-in. Scan the one the site shows when you turn it on." to
        R.string.vault_that_qr_code_is_not_for,
    "That Google Authenticator QR code could not be read. Show it again there and scan it once more." to
        R.string.vault_that_google_authenticator_qr_code,
    "This site uses counter-based codes, which Local Password does not support." to
        R.string.vault_this_site_uses_counter_based_codes,
    "Website code" to R.string.vault_website_code,
    "The other device's address needs a port, such as 192.168.1.20:12345." to R.string.vault_the_other_device_s_address_needs,
    "This vault is larger than %1\$s MB, too large to send over the network. Use Export vault and copy the file to the other device instead." to
        R.string.vault_this_vault_is_larger_than_mb,
    "The other device's vault is larger than %1\$s MB, too large to receive over the network. Use Export vault on that device and copy the file here instead." to
        R.string.vault_the_other_device_s_vault_is_larger,
    "A synced copy is damaged." to R.string.vault_a_synced_copy_is_damaged,
    "The vault is locked. Unlock it and try again." to R.string.vault_saved_passwords_are_locked_unlock,
    "This vault was made by an older version and has no recovery key, so it can only be read. Change the passphrase in Settings to add a recovery key, then save your change." to
        R.string.vault_lpv1_read_only,
    "A synced copy was made by a newer version of Local Password. Update this device." to R.string.vault_a_synced_copy_was_made_by_a_newer,
    "Unlock the vault and add a recovery key before syncing it." to R.string.vault_unlock_the_vault_and_add_a_recovery_key,
    "The sync folder is missing. Check that the sync app is running, or choose the folder again." to
        R.string.vault_the_sync_folder_is_missing,
    "No other device has synced to this folder yet." to R.string.vault_no_other_device_has_synced,
    "That passphrase or recovery key did not open the files in this folder." to R.string.vault_passphrase_did_not_open_folder
)

// Keyed by the singular English text.
internal val VAULT_PLURALS: Map<String, Int> = mapOf(
    "Same password as %1\$s other saved entry." to R.plurals.vault_same_password_as_other_saved_entries
)
