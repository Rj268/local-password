"""The Settings page: preferences, updates, diagnostics, passphrase, backups, and import and export."""

from __future__ import annotations

import hashlib
import os
import sys
import threading
import webbrowser
from dataclasses import replace
from datetime import date
from pathlib import Path

import activity_log
import app_transfer
import browser_setup
import crash_log
import credential_exchange
import desktop_biometrics
import folder_sync
import setup_links
import store_package
import system_logins
import wifi_sync
from i18n import _, ngettext
from preferences import (
    AUTO_LOCK_OPTIONS,
    CLIPBOARD_CLEAR_OPTIONS,
    DEFAULT_AUTO_LOCK_SECONDS,
    DEFAULT_CLIPBOARD_CLEAR_SECONDS,
    THEME_DARK,
    THEME_LIGHT,
    THEME_OPTIONS,
    THEME_SYSTEM,
    _normalize_choice,
    activity_path,
    clear_onboarding_done,
    diagnostics_path,
    resolve_dark_mode,
    store_appearance_mode,
    store_preferences,
)
from ui_common import label_control, set_accessible_name
from update_check import UpdateResult, automatic_check_due, check_for_update
from vault_model import SavedPassword
from vault_store import (
    CSV_EXPORT_NOTE,
    CSV_EXPORT_STEPS,
    IMPORT_MERGE,
    IMPORT_REPLACE,
    MAX_VAULT_BACKUPS,
    VaultChangedError,
    backup_vault_file,
    backups_sealed_like,
    change_vault_credentials,
    delete_vault,
    format_password_csv,
    import_details,
    is_vault_blob,
    list_vault_backups,
    merge_with_report,
    new_recovery_key,
    open_vault_bytes,
    read_password_csv,
    read_vault_blob,
    saved_passwords_path,
    store_vault_blob,
    vault_backup_directory,
    vault_path,
    write_private_export,
)

SUPPORT_URL = "https://github.com/Rj268/local-password/blob/main/docs/SUSTAINABILITY.md"
USER_GUIDE_URL = "https://github.com/Rj268/local-password/blob/main/USER_GUIDE.md"
WEBSITE_URL = "https://localpassword.org/"
REPORT_PROBLEM_URL = "https://github.com/Rj268/local-password/issues/new/choose"
# Until the extension is in the browser stores, its page explains how to add it.
EXTENSION_URL = "https://github.com/Rj268/local-password/blob/main/extensions/README.md"


def website_address() -> str:
    """The website's page in the app's language: the Spanish page when the app is in Spanish."""
    # Translators: this is the language of the app's text. Spanish uses "es"; leave it as "en" otherwise.
    return WEBSITE_URL + "es/" if _("website-language:en") == "website-language:es" else WEBSITE_URL


THIRD_PARTY_NOTICES = "THIRD_PARTY_NOTICES.txt"


def third_party_notices_path() -> Path | None:
    """The notices a Windows or macOS build ships with, or None when running from source or a .deb."""
    candidates = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidates.append(Path(bundle) / THIRD_PARTY_NOTICES)
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / THIRD_PARTY_NOTICES)
    return next((path for path in candidates if path.is_file()), None)
# GTK reserves negative response ids; a custom button needs a positive one.
IMPORT_REPLACE_RESPONSE = 1


class SettingsPage:
    """The Settings page: preferences, updates, diagnostics, passphrase, backups, and import and export.

    A part of PasswordWindow: its methods use the window's widgets and state through self.
    """

    def _learn_more(self, summary: str, details):
        """One short line, with the full explanation folded under Learn more."""
        gtk = self.gtk
        box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
        line = gtk.Label(label=summary, xalign=0)
        line.set_line_wrap(True)
        line.get_style_context().add_class("hint")
        box.pack_start(line, False, False, 0)
        more = gtk.Expander(label=_("Learn more"))
        details.set_margin_top(4)
        more.add(details)
        box.pack_start(more, False, False, 0)
        return box

    def set_theme_mode(self, mode: str) -> None:
        chosen = mode.casefold().strip()
        if chosen not in THEME_OPTIONS:
            return
        self.theme_mode = chosen
        self.dark = resolve_dark_mode(chosen)
        self.apply_dark()
        self._style_theme_buttons()
        try:
            store_appearance_mode(chosen)
        except OSError:
            pass

    def _style_theme_buttons(self) -> None:
        buttons = getattr(self, "theme_buttons", None)
        if not buttons:
            return
        for mode, button in buttons.items():
            style = button.get_style_context()
            if mode == self.theme_mode:
                style.add_class("on")
                style.remove_class("off")
            else:
                style.add_class("off")
                style.remove_class("on")

    def _persist_preferences(self) -> None:
        try:
            store_preferences(self.preferences)
        except OSError:
            self._sync_note(_("Could not save that setting on this computer."))

    def _on_clipboard_clear_changed(self, *_args) -> None:
        active = self.clipboard_clear_combo.get_active_id()
        if active is None:
            return
        seconds = _normalize_choice(
            int(active), CLIPBOARD_CLEAR_OPTIONS, DEFAULT_CLIPBOARD_CLEAR_SECONDS
        )
        self.preferences = replace(self.preferences, clipboard_clear_seconds=seconds)
        self._persist_preferences()

    def _on_auto_lock_changed(self, *_args) -> None:
        active = self.auto_lock_combo.get_active_id()
        if active is None:
            return
        seconds = _normalize_choice(int(active), AUTO_LOCK_OPTIONS, DEFAULT_AUTO_LOCK_SECONDS)
        self.preferences = replace(self.preferences, auto_lock_seconds=seconds)
        self._persist_preferences()
        self._note_activity()
        self._arm_auto_lock_timer()

    def _on_confirm_reveal_toggled(self, button) -> None:
        self.preferences = replace(
            self.preferences, confirm_before_reveal=bool(button.get_active())
        )
        self._persist_preferences()

    def _on_lock_on_sleep_toggled(self, button) -> None:
        self.preferences = replace(self.preferences, lock_on_sleep=bool(button.get_active()))
        self._persist_preferences()

    def _on_lock_on_open_toggled(self, button) -> None:
        self.preferences = replace(
            self.preferences, lock_on_open=bool(button.get_active())
        )
        self._persist_preferences()

    def _show_biometric_state(self) -> None:
        """Set the switch to whether the passphrase is really kept for Touch ID or Windows Hello."""
        bio = desktop_biometrics.store()
        self.biometric_button.set_active(bio is not None and bio.has_item())

    def _on_biometric_toggled(self, button) -> None:
        bio = desktop_biometrics.store()
        # The switch already says what is so: _show_biometric_state set it. A flag around set_active
        # cannot tell: GTK runs this again only after the handler that called set_active returns.
        if bio is None or button.get_active() == bio.has_item():
            return
        if not button.get_active():
            # Turning it off asks who is there first: {name}, or the passphrase if that is
            # cancelled. Someone at an unlocked computer cannot quietly switch it off.
            def check(secret: str) -> None:
                open_vault_bytes(secret, read_vault_blob())

            confirmed = vault_path().is_file() and self._prompt_passphrase(
                confirm=False,
                message=_("Enter the passphrase to turn off {name} unlock.").format(name=bio.name),
                attempt=check,
            ) is not None
            if not confirmed and vault_path().is_file():
                self.status.set_text(_("{name} unlock is still on.").format(name=bio.name))
                self._show_biometric_state()
                return
            bio.remove()
            self.status.set_text(_("{name} unlock is off.").format(name=bio.name))
            return
        if not vault_path().is_file():
            self.status.set_text(_("Save a password first. There is no vault to unlock yet."))
            self._show_biometric_state()
            return

        def attempt(secret: str) -> None:
            open_vault_bytes(secret, read_vault_blob())

        phrase = self._prompt_passphrase(
            confirm=False,
            message=_("Enter the passphrase to turn on {name} unlock.").format(name=bio.name),
            attempt=attempt,
        )
        if phrase is not None:
            self._turn_on_biometrics(phrase)
        self._show_biometric_state()

    def _show_system_autofill(self) -> None:
        """Whether macOS lets Local Password fill, and the button that asks for it."""
        known = self.system_autofill_on is not None
        self.system_autofill_label.set_text(
            _("AutoFill in Safari and other apps is on.") if self.system_autofill_on
            else _("AutoFill in Safari and other apps is off.")
        )
        self.system_autofill_label.set_visible(known)
        self.system_autofill_button.set_visible(self._system_logins is not None and not self.system_autofill_on)

    def _on_list_in_system_toggled(self, button) -> None:
        self.preferences = replace(self.preferences, list_in_system=bool(button.get_active()))
        self._persist_preferences()
        self._system_logins_sent = ""
        self._sync_system_logins()

    def _sync_system_logins(self) -> None:
        """Mac: keep macOS's AutoFill list of logins in step with the vault (see system_logins).

        Turned off, the list is emptied. While the vault is locked the list stays, so Safari
        can still offer the logins; picking one asks this app, which asks for the passphrase.
        """
        store = getattr(self, "_system_logins", None)
        if store is None:
            return
        try:
            if not self.preferences.list_in_system:
                if self._system_logins_sent != "cleared" and store.clear():
                    self._system_logins_sent = "cleared"
                return
            if self.vault_key is None:
                return
            found = system_logins.identities(self.saved)
            mark = found.fingerprint()
            if mark != self._system_logins_sent and store.replace(found):
                self._system_logins_sent = mark
        except Exception:  # noqa: BLE001 - macOS's list is a convenience; the vault must keep working.
            self._system_logins_sent = ""

    def _on_weekly_updates_toggled(self, button) -> None:
        self.preferences = replace(self.preferences, check_updates_weekly=bool(button.get_active()))
        self._persist_preferences()

    def on_check_for_updates(self, *_args) -> None:
        self._start_update_check(automatic=False)

    def maybe_check_for_updates(self) -> bool:
        """The weekly check, which runs only after the user turns it on."""
        if store_package.running_from_store():
            return False
        if automatic_check_due(
            self.preferences.check_updates_weekly, self.preferences.last_update_check, date.today()
        ):
            self._start_update_check(automatic=True)
        return False

    def _start_update_check(self, *, automatic: bool) -> None:
        if self._update_check_running:
            return
        self._update_check_running = True
        self.check_updates_button.set_sensitive(False)
        if not automatic:
            self.update_status.set_text(_("Asking GitHub for the newest release…"))

        def worker() -> None:
            from gi.repository import GLib

            try:
                result = check_for_update(self.APP_VERSION)
                GLib.idle_add(self._update_check_finished, result, None, automatic)
            except ValueError as exc:
                GLib.idle_add(self._update_check_finished, None, str(exc), automatic)
            except Exception:
                GLib.idle_add(self._update_check_finished, None, _("Could not finish the update check."), automatic)

        threading.Thread(target=worker, daemon=True).start()

    def _update_check_finished(self, result: UpdateResult | None, error: str | None, automatic: bool) -> bool:
        self._update_check_running = False
        self.check_updates_button.set_sensitive(True)
        if result is None:
            if not automatic:
                self.update_status.set_text(error or _("Could not finish the update check."))
            return False
        self.preferences = replace(self.preferences, last_update_check=date.today().isoformat())
        self._persist_preferences()
        self._latest_release = result
        if result.newer:
            self.update_status.set_text(
                _("Local Password {latest} is available. This is {APP_VERSION}.").format(
                    latest=result.latest, APP_VERSION=self.APP_VERSION
                )
            )
            self.release_page_button.show()
            self.update_available_button.show()
        else:
            self.update_status.set_text(
                _("You have the newest release ({APP_VERSION}).").format(APP_VERSION=self.APP_VERSION)
            )
            self.release_page_button.hide()
            self.update_available_button.hide()
        return False

    def _refresh_browser_fill(self, message: str = "") -> None:
        """Say which browsers can start the helper, and whether this copy of the app has one."""
        host = browser_setup.bundled_host()
        registered = browser_setup.registered()
        if not message:
            if host is None:
                message = _(
                    "This copy of the app has no browser helper. The Windows, macOS and Linux packages "
                    "include one; from source, build it with python3 extensions/build_native_host.py."
                )
            elif not registered:
                message = _("Not set up.")
            elif any(browser_setup.registered_host(browser) != host for browser in registered):
                message = _("Set up for another copy of the app. Choose Set up browser fill again.")
            else:
                message = _("Set up for: {browsers}.").format(browsers=", ".join(b.label for b in registered))
        self.browser_status.set_text(message)
        self.browser_setup_button.set_sensitive(host is not None)
        self.browser_remove_button.set_sensitive(bool(registered))

    def show_system_bridge_problem(self) -> None:
        """On a Mac, say when Safari and other apps cannot reach this app, and the system's reason."""
        label = getattr(self, "system_bridge_status", None)
        if label is None:
            return
        problem = getattr(self, "system_bridge_problem", "")
        if problem:
            label.set_text(
                _("Safari and other Mac apps cannot reach this app ({reason}). Quit and reopen it; "
                  "if this stays, use Report a problem.").format(reason=problem)
            )
            label.show()
        else:
            label.set_text("")
            label.hide()

    def on_set_up_browser_fill(self, *_args) -> None:
        self._note_activity()
        host = browser_setup.bundled_host()
        if host is None:
            self._refresh_browser_fill()
            return
        browsers = browser_setup.installed()
        if not browsers:
            message = _("No Chrome, Chromium, Brave, Edge or Firefox profile was found. Open the browser once, then try again.")
            self._refresh_browser_fill(message)
            self._show_browser_setup_result([], [], message)
            return
        done, failed = [], []
        for browser in browsers:
            try:
                browser_setup.register(browser, host)
            except OSError:
                failed.append(browser.label)
            else:
                done.append(browser.label)
        self._refresh_browser_fill()
        if failed:
            self.browser_status.set_text(
                self.browser_status.get_text()
                + " "
                + _("Could not set up: {browsers}.").format(browsers=", ".join(failed))
            )
        else:
            self.browser_status.set_text(
                self.browser_status.get_text() + " " + _("Restart the browser, then use the extension's button.")
            )
        self._show_browser_setup_result(done, failed)

    def _show_browser_setup_result(self, done: list[str], failed: list[str], problem: str = "") -> None:
        """Say plainly, in a window, which browsers are now set up and what to do next."""
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("OK"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(16)
        content.set_spacing(8)
        if done and not failed:
            title = _("Browser fill is set up")
        elif done:
            title = _("Browser fill is set up for some browsers")
        else:
            title = _("Browser fill is not set up")
        heading = gtk.Label(label=title, xalign=0)
        heading.get_style_context().add_class("section-title")
        content.pack_start(heading, False, False, 0)
        lines = [_("✓ {browser}").format(browser=name) for name in done]
        lines += [_("✗ {browser}: could not be set up").format(browser=name) for name in failed]
        if problem:
            lines.append(problem)
        if done:
            lines.append(
                _("Next: restart each browser, then click the Local Password button in its toolbar. "
                  "If you do not see it, install the extension first (Get the extension).")
            )
        for line in lines:
            label = gtk.Label(label=line, xalign=0)
            label.set_line_wrap(True)
            label.set_max_width_chars(60)
            content.pack_start(label, False, False, 0)
        dialog.connect("response", lambda window, _response: window.destroy())
        dialog.show_all()

    def on_remove_browser_fill(self, *_args) -> None:
        self._note_activity()
        for browser in browser_setup.registered():
            try:
                browser_setup.unregister(browser)
            except OSError:
                pass
        self._refresh_browser_fill()

    def on_open_release_page(self, *_args) -> None:
        if self._latest_release is not None:
            webbrowser.open(self._latest_release.page_url)

    def _delete_diagnostics(self) -> bool:
        try:
            crash_log.clear(diagnostics_path())
        except OSError:
            self._sync_note(_("Could not delete the diagnostics file."))
            return False
        return True

    def _on_crash_diagnostics_toggled(self, button) -> None:
        enabled = bool(button.get_active())
        self.preferences = replace(self.preferences, crash_diagnostics=enabled)
        self._persist_preferences()
        if not enabled:
            self._delete_diagnostics()
        self._refresh_diagnostics()

    def _refresh_diagnostics(self) -> None:
        count = len(crash_log.read_records(diagnostics_path()))
        if not self.preferences.crash_diagnostics:
            text = _("Off. Nothing is recorded.")
        elif count:
            text = ngettext(
                "On. {count} error recorded on this computer.",
                "On. {count} errors recorded on this computer.",
                count,
            ).format(count=count)
        else:
            text = _("On. No errors recorded.")
        activity = len(activity_log.read(activity_path()))
        if self.preferences.activity_log:
            text += " " + ngettext(
                "Activity log on: {count} event.",
                "Activity log on: {count} events.",
                activity,
            ).format(count=activity)
        self.diagnostics_status.set_text(text)
        self.export_diagnostics_button.set_sensitive(count > 0 or activity > 0)

    def _on_activity_log_toggled(self, button) -> None:
        enabled = bool(button.get_active())
        self.preferences = replace(self.preferences, activity_log=enabled)
        self._persist_preferences()
        if not enabled:
            try:
                activity_log.clear(activity_path())
            except OSError:
                self._sync_note(_("Could not delete the activity log."))
        self._refresh_diagnostics()

    def _toolkit_version(self) -> str:
        gtk = self.gtk
        try:
            return f"GTK {gtk.get_major_version()}.{gtk.get_minor_version()}.{gtk.get_micro_version()}"
        except (AttributeError, TypeError):
            return ""

    def _log_activity(self, event: str, **counts: int) -> None:
        """Note what a sync, import or transfer did, as counts only, when the user turned the log on."""
        if not self.preferences.activity_log:
            return
        activity_log.note(activity_path(), event, **counts)
        if hasattr(self, "diagnostics_status"):
            self._refresh_diagnostics()

    def on_export_diagnostics(self, *_args) -> None:
        gtk = self.gtk
        records = crash_log.read_records(diagnostics_path())
        activity = activity_log.read(activity_path()) if self.preferences.activity_log else []
        if not records and not activity:
            self._refresh_diagnostics()
            return
        target = self._choose_path(
            _("Export diagnostics"),
            gtk.FileChooserAction.SAVE,
            _("Export"),
            current_name="local-password-diagnostics.json",
        )
        if target is None:
            return
        try:
            Path(target).write_text(
                crash_log.export_text(records, activity if self.preferences.activity_log else None),
                encoding="utf-8",
            )
        except OSError:
            self.diagnostics_status.set_text(_("Could not write that diagnostics file."))
            return
        self.diagnostics_status.set_text(
            ngettext(
                "Exported {count} record to {name}. Read it before you share it.",
                "Exported {count} records to {name}. Read it before you share it.",
                len(records) + len(activity),
            ).format(count=len(records) + len(activity), name=Path(target).name)
        )

    def on_change_passphrase(self, *_args) -> None:
        """Replace the vault passphrase and show a fresh recovery key once."""
        self._note_activity()
        if not vault_path().is_file():
            self._sync_note(_("Save a password first. There is no vault to re-lock yet."))
            return
        current = self._prompt_passphrase(
            confirm=False,
            message=_("Enter the current passphrase or recovery key."),
        )
        if current is None:
            return
        try:
            blob = read_vault_blob()
            old_material, items = open_vault_bytes(current, blob)
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not read the vault on this computer."))
            return
        opened_fingerprint = hashlib.sha256(blob).hexdigest()
        new_phrase = self._prompt_passphrase(
            confirm=True,
            message=_("Choose a new passphrase to lock the vault. It is not stored."),
        )
        if new_phrase is None:
            return
        recovery = new_recovery_key()
        if not self._confirm_recovery_key(recovery):
            self._sync_note(_("Passphrase not changed. Write down the recovery key to finish."))
            return
        try:
            material, _shown = change_vault_credentials(
                items,
                new_phrase,
                recovery_key=recovery,
                expect_fingerprint=opened_fingerprint,
            )
        except VaultChangedError:
            note = (
                _("The vault was changed by another Local Password window or another app while "
                "the new passphrase was chosen. The passphrase was not changed. Try again.")
            )
            if self.vault_key is not None:
                try:
                    self._reload_changed_vault()
                except VaultChangedError:
                    note += _(" The vault was locked; unlock it to load the latest version.")
            self._sync_note(note)
            return
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not rewrite the vault with the new passphrase."))
            return
        self._switch_vault_key(old_material, material)
        self.saved = items
        self.locked = False
        bio = desktop_biometrics.store()
        if bio is not None and bio.has_item() and not bio.save(new_phrase):
            bio.remove()
        self.revealed_names.clear()
        self._update_lock_button()
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        self._sync_note(self._passphrase_changed_note(blob, material))

    def _passphrase_changed_note(self, previous: bytes, material) -> str:
        """What a passphrase change did, and what the other devices need. [previous] is the old vault file."""
        if backups_sealed_like(previous) or not wifi_sync.drop_other_key_copies(material):
            parts = [
                _("Passphrase changed, but some encrypted copies that the old passphrase opens could not be "
                  "deleted. Delete them yourself in {folder}.").format(folder=vault_path().parent)
            ]
        else:
            parts = [
                _("Passphrase changed. The old passphrase and recovery key no longer open this vault, and the "
                  "backups and synced copies here that they opened were deleted. Backups of other vaults were kept.")
            ]
        if self._wifi_sync_on():
            parts.append(
                _("Your other devices sync again once they use the new passphrase: choose Send vault here and "
                  "Receive vault on each of them.")
            )
        elif self.folder_settings.folder:
            parts.append(
                _("In the sync folder, the old passphrase still opens each other device's file until that device "
                  "uses the new one. Remove the file of a device you no longer have with Manage devices.")
            )
        return " ".join(parts)

    def on_export_vault(self, *_args) -> None:
        note = self._export_vault()
        if note:
            self._sync_note(note)

    def _export_vault(self, parent=None) -> str:
        """Save a copy of the encrypted vault where the person chooses. Returns what happened, or ""."""
        try:
            blob = read_vault_blob()
        except ValueError as exc:
            return str(exc)
        except OSError:
            return _("Could not read the vault on this computer.")
        path = self._choose_path(
            _("Export vault"), self.gtk.FileChooserAction.SAVE, _("Export"), parent=parent,
            current_name="saved.vault",
        )
        if path is None:
            return ""
        try:
            write_private_export(path, blob)
        except OSError:
            return _("Could not write that export file.")
        self._note_copy_left_computer()
        return _("Exported the encrypted vault to {name}.").format(name=path.name)

    # Danger zone

    def _build_danger_zone(self, page) -> None:
        gtk = self.gtk
        zone = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        zone.get_style_context().add_class("settings-block")
        heading = gtk.Label(label=_("Danger zone"), xalign=0)
        heading.get_style_context().add_class("eyebrow")
        heading.get_style_context().add_class("danger")
        zone.pack_start(heading, False, False, 0)
        hint = gtk.Label(
            label=_("Uninstalling Local Password keeps your encrypted vault and its automatic backups on this "
                    "computer. Delete vault erases both, so you can start again or leave nothing behind. This "
                    "cannot be undone. Files you exported and copies in a sync folder stay."),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        zone.pack_start(hint, False, False, 0)
        self.delete_vault_button = gtk.Button(label=_("Delete vault"))
        self.delete_vault_button.get_style_context().add_class("destructive")
        self.delete_vault_button.set_halign(gtk.Align.START)
        self.delete_vault_button.connect("clicked", self.on_delete_vault)
        zone.pack_start(self.delete_vault_button, False, False, 0)
        page.pack_start(zone, False, False, 0)

    def on_delete_vault(self, *_args) -> None:
        """Danger zone: delete this computer's vault after a typed confirmation.

        It asks for no passphrase, so someone who has forgotten theirs can start again. The
        files belong to the person signed in to this computer, who could delete them anyway.
        """
        self._note_activity()
        if not vault_path().is_file() and not saved_passwords_path().is_file():
            self._show_notice(
                _("There is no vault to delete"), _("This computer has no Local Password vault yet.")
            )
            return
        if not self._confirm_delete_vault():
            return
        if self._delete_everything():
            self.show_section("saved")
            self._show_notice(
                _("The vault was deleted"),
                _("Its backups on this computer are gone too. Save a password to start a new vault, or "
                  "import one you exported in Settings."),
            )
        else:
            self._show_notice(
                _("The vault could not be deleted completely"),
                _("Another program may be using one of its files. Close other programs and try again."),
            )

    def _confirm_delete_vault(self) -> bool:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Delete vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        delete = dialog.add_button(_("Delete vault"), gtk.ResponseType.OK)
        delete.get_style_context().add_class("destructive")
        delete.set_sensitive(False)
        dialog.set_default_response(gtk.ResponseType.CANCEL)
        dialog.set_default_size(500, -1)
        content = dialog.get_content_area()
        content.set_spacing(10)
        for setter in (
            content.set_margin_top, content.set_margin_bottom, content.set_margin_start, content.set_margin_end,
        ):
            setter(18)

        def line(text: str, *classes: str):
            label = gtk.Label(label=text, xalign=0)
            label.set_line_wrap(True)
            label.set_max_width_chars(56)
            for name in classes:
                label.get_style_context().add_class(name)
            content.pack_start(label, False, False, 0)
            return label

        line(_("Delete this vault for good?"), "saved-name")
        line(_("Every login, passkey, note and recovery word in it is erased from this computer, with all "
               "its automatic backups. Nobody can bring them back, including us."), "danger")
        line(_("Before you go on, check that:"))
        line("•  " + _("you have exported a copy of the vault, if you may want these logins again"))
        line("•  " + _("you can reach the passphrase or the written recovery key for that copy: without one "
                      "of them it cannot be opened"))
        export = gtk.Button(label=_("Export a copy first"))
        export.get_style_context().add_class("secondary")
        export.set_halign(gtk.Align.START)
        content.pack_start(export, False, False, 0)
        exported = line("", "hint")
        exported.set_no_show_all(True)

        def on_export(*_args) -> None:
            note = self._export_vault(dialog)
            exported.set_text(note)
            exported.set_visible(bool(note))

        export.connect("clicked", on_export)
        export.set_sensitive(vault_path().is_file())
        line(_("Files you exported, copies in a sync folder and your other devices are not touched."), "hint")
        word = _("DELETE")
        caption = line(_("Type {word} to confirm").format(word=word))
        entry = gtk.Entry()
        label_control(caption, entry)
        entry.connect(
            "changed", lambda *_args: delete.set_sensitive(entry.get_text().strip().casefold() == word.casefold())
        )
        content.pack_start(entry, False, False, 0)
        self.delete_vault_entry, self.delete_vault_confirm = entry, delete
        dialog.show_all()
        entry.grab_focus()
        response = dialog.run()
        confirmed = response == gtk.ResponseType.OK and delete.get_sensitive()
        dialog.destroy()
        return confirmed

    def _delete_everything(self) -> bool:
        """Delete the vault and everything on this computer that belongs to it. False if a file stayed."""
        # A sync or a late "last used" save would write the vault back.
        self._stop_wifi_sync()
        self._stop_folder_sync()
        self._last_used_pending = False
        try:
            delete_vault()
            wifi_sync.clear_wifi_folder()
            clear_onboarding_done()
        except (OSError, ValueError):
            self._lock_saved()
            return False
        bio = desktop_biometrics.store()
        if bio is not None:
            bio.remove()
        if self._system_logins is not None:
            self._system_logins.clear()
            self._system_logins_sent = ""
        # A new vault here is a new device to the others: no folder, no device ID, no history.
        self._store_folder_settings(folder_sync.SyncSettings())
        self.folder_outcome = None
        for path in (diagnostics_path(), activity_path()):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        # Choices such as the theme and auto-lock stay; what they remember of the old vault goes.
        self.preferences = replace(
            self.preferences, last_copy="", setup_hidden=False, passphrase_unlocks=0, biometric_reminder_shown=False
        )
        self._persist_preferences()
        self._lock_saved()
        self.status.set_text(_("Generate a password. Name it, then save it."))
        self._show_folder_settings()
        self._folder_note("")
        self._refresh_diagnostics()
        if hasattr(self, "biometric_button"):
            self._show_biometric_state()
        return True

    def on_restore_backup(self, *_args) -> None:
        """Pick an automatic backup and import it through the verified import flow."""
        self._note_activity()
        folder = vault_backup_directory()
        if not list_vault_backups():
            self._sync_note(_("No automatic backups yet. One is kept each day you change the vault."))
            return
        self.on_import_vault(start_folder=folder, title=_("Restore backup"), offer_merge=False)

    def on_import_vault(
        self,
        *_args,
        start_folder: Path | None = None,
        title: str = _("Import vault"),
        offer_merge: bool = True,
    ) -> None:
        """Bring in a vault file only after it unlocks, backing up the current vault first.

        With a vault already here, Import merges by default and replacing is an
        explicit choice. Restore backup (``offer_merge=False``) replaces, since
        going back to an earlier copy is the point.
        """
        gtk = self.gtk
        self._note_activity()
        source = self._choose_path(title, gtk.FileChooserAction.OPEN, _("Continue"), folder=start_folder)
        if source is None:
            return
        try:
            blob = Path(source).read_bytes()
        except OSError:
            self._sync_note(_("Could not read that vault file."))
            return
        if not is_vault_blob(blob):
            self._sync_note(_("That file is not a Local Password vault. Nothing was replaced."))
            return
        message = (
            _("Enter the passphrase or recovery key for the vault you are importing. "
            "Nothing on this computer changes until it unlocks.")
        )
        while True:
            secret = self._prompt_passphrase(confirm=False, message=message)
            if secret is None:
                self._sync_note(_("Import cancelled. The vault on this computer was not changed."))
                return
            try:
                material, items = open_vault_bytes(secret, blob)
            except ValueError as exc:
                message = _("{exc} Try again, or cancel to keep the current vault.").format(exc=exc)
                continue
            break
        current = vault_path()
        backup: Path | None = None
        if current.exists() and offer_merge:
            choice = self._choose_import_action(len(items))
            if choice is None:
                self._sync_note(_("Import cancelled. The vault on this computer was not changed."))
                return
            if choice == IMPORT_MERGE:
                self._merge_imported(items)
                return
        if current.exists() and not offer_merge:
            count = len(items)
            confirm = gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=gtk.MessageType.WARNING,
                buttons=gtk.ButtonsType.OK_CANCEL,
                text=_("Replace the vault on this computer?"),
            )
            confirm.format_secondary_text(
                ngettext(
                    "The chosen vault unlocked and holds {count} entry. The current "
                    "vault is copied to Backups first, so you can restore it later.",
                    "The chosen vault unlocked and holds {count} entries. The current "
                    "vault is copied to Backups first, so you can restore it later.",
                    count,
                ).format(count=count)
            )
            answer = confirm.run()
            confirm.destroy()
            if answer != gtk.ResponseType.OK:
                self._sync_note(_("Import cancelled. The vault on this computer was not changed."))
                return
        if current.exists():
            try:
                backup = backup_vault_file(current, reason="before-import")
            except (OSError, ValueError):
                self._sync_note(_("Could not back up the current vault, so nothing was replaced."))
                return
        try:
            store_vault_blob(blob)
        except (OSError, ValueError) as exc:
            self._sync_note(str(exc) if isinstance(exc, ValueError) else _("Could not import that vault."))
            return
        self._forget_folder_base()
        self.removed_entry = None
        self.undo_remove_button.hide()
        self.revealed_names.clear()
        self.breach_counts.clear()
        kept = _(" The previous vault was saved as {name}.").format(name=backup.name) if backup is not None else ""
        if not material.recovery_wrap:
            self._prepare_saved()
            self.show_section("saved")
            self._sync_note(_("Vault imported. Unlock it to add a recovery key.") + kept)
            return
        self.vault_key = material
        self.saved = items
        self.locked = False
        self.showing_saved = False
        self._update_lock_button()
        self.show_section("saved")
        self._refresh_saved_rows()
        self._sync_note(_("Vault imported and unlocked.") + kept)

    def _csv_export_help(self, expanded: bool = False):
        gtk = self.gtk
        expander = gtk.Expander(label=_("How to export from another password manager"))
        expander.set_expanded(expanded)
        body = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        body.set_margin_top(6)
        from gi.repository import GLib

        for manager, steps, url in CSV_EXPORT_STEPS:
            # The name links to the maker's own export help; it opens only when clicked.
            # Only the tag is added here: the name is a brand and the steps are already translated.
            markup = (
                f'<a href="{GLib.markup_escape_text(url)}">{GLib.markup_escape_text(manager)}</a>: '
                f"{GLib.markup_escape_text(steps)}"
            )
            line = gtk.Label(xalign=0)
            line.set_markup(markup)
            line.set_line_wrap(True)
            line.set_tooltip_text(_("Opens {manager}'s export help in your browser").format(manager=manager))
            line.connect("activate-link", self._open_help_link)
            body.pack_start(line, False, False, 0)
        note = gtk.Label(label=CSV_EXPORT_NOTE, xalign=0)
        note.set_line_wrap(True)
        note.get_style_context().add_class("hint")
        body.pack_start(note, False, False, 0)
        expander.add(body)
        return expander

    def _open_help_link(self, _label, target: str) -> bool:
        webbrowser.open(target)
        return True

    def _choose_import_action(self, incoming_count: int) -> str | None:
        """Merge is the default. Replace is an explicit button. None means cancel."""
        gtk = self.gtk
        here = len(self.saved) if self.vault_key is not None else None
        dialog = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.QUESTION,
            buttons=gtk.ButtonsType.NONE,
            text=_("Add the imported passwords to this vault?"),
        )
        summary = ngettext(
            "The chosen vault unlocked and holds {count} entry.",
            "The chosen vault unlocked and holds {count} entries.",
            incoming_count,
        ).format(count=incoming_count)
        if here is not None:
            summary += " " + ngettext(
                "This vault holds {count} entry.",
                "This vault holds {count} entries.",
                here,
            ).format(count=here)
        dialog.format_secondary_text(
            summary
            + "\n\n"
            + _("Merge keeps everything. If a name has a different password or username, the imported one is kept beside it.")
            + "\n\n"
            + _("Replace makes the imported file this computer's vault, with its passphrase.")
            + "\n\n"
            + _("Either way, the current vault is copied to Backups first.")
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Replace this vault"), IMPORT_REPLACE_RESPONSE)
        dialog.add_button(_("Merge"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        response = dialog.run()
        dialog.destroy()
        if response == gtk.ResponseType.OK:
            return IMPORT_MERGE
        if response == IMPORT_REPLACE_RESPONSE:
            return IMPORT_REPLACE
        return None

    def _merge_imported(self, incoming: list[SavedPassword]) -> None:
        """Merge imported entries into this computer's vault after backing it up."""
        if not self._ensure_vault_key(
            _(
                "Now enter the passphrase or recovery key for the vault on this computer, "
                "so the imported passwords can be added to it."
            )
        ):
            self._sync_note(_("Unlock this computer's vault to merge. Nothing was changed."))
            return
        merged, report = merge_with_report(self.saved, incoming, conflict_suffix=" (imported)")
        splits = len(report.renamed)
        try:
            backup = backup_vault_file(vault_path(), reason="before-import")
        except (OSError, ValueError):
            self._sync_note(_("Could not back up the current vault, so nothing was merged."))
            return
        try:
            self._commit_vault(merged)
        except VaultChangedError as exc:
            self._sync_note(_("{problem} Nothing was merged.").format(problem=exc))
            return
        except (OSError, ValueError):
            self._sync_note(_("Could not save the merged vault. The vault on this computer was not changed."))
            return
        self.saved = merged
        self.locked = False
        self.removed_entry = None
        self.undo_remove_button.hide()
        self.revealed_names.clear()
        self._update_lock_button()
        self.show_section("saved")
        self._refresh_saved_rows()
        added = report.added
        if splits:
            note = ngettext(
                "Merged {added} new entry ({splits} kept beside an existing name with a different password or username).",
                "Merged {added} new entries ({splits} kept beside an existing name with a different password or username).",
                added,
            ).format(added=added, splits=splits)
        else:
            note = ngettext(
                "Merged {added} new entry.", "Merged {added} new entries.", added
            ).format(added=added)
        self._log_activity("import_vault", added=added, matched=report.matched, renamed=splits)
        extra, details = import_details(report)
        if extra:
            note += " " + extra
        if backup is not None:
            note += " " + _("The previous vault was saved as {name}.").format(name=backup.name)
        self._show_import_report(_("Import vault"), note, details)
        self._sync_note(note)

    def on_import_csv(self, *_args) -> None:
        gtk = self.gtk
        # The system's own file window has no room for the export help; it sits next to
        # every Import passwords button instead.
        source = self._choose_path(
            _("Import CSV"),
            gtk.FileChooserAction.OPEN,
            _("Import"),
            filter_name=_("CSV files"),
            patterns=("*.csv", "*.txt"),
        )
        if source is None:
            return
        try:
            text = Path(source).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            # Guessing another encoding could change a password without anyone noticing.
            self._sync_note(_("That CSV file is not UTF-8 text. Export it again as UTF-8."))
            return
        except OSError:
            self._sync_note(_("Could not read that CSV file."))
            return
        try:
            parsed = read_password_csv(text)
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        incoming = parsed.items
        if self.vault_key is None and not self._ensure_vault_key():
            self._sync_note(_("Nothing was imported. Unlock or create the vault to import a CSV."))
            return
        try:
            updated, report = merge_with_report(self.saved, incoming, conflict_suffix=" (imported)")
            splits = len(report.renamed) + len(parsed.renamed)
            self._backup_before("before-csv-import")
            self._commit_vault(updated)
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not save the imported passwords."))
            return
        self.saved = updated
        self.locked = False
        added = report.added
        self._refresh_saved_rows()
        self._refresh_dashboard()
        self.show_section("saved")
        if splits:
            note = ngettext(
                "Imported {added} new entry ({splits} renamed to avoid clashes).",
                "Imported {added} new entries ({splits} renamed to avoid clashes).",
                added,
            ).format(added=added, splits=splits)
        else:
            note = ngettext(
                "Imported {added} new entry from the CSV.", "Imported {added} new entries from the CSV.", added
            ).format(added=added)
        self._log_activity(
            "import_csv", added=added, matched=report.matched, renamed=splits, skipped=len(parsed.skipped)
        )
        extra, details = import_details(report, parsed.skipped, parsed.renamed)
        if extra:
            note += " " + extra
        self._sync_note(note)
        self.manager_message.set_text(note)
        self.manager_message.show()
        self._show_import_report(_("Import passwords"), note, details)

    def _show_import_report(self, title: str, summary: str, details: list[str]):
        """List renamed entries and skipped rows. Nothing to list means no window."""
        if not details:
            return None
        gtk = self.gtk
        dialog = gtk.Dialog(title=title, transient_for=self.window, modal=False, destroy_with_parent=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Close"), gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        label = gtk.Label(label=summary, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(60)
        content.pack_start(label, False, False, 0)
        view = gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text("\n".join(details))
        set_accessible_name(view, _("Renamed entries and skipped rows"))
        scroller = gtk.ScrolledWindow()
        scroller.set_min_content_height(160)
        scroller.set_max_content_height(320)
        scroller.set_propagate_natural_height(True)
        scroller.add(view)
        content.pack_start(scroller, True, True, 0)
        dialog.connect("response", lambda widget, _response: widget.destroy())
        dialog.connect("destroy", lambda widget: self._forget_import_report(widget))
        self._close_import_report()
        self._import_report = dialog
        dialog.show_all()
        return dialog

    def _forget_import_report(self, dialog) -> None:
        if self._import_report is dialog:
            self._import_report = None

    def _close_import_report(self) -> None:
        """The report names entries, so it goes when the vault locks."""
        dialog = self._import_report
        self._import_report = None
        if dialog is not None:
            dialog.destroy()

    def on_export_csv(self, *_args) -> None:
        gtk = self.gtk
        if self.vault_key is None:
            if not self._ensure_vault_key():
                self._sync_note(_("Unlock the vault before exporting a CSV."))
                return
        if not self.saved:
            self._sync_note(_("There are no logins to export."))
            return
        confirm = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.WARNING,
            buttons=gtk.ButtonsType.OK_CANCEL,
            text=_("Export passwords as plaintext CSV?"),
        )
        confirm.format_secondary_text(
            _("The CSV file is not encrypted. Anyone who can open that file can read every password. "
            "Delete it when you are done moving the entries.")
        )
        safe_check = gtk.CheckButton.new_with_label(_("Safe to open in a spreadsheet"))
        safe_note = gtk.Label(
            label=_("Puts ' before any cell that starts with = + - or @, so Excel or LibreOffice shows it instead of "
            "running it as a formula. Leave this off when importing into another password manager.")
        )
        safe_note.set_line_wrap(True)
        safe_note.set_max_width_chars(60)
        safe_note.set_xalign(0)
        safe_note.get_style_context().add_class("dim-label")
        message_area = confirm.get_message_area()
        message_area.pack_start(safe_check, False, False, 0)
        message_area.pack_start(safe_note, False, False, 0)
        safe_check.show()
        safe_note.show()
        answer = confirm.run()
        spreadsheet_safe = safe_check.get_active()
        confirm.destroy()
        if answer != gtk.ResponseType.OK:
            return
        chosen = self._choose_path(
            _("Export CSV"),
            gtk.FileChooserAction.SAVE,
            _("Export"),
            current_name="local-password.csv",
            filter_name=_("CSV files"),
            patterns=("*.csv",),
        )
        if chosen is None:
            return
        path = chosen
        if path.suffix.lower() != ".csv":
            path = path.with_suffix(".csv")
        try:
            text = format_password_csv(self.saved, spreadsheet_safe=spreadsheet_safe)
            write_private_export(path, text.encode("utf-8"))
        except ValueError as exc:
            self._sync_note(str(exc))
            return
        except OSError:
            self._sync_note(_("Could not write that CSV file."))
            return
        note = ngettext(
            "Exported {saved} entry to {name}.", "Exported {saved} entries to {name}.", len(self.saved)
        ).format(saved=len(self.saved), name=path.name)
        self._sync_note(note)

    # Moving logins to and from other password managers on this Mac (app_transfer, macOS 26).

    def listen_for_app_transfers(self) -> None:
        """Take the logins other password managers send here, and the set-up links websites open.

        Both also when macOS opened the app for it.
        """
        from gi.repository import GLib

        def opened(link: str) -> None:
            if setup_links.is_setup_link(link):
                GLib.idle_add(self.open_code_link, link)

        if self._app_transfer is not None:
            self._app_transfer.listen(
                lambda token: GLib.idle_add(self._note_app_token, token), self._quit_for_system, opened
            )
        elif sys.platform == "darwin" and getattr(sys, "frozen", False):
            setup_links.listen_on_mac(opened, self._quit_for_system)

    def _quit_for_system(self) -> None:
        """macOS is about to end the app: do what closing the window does, now."""
        self.stop_browser_bridge()
        self.window.destroy()

    def _note_app_token(self, token: str) -> bool:
        self._app_token = token
        self.window.present()
        if not self._app_token_source:
            self._receive_from_app()
        return False

    def _window_is_asking(self) -> bool:
        """Whether another question is open: a dialog, a file window, or Touch ID."""
        return bool(self._native_choosers or self._open_modal_windows()) or not self.window.get_sensitive()

    def _receive_from_app(self) -> bool:
        """Fetch what another app sent, once the vault is open. Waits for an open question to be answered."""
        from gi.repository import GLib

        self._app_token_source = 0
        if self._window_is_asking():
            self._app_token_source = GLib.timeout_add(400, self._receive_from_app)
            return False
        token, self._app_token = self._app_token, ""
        if not token or self._app_transfer is None:
            return False
        self._note_activity()
        self.show_section("saved")
        if not self._open_for_app_import():
            return False
        self._sync_note(_("Getting the logins from the other app…"))
        self._app_transfer.receive(token, lambda code, text: GLib.idle_add(self._finish_app_import, code, text))
        return False

    def _open_for_app_import(self) -> bool:
        if self.vault_key is None and not self._ensure_vault_key(
            _("Another app is sending its logins here. Enter the passphrase or the recovery key to add them to your vault.")
        ):
            self._sync_note(_("Nothing was added. Unlock or create the vault, then send the logins from the other app again."))
            return False
        return True

    def _finish_app_import(self, code: int, text: str) -> bool:
        from gi.repository import GLib

        if self._window_is_asking():  # An open Edit window still works on the vault as it was.
            GLib.timeout_add(400, self._finish_app_import, code, text)
            return False
        self.show_section("saved")
        if code != app_transfer.DONE:
            self._sync_note(_("The logins from the other app could not be added. Try sending them again."))
            return False
        try:
            parsed = credential_exchange.read_exchange(text)
        except ValueError as exc:
            self._sync_note(str(exc))
            return False
        left_out = self._app_import_lines(parsed)
        if not parsed.items:
            note = _("That app sent nothing Local Password can keep.")
            self._sync_note(note)
            self._show_import_report(_("Logins from another app"), note, left_out)
            return False
        # It may have locked while the other app was handing them over.
        if not self._open_for_app_import():
            return False
        try:
            updated, report = merge_with_report(self.saved, parsed.items, conflict_suffix=" (imported)")
            self._backup_before("before-app-import")
            self._commit_vault(updated)
        except ValueError as exc:
            self._sync_note(str(exc))
            return False
        except OSError:
            self._sync_note(_("Could not save the imported passwords."))
            return False
        self.saved = updated
        self.locked = False
        self._refresh_saved_rows()
        self._refresh_dashboard()
        self._update_lock_button()
        self._log_activity(
            "import_app", added=report.added, matched=report.matched,
            renamed=len(report.renamed) + len(parsed.renamed), skipped=len(parsed.skipped),
        )
        note = ngettext(
            "Imported {added} new entry from the other app.", "Imported {added} new entries from the other app.",
            report.added,
        ).format(added=report.added)
        extra, details = import_details(report, renamed_in_file=parsed.renamed)
        if extra:
            note += " " + extra
        self._sync_note(note)
        self._show_import_report(_("Logins from another app"), note, details + left_out)
        return False

    def _app_import_lines(self, parsed: credential_exchange.ExchangeImport) -> list[str]:
        """What an import from another app left out, and why: the same lines as on Android."""
        lines = []
        for item in parsed.skipped:
            title = item.title or _("(no name)")
            if item.reason == credential_exchange.SKIP_NO_PASSWORD:
                lines.append(_("“{title}”: no password or passkey.").format(title=title))
            elif item.reason == credential_exchange.SKIP_MULTILINE_PASSWORD:
                lines.append(_("“{title}”: the password has a line break.").format(title=title))
            elif item.reason == credential_exchange.SKIP_NOTHING_TO_KEEP:
                lines.append(_(
                    "“{title}”: nothing Local Password keeps (only cards, addresses or other kinds)."
                ).format(title=title))
            else:
                lines.append(f"“{title}”: {item.detail}")
        if parsed.not_kept:
            kinds = ", ".join(f"{kind} ({count})" for kind, count in parsed.not_kept)
            lines.append(_(
                "Local Password keeps logins, passwords, passkeys, two-step codes and notes. Not brought over: {kinds}."
            ).format(kinds=kinds))
        return lines

    def on_send_to_app(self, *_args) -> None:
        """Send every login and passkey to the password manager chosen in macOS's own list."""
        from gi.repository import GLib

        if self._app_transfer is None:
            return
        if self.vault_key is None and not self._ensure_vault_key():
            self._app_transfer_note(_("Unlock the vault before sending your logins."))
            return
        if not self.saved:
            self._app_transfer_note(_("There are no logins to send."))
            return
        gtk = self.gtk
        confirm = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.WARNING,
            buttons=gtk.ButtonsType.NONE,
            text=_("Send every login and passkey to another app?"),
        )
        confirm.format_secondary_text(
            _("The app you choose gets everything in this vault: passwords, passkeys, two-step code keys, notes and "
              "recovery words. It goes straight to that app on this Mac, never online. Only send them to an app you trust.")
        )
        confirm.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        confirm.add_button(_("Choose the app"), gtk.ResponseType.OK)
        confirm.set_default_response(gtk.ResponseType.CANCEL)
        answer = confirm.run()
        confirm.destroy()
        if answer != gtk.ResponseType.OK:
            return
        self._app_transfer_note("")
        self.send_app_button.set_sensitive(False)
        self._app_transfer.choose(
            _("send your logins to another app"),
            lambda code, _text: GLib.idle_add(self._send_to_chosen_app, code),
        )

    def _send_to_chosen_app(self, code: int) -> bool:
        from gi.repository import GLib

        if code != app_transfer.DONE:
            self._app_send_failed(code)
            return False
        self._note_activity()
        if self.vault_key is None:
            self._app_transfer.forget()
            self.send_app_button.set_sensitive(True)
            self._app_transfer_note(_("The vault locked first, so nothing was sent. Unlock it and try again."))
            return False
        count = len(self.saved)
        self._app_transfer.send(
            credential_exchange.export_header(self.saved, os.urandom(16)),
            lambda code, _text: GLib.idle_add(self._finish_app_send, code, count),
        )
        return False

    def _finish_app_send(self, code: int, count: int) -> bool:
        if code != app_transfer.DONE:
            self._app_send_failed(code)
            return False
        self.send_app_button.set_sensitive(True)
        self._log_activity("export_app", entries=count)
        self._app_transfer_note(ngettext(
            "Sent {count} login to the other app.", "Sent {count} logins to the other app.", count
        ).format(count=count))
        return False

    def _app_send_failed(self, code: int) -> None:
        self.send_app_button.set_sensitive(True)
        if code != app_transfer.CANCELLED:
            self._app_transfer_note(_(
                "The logins could not be sent. Check that another password manager on this Mac can receive them, "
                "and that this Mac has a password, then try again."
            ))

    def _app_transfer_note(self, text: str) -> None:
        self.app_transfer_status.set_text(text)
        self.app_transfer_status.set_visible(bool(text))

    def _build_app_transfer(self, box) -> None:
        gtk = self.gtk
        hint = gtk.Label(
            label=_(
                "Send to another app moves your logins and passkeys straight to another password manager on this "
                "Mac. To bring logins here, export them in the other app, for example Apple Passwords, and choose "
                "Local Password. Nothing goes online."
            ),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        box.pack_start(
            self._learn_more(_("Move logins and passkeys to or from another app on this Mac, with no file."), hint),
            False, False, 0,
        )
        self.send_app_button = gtk.Button(label=_("Send to another app"))
        self.send_app_button.get_style_context().add_class("secondary")
        self.send_app_button.set_halign(gtk.Align.START)
        self.send_app_button.connect("clicked", self.on_send_to_app)
        box.pack_start(self.send_app_button, False, False, 0)
        self.app_transfer_status = gtk.Label(label="", xalign=0)
        self.app_transfer_status.set_line_wrap(True)
        self.app_transfer_status.get_style_context().add_class("hint")
        self.app_transfer_status.set_no_show_all(True)
        box.pack_start(self.app_transfer_status, False, False, 0)

    def _build_settings(self, page) -> None:
        gtk = self.gtk
        appearance = gtk.Label(label=_("Appearance"), xalign=0)
        appearance.get_style_context().add_class("eyebrow")
        page.pack_start(appearance, False, False, 0)
        theme_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.theme_buttons: dict[str, object] = {}
        for mode, label in (
            (THEME_LIGHT, _("Light")),
            (THEME_DARK, _("Dark")),
            (THEME_SYSTEM, _("System")),
        ):
            button = gtk.Button(label=label)
            button.get_style_context().add_class("mode")
            button.connect("clicked", lambda *_args, chosen=mode: self.set_theme_mode(chosen))
            theme_row.pack_start(button, False, False, 0)
            self.theme_buttons[mode] = button
        # Keep a dark_button alias for older tests that flip Dark.
        self.dark_button = self.theme_buttons[THEME_DARK]
        page.pack_start(theme_row, False, False, 0)
        self._style_theme_buttons()

        security = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        security.get_style_context().add_class("settings-block")
        security_label = gtk.Label(label=_("Security"), xalign=0)
        security_label.get_style_context().add_class("eyebrow")
        security.pack_start(security_label, False, False, 0)
        security_hint = gtk.Label(
            label=_("Clipboard clear is best-effort. Optional breach checks are in Vault."),
            xalign=0,
        )
        security_hint.set_line_wrap(True)
        security_hint.get_style_context().add_class("hint")
        security.pack_start(security_hint, False, False, 0)

        clear_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        clear_caption = gtk.Label(label=_("Clear clipboard"), xalign=0)
        clear_caption.set_hexpand(True)
        clear_row.pack_start(clear_caption, True, True, 0)
        self.clipboard_clear_combo = gtk.ComboBoxText()
        for seconds, label in CLIPBOARD_CLEAR_OPTIONS:
            self.clipboard_clear_combo.append(str(seconds), label)
        self.clipboard_clear_combo.set_active_id(str(self.preferences.clipboard_clear_seconds))
        self.clipboard_clear_combo.connect("changed", self._on_clipboard_clear_changed)
        label_control(clear_caption, self.clipboard_clear_combo)
        clear_row.pack_start(self.clipboard_clear_combo, False, False, 0)
        security.pack_start(clear_row, False, False, 0)

        lock_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        lock_caption = gtk.Label(label=_("Auto-lock"), xalign=0)
        lock_caption.set_hexpand(True)
        lock_row.pack_start(lock_caption, True, True, 0)
        self.auto_lock_combo = gtk.ComboBoxText()
        for seconds, label in AUTO_LOCK_OPTIONS:
            self.auto_lock_combo.append(str(seconds), label)
        self.auto_lock_combo.set_active_id(str(self.preferences.auto_lock_seconds))
        self.auto_lock_combo.connect("changed", self._on_auto_lock_changed)
        label_control(lock_caption, self.auto_lock_combo)
        lock_row.pack_start(self.auto_lock_combo, False, False, 0)
        security.pack_start(lock_row, False, False, 0)

        self.confirm_reveal_button = self._switch_row(
            security, _("Confirm before reveal"), self.preferences.confirm_before_reveal
        )
        self.confirm_reveal_button.connect("notify::active", lambda button, _: self._on_confirm_reveal_toggled(button))

        self.lock_on_open_button = self._switch_row(
            security, _("Ask to unlock when the app opens"), self.preferences.lock_on_open
        )
        self.lock_on_open_button.connect("notify::active", lambda button, _: self._on_lock_on_open_toggled(button))

        bio = desktop_biometrics.store()
        if bio is not None:
            self.biometric_button = self._switch_row(
                security,
                _("Unlock with your fingerprint") if isinstance(bio, desktop_biometrics.LinuxFingerprint)
                else _("Unlock with {name}").format(name=bio.name),
                bio.has_item(),
            )
            self.biometric_button.connect("notify::active", lambda button, _: self._on_biometric_toggled(button))
            if sys.platform == "win32":
                hint_text = _("The passphrase is saved on this computer, locked with a key that only "
                              "{name} can use: your face, fingerprint or {name} PIN. Resetting {name} "
                              "turns it off.").format(name=bio.name)
            elif isinstance(bio, desktop_biometrics.LinuxFingerprint):
                hint_text = _("Type the passphrase once after the app starts. From then on your fingerprint "
                              "opens the vault when it locks. Until you quit, the passphrase stays in this "
                              "computer's memory, so a locked vault is a little less protected.")
            else:
                hint_text = _("Your Mac keeps the passphrase in its keychain, released only after a {name} "
                              "match. Adding a new fingerprint turns it off.").format(name=bio.name)
            hint = gtk.Label(label=hint_text, xalign=0)
            hint.set_line_wrap(True)
            hint.get_style_context().add_class("hint")
            security.pack_start(hint, False, False, 0)

        self.lock_on_sleep_button = self._switch_row(
            security, _("Lock when the computer sleeps or the screen locks"), self.preferences.lock_on_sleep
        )
        self.lock_on_sleep_button.connect("notify::active", lambda button, _: self._on_lock_on_sleep_toggled(button))


        self.change_passphrase_button = gtk.Button(label=_("Change passphrase"))
        self.change_passphrase_button.get_style_context().add_class("secondary")
        self.change_passphrase_button.set_halign(gtk.Align.START)
        self.change_passphrase_button.connect("clicked", self.on_change_passphrase)
        security.pack_start(self.change_passphrase_button, False, False, 0)
        page.pack_start(security, False, False, 0)

        files = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        files.get_style_context().add_class("settings-block")
        files_label = gtk.Label(label=_("Vault file"), xalign=0)
        files_label.get_style_context().add_class("eyebrow")
        files.pack_start(files_label, False, False, 0)
        files_hint = gtk.Label(
            label=_("Vault exports stay encrypted. CSV export is plaintext — keep it private."),
            xalign=0,
        )
        files_hint.set_line_wrap(True)
        files_hint.get_style_context().add_class("hint")
        files.pack_start(files_hint, False, False, 0)
        file_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.export_button = gtk.Button(label=_("Export vault"))
        self.import_button = gtk.Button(label=_("Import vault"))
        for button in (self.export_button, self.import_button):
            button.get_style_context().add_class("secondary")
            file_row.pack_start(button, True, True, 0)
        self.export_button.connect("clicked", self.on_export_vault)
        self.import_button.connect("clicked", self.on_import_vault)
        files.pack_start(file_row, False, False, 0)
        backup_hint = gtk.Label(
            label=(
                _(
                    "An encrypted backup is kept each day you change the vault (last "
                    "{MAX_VAULT_BACKUPS}), and before each import, merge, or CSV import "
                    "(also the last {MAX_VAULT_BACKUPS})."
                ).format(MAX_VAULT_BACKUPS=MAX_VAULT_BACKUPS)
            ),
            xalign=0,
        )
        backup_hint.set_line_wrap(True)
        backup_hint.get_style_context().add_class("hint")
        files.pack_start(backup_hint, False, False, 0)
        self.restore_backup_button = gtk.Button(label=_("Restore backup"))
        self.restore_backup_button.get_style_context().add_class("secondary")
        self.restore_backup_button.set_halign(gtk.Align.START)
        self.restore_backup_button.connect("clicked", self.on_restore_backup)
        files.pack_start(self.restore_backup_button, False, False, 0)
        csv_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.import_csv_button = gtk.Button(label=_("Import CSV"))
        self.export_csv_button = gtk.Button(label=_("Export CSV"))
        for button in (self.import_csv_button, self.export_csv_button):
            button.get_style_context().add_class("secondary")
            csv_row.pack_start(button, True, True, 0)
        self.import_csv_button.connect("clicked", self.on_import_csv)
        self.export_csv_button.connect("clicked", self.on_export_csv)
        files.pack_start(csv_row, False, False, 0)
        files.pack_start(self._csv_export_help(), False, False, 0)
        if self._app_transfer is not None:
            self._build_app_transfer(files)
        page.pack_start(files, False, False, 0)

        transfer = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        transfer.get_style_context().add_class("settings-block")
        transfer_label = gtk.Label(label=_("Vault transfer"), xalign=0)
        transfer_label.get_style_context().add_class("eyebrow")
        transfer.pack_start(transfer_label, False, False, 0)
        sync_hint = gtk.Label(
            label=_("Moves the encrypted vault on the same Wi-Fi. The passphrase stays here."),
            xalign=0,
        )
        sync_hint.set_line_wrap(True)
        sync_hint.get_style_context().add_class("hint")
        transfer.pack_start(sync_hint, False, False, 0)
        sync_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.send_button = gtk.Button(label=_("Send vault"))
        self.receive_button = gtk.Button(label=_("Receive vault"))
        for button in (self.send_button, self.receive_button):
            button.get_style_context().add_class("secondary")
            sync_row.pack_start(button, True, True, 0)
        self.send_button.connect("clicked", self.on_send_vault)
        self.receive_button.connect("clicked", self.on_receive_vault)
        transfer.pack_start(sync_row, False, False, 0)
        self.sync_status = gtk.Label(label="", xalign=0)
        self.sync_status.set_line_wrap(True)
        self.sync_status.get_style_context().add_class("hint")
        transfer.pack_start(self.sync_status, False, False, 0)
        page.pack_start(transfer, False, False, 0)

        wifi = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        wifi.get_style_context().add_class("settings-block")
        wifi_label = gtk.Label(label=_("Sync over Wi-Fi"), xalign=0)
        wifi_label.get_style_context().add_class("eyebrow")
        wifi.pack_start(wifi_label, False, False, 0)
        wifi_hint = gtk.Label(
            label=_(
                "Keeps this vault in step with your other devices on the same Wi-Fi while Local Password "
                "is open and unlocked. Only devices with this vault can connect. Nothing goes through "
                "the internet. Turn it on on each device."
            ),
            xalign=0,
        )
        wifi_hint.set_line_wrap(True)
        wifi_hint.get_style_context().add_class("hint")
        wifi.pack_start(self._learn_more(_("Keeps your devices in step on the same Wi-Fi. Nothing goes through the internet."), wifi_hint), False, False, 0)
        self.wifi_sync_button = self._switch_row(wifi, _("Sync over Wi-Fi"), self._wifi_sync_on())
        self.wifi_sync_button.connect("notify::active", lambda button, _: self.on_wifi_sync_toggled(button))
        self.wifi_status = gtk.Label(label="", xalign=0)
        self.wifi_status.set_line_wrap(True)
        self.wifi_status.get_style_context().add_class("hint")
        wifi.pack_start(self.wifi_status, False, False, 0)
        self.add_device_button = gtk.Button(label=_("Add a device"))
        self.add_device_button.get_style_context().add_class("secondary")
        self.add_device_button.set_halign(gtk.Align.START)
        self.add_device_button.set_tooltip_text(
            _("Give a new phone or computer this vault over Wi-Fi with a 6-digit code. Sync over Wi-Fi then keeps them in step.")
        )
        self.add_device_button.connect("clicked", self.on_add_device)
        wifi.pack_start(self.add_device_button, False, False, 0)
        page.pack_start(wifi, False, False, 0)

        folder = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        folder.get_style_context().add_class("settings-block")
        folder_label = gtk.Label(label=_("Sync folder"), xalign=0)
        folder_label.get_style_context().add_class("eyebrow")
        folder.pack_start(folder_label, False, False, 0)
        folder_hint = gtk.Label(
            label=_(
                "Keeps your devices in step through a folder that Syncthing, Dropbox, iCloud Drive, "
                "or a similar app shares. Each device writes its own encrypted file there. "
                "The passphrase never leaves this computer."
            ),
            xalign=0,
        )
        folder_hint.set_line_wrap(True)
        folder_hint.get_style_context().add_class("hint")
        folder.pack_start(self._learn_more(_("Keeps your devices in step through a folder another app shares. Each file is encrypted."), folder_hint), False, False, 0)
        self.folder_path_label = gtk.Label(label="", xalign=0)
        self.folder_path_label.set_line_wrap(True)
        self.folder_path_label.set_selectable(True)
        folder.pack_start(self.folder_path_label, False, False, 0)
        folder_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.choose_folder_button = gtk.Button(label=_("Choose sync folder"))
        self.sync_now_button = gtk.Button(label=_("Sync now"))
        self.stop_folder_button = gtk.Button(label=_("Turn off sync"))
        self.manage_devices_button = gtk.Button(label=_("Manage devices"))
        self.manage_devices_button.set_tooltip_text(
            _("See the devices this vault syncs with, and remove ones you no longer use.")
        )
        for button in (self.choose_folder_button, self.sync_now_button, self.stop_folder_button, self.manage_devices_button):
            button.get_style_context().add_class("secondary")
            child = button.get_child()
            if child is not None:
                child.set_ellipsize(3)  # Pango.EllipsizeMode.END: only a very narrow window shortens labels.
            if not button.get_tooltip_text():
                button.set_tooltip_text(button.get_label())
            folder_row.pack_start(button, True, True, 0)
        self.manage_devices_button.connect("clicked", self.on_manage_devices)
        self.choose_folder_button.connect("clicked", self.on_choose_sync_folder)
        self.sync_now_button.connect("clicked", self.on_sync_now)
        self.stop_folder_button.connect("clicked", self.on_turn_off_folder_sync)
        folder.pack_start(folder_row, False, False, 0)
        self.join_device_button = gtk.Button(label=_("Use the other device's passphrase"))
        self.join_device_button.get_style_context().add_class("secondary")
        self.join_device_button.set_halign(gtk.Align.START)
        self.join_device_button.set_no_show_all(True)
        self.join_device_button.connect("clicked", self.on_join_other_device)
        folder.pack_start(self.join_device_button, False, False, 0)
        self.folder_status = gtk.Label(label="", xalign=0)
        self.folder_status.set_line_wrap(True)
        self.folder_status.get_style_context().add_class("hint")
        folder.pack_start(self.folder_status, False, False, 0)
        page.pack_start(folder, False, False, 0)

        browser = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        browser.get_style_context().add_class("settings-block")
        browser_label = gtk.Label(label=_("Browser fill"), xalign=0)
        browser_label.get_style_context().add_class("eyebrow")
        browser.pack_start(browser_label, False, False, 0)
        browser_hint = gtk.Label(
            label=_(
                "Fill logins in Chrome, Brave, Edge or Firefox with the Local Password extension. "
                "Set up lets those browsers start this app's browser helper: it adds one small entry for "
                "each browser, without any password in it. Nothing is sent anywhere. Before you uninstall "
                "Local Password, choose Remove here: uninstalling leaves those entries behind."
            ),
            xalign=0,
        )
        browser_hint.set_line_wrap(True)
        browser_hint.get_style_context().add_class("hint")
        browser.pack_start(self._learn_more(_("Fill logins in Chrome, Brave, Edge or Firefox with the extension. Nothing is sent anywhere."), browser_hint), False, False, 0)
        if sys.platform == "darwin":
            system_hint = gtk.Label(
                label=_(
                    "On a Mac, Safari and other apps can use your passkeys and logins too. macOS asks you "
                    "once to allow it (macOS 14 or later). Keep this app open; you approve each request here."
                ),
                xalign=0,
            )
            system_hint.set_line_wrap(True)
            system_hint.get_style_context().add_class("hint")
            browser.pack_start(system_hint, False, False, 0)
            self.system_autofill_label = gtk.Label(label="", xalign=0)
            self.system_autofill_label.set_line_wrap(True)
            self.system_autofill_label.set_no_show_all(True)
            browser.pack_start(self.system_autofill_label, False, False, 0)
            self.system_autofill_button = gtk.Button(label=_("Turn on in Safari and other apps"))
            self.system_autofill_button.get_style_context().add_class("secondary")
            self.system_autofill_button.set_halign(gtk.Align.START)
            self.system_autofill_button.set_no_show_all(True)
            self.system_autofill_button.connect("clicked", self.turn_on_system_autofill)
            browser.pack_start(self.system_autofill_button, False, False, 0)
            self._show_system_autofill()
            self.list_in_system_switch = self._switch_row(
                browser, _("List my logins in Safari and other apps"), self.preferences.list_in_system
            )
            self.list_in_system_switch.connect(
                "notify::active", lambda button, _: self._on_list_in_system_toggled(button)
            )
            list_hint = gtk.Label(
                label=_(
                    "macOS keeps each login's site and username, and each passkey's account name, so "
                    "Safari can offer them by name. Passwords and passkey keys stay in your vault, and "
                    "you still approve each one here."
                ),
                xalign=0,
            )
            list_hint.set_line_wrap(True)
            list_hint.get_style_context().add_class("hint")
            browser.pack_start(list_hint, False, False, 0)
            self.system_bridge_status = gtk.Label(label="", xalign=0, selectable=True)
            self.system_bridge_status.set_line_wrap(True)
            self.system_bridge_status.set_no_show_all(True)
            browser.pack_start(self.system_bridge_status, False, False, 0)
        browser_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.browser_setup_button = gtk.Button(label=_("Set up browser fill"))
        self.browser_remove_button = gtk.Button(label=_("Remove"))
        self.browser_extension_button = gtk.Button(label=_("Get the extension"))
        self.browser_extension_button.set_tooltip_text(_("Opens the extension's page, in your browser"))
        set_accessible_name(self.browser_remove_button, _("Remove browser fill"))
        for button in (self.browser_setup_button, self.browser_remove_button, self.browser_extension_button):
            button.get_style_context().add_class("secondary")
            browser_row.pack_start(button, False, False, 0)
        self.browser_setup_button.connect("clicked", self.on_set_up_browser_fill)
        self.browser_remove_button.connect("clicked", self.on_remove_browser_fill)
        self.browser_extension_button.connect("clicked", lambda _button: webbrowser.open(EXTENSION_URL))
        browser.pack_start(browser_row, False, False, 0)
        self.browser_status = gtk.Label(label="", xalign=0)
        self.browser_status.set_line_wrap(True)
        self.browser_status.get_style_context().add_class("hint")
        browser.pack_start(self.browser_status, False, False, 0)
        page.pack_start(browser, False, False, 0)
        self._refresh_browser_fill()

        updates = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        updates.get_style_context().add_class("settings-block")
        updates_label = gtk.Label(label=_("Updates"), xalign=0)
        updates_label.get_style_context().add_class("eyebrow")
        updates.pack_start(updates_label, False, False, 0)
        updates_hint = gtk.Label(
            label=_(
                "Asks GitHub for the newest release only when you press the button, or once a week "
                "if you turn that on. GitHub sees this computer's IP address. "
                "Nothing is downloaded or installed."
            ),
            xalign=0,
        )
        updates_hint.set_line_wrap(True)
        updates_hint.get_style_context().add_class("hint")
        updates.pack_start(self._learn_more(_("Asks GitHub only for the newest version number. GitHub sees this computer's IP address."), updates_hint), False, False, 0)
        # The setting first, then the button with its answer beside it, as in Diagnostics.
        self.weekly_updates_switch = self._switch_row(
            updates, _("Check for updates once a week"), self.preferences.check_updates_weekly
        )
        self.weekly_updates_switch.connect("notify::active", lambda button, _: self._on_weekly_updates_toggled(button))
        check_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        self.check_updates_button = gtk.Button(label=_("Check for updates"))
        self.check_updates_button.get_style_context().add_class("secondary")
        self.check_updates_button.set_valign(gtk.Align.CENTER)
        self.check_updates_button.connect("clicked", self.on_check_for_updates)
        check_row.pack_start(self.check_updates_button, False, False, 0)
        self.update_status = gtk.Label(label="", xalign=0)
        self.update_status.set_line_wrap(True)
        self.update_status.set_hexpand(True)
        self.update_status.set_valign(gtk.Align.CENTER)
        self.update_status.get_style_context().add_class("hint")
        check_row.pack_start(self.update_status, True, True, 0)
        updates.pack_start(check_row, False, False, 0)
        self.release_page_button = gtk.Button(label=_("Open release page"))
        self.release_page_button.get_style_context().add_class("secondary")
        self.release_page_button.set_halign(gtk.Align.START)
        self.release_page_button.set_tooltip_text(_("Opens the release on GitHub, in your browser"))
        self.release_page_button.set_no_show_all(True)
        self.release_page_button.hide()
        self.release_page_button.connect("clicked", self.on_open_release_page)
        updates.pack_start(self.release_page_button, False, False, 0)
        page.pack_start(updates, False, False, 0)
        if store_package.running_from_store():
            # The Microsoft Store installs this copy's updates, so it never asks GitHub.
            updates_hint.set_text(_("This copy came from the Microsoft Store, which installs its updates."))
            for widget in (self.check_updates_button, self.weekly_updates_switch.get_parent()):
                widget.set_no_show_all(True)
                widget.hide()

        diagnostics = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        diagnostics.get_style_context().add_class("settings-block")
        diagnostics_label = gtk.Label(label=_("Diagnostics"), xalign=0)
        diagnostics_label.get_style_context().add_class("eyebrow")
        diagnostics.pack_start(diagnostics_label, False, False, 0)
        diagnostics_hint = gtk.Label(
            label=_(
                "Off unless you turn it on. When on, an unexpected error records only where it happened "
                "in the app's code: the error type and the file, line, and function names. Never the "
                "error text, passwords, or vault contents. Nothing is sent; export the records yourself "
                "to attach them to a bug report. Turning this off deletes them."
            ),
            xalign=0,
        )
        diagnostics_hint.set_line_wrap(True)
        diagnostics_hint.get_style_context().add_class("hint")
        diagnostics.pack_start(self._learn_more(_("Off unless you turn it on. Records where an error happened, never vault contents. Nothing is sent."), diagnostics_hint), False, False, 0)
        self.crash_diagnostics_switch = self._switch_row(
            diagnostics, _("Record crash diagnostics"), self.preferences.crash_diagnostics
        )
        self.crash_diagnostics_switch.connect(
            "notify::active", lambda button, _: self._on_crash_diagnostics_toggled(button)
        )
        activity_hint = gtk.Label(
            label=_(
                "Also off unless you turn it on. When on, each sync, import and vault transfer notes "
                "when it happened and how many logins it added, changed, removed, renamed or skipped. "
                "Never names, usernames, addresses or passwords. It is exported with the diagnostics. "
                "Turning it off deletes it."
            ),
            xalign=0,
        )
        activity_hint.set_line_wrap(True)
        activity_hint.get_style_context().add_class("hint")
        diagnostics.pack_start(self._learn_more(_("Off unless you turn it on. Notes when syncs and imports happened, never names or passwords."), activity_hint), False, False, 0)
        self.activity_log_switch = self._switch_row(
            diagnostics, _("Keep an activity log"), self.preferences.activity_log
        )
        self.activity_log_switch.connect("notify::active", lambda button, _: self._on_activity_log_toggled(button))
        self.diagnostics_status = gtk.Label(label="", xalign=0)
        self.diagnostics_status.set_line_wrap(True)
        self.diagnostics_status.get_style_context().add_class("hint")
        diagnostics.pack_start(self.diagnostics_status, False, False, 0)
        self.export_diagnostics_button = gtk.Button(label=_("Export diagnostics"))
        self.export_diagnostics_button.get_style_context().add_class("secondary")
        self.export_diagnostics_button.set_halign(gtk.Align.START)
        self.export_diagnostics_button.connect("clicked", self.on_export_diagnostics)
        diagnostics.pack_start(self.export_diagnostics_button, False, False, 0)
        page.pack_start(diagnostics, False, False, 0)
        if not self.preferences.crash_diagnostics:
            self._delete_diagnostics()
        if not self.preferences.activity_log:
            try:
                activity_log.clear(activity_path())
            except OSError:
                pass
        self._refresh_diagnostics()

        about = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        about.get_style_context().add_class("settings-block")
        about_label = gtk.Label(label=_("About"), xalign=0)
        about_label.get_style_context().add_class("eyebrow")
        about.pack_start(about_label, False, False, 0)
        about_title = gtk.Label(label=_("Local Password {APP_VERSION}").format(APP_VERSION=self.APP_VERSION), xalign=0)
        about_title.get_style_context().add_class("saved-name")
        about.pack_start(about_title, False, False, 0)
        self.support_info = crash_log.support_info(self.APP_VERSION, self._toolkit_version())
        support_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        support_text = gtk.Label(label=self.support_info, xalign=0)
        support_text.set_line_wrap(True)
        support_text.set_selectable(True)
        support_text.get_style_context().add_class("hint")
        support_row.pack_start(support_text, True, True, 0)
        copy_support = gtk.Button(label=_("Copy"))
        copy_support.get_style_context().add_class("secondary")
        copy_support.set_valign(gtk.Align.CENTER)
        copy_support.set_tooltip_text(_("Copies the version and system for a bug report. Nothing else."))
        set_accessible_name(copy_support, _("Copy support info"))
        copy_support.connect("clicked", lambda _button: self.on_copy_text(self.support_info))
        support_row.pack_start(copy_support, False, False, 0)
        about.pack_start(support_row, False, False, 0)
        help_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.user_guide_button = gtk.Button(label=_("User guide"))
        self.report_problem_button = gtk.Button(label=_("Report a problem"))
        for button, url, tip in (
            (self.user_guide_button, USER_GUIDE_URL, _("Opens the user guide, in your browser")),
            (self.report_problem_button, REPORT_PROBLEM_URL,
             _("Opens the bug report form on GitHub, in your browser. Nothing is sent from the app.")),
        ):
            button.get_style_context().add_class("secondary")
            button.set_tooltip_text(tip)
            button.connect("clicked", lambda _button, target=url: webbrowser.open(target))
            help_row.pack_start(button, False, False, 0)
        notices = third_party_notices_path()
        if notices is not None:
            # Windows and macOS builds bundle a Python runtime and GTK; their notices ship beside the app.
            self.licenses_button = gtk.Button(label=_("Third-party licenses"))
            self.licenses_button.get_style_context().add_class("secondary")
            self.licenses_button.set_tooltip_text(_("Opens the licence notices that came with this build"))
            self.licenses_button.connect("clicked", lambda _button: webbrowser.open(notices.as_uri()))
            help_row.pack_start(self.licenses_button, False, False, 0)
        about.pack_start(help_row, False, False, 0)
        about_body = gtk.Label(
            label=(
                _("A local password manager and generator for this computer. "
                "Passwords stay in an encrypted vault you unlock with a passphrase "
                "or recovery key. No account, analytics, or advertising telemetry.")
            ),
            xalign=0,
        )
        about_body.set_line_wrap(True)
        about_body.get_style_context().add_class("hint")
        about.pack_start(about_body, False, False, 0)
        about_privacy = gtk.Label(
            label=(
                _("Privacy: the vault stays on this device. Optional breach checks send "
                "only a short password-hash prefix to Have I Been Pwned — never the "
                "password or vault. Check for updates asks GitHub only for the newest version number. "
                "Full text: PRIVACY.md. Limits: SECURITY.md.")
            ),
            xalign=0,
        )
        about_privacy.set_line_wrap(True)
        about_privacy.get_style_context().add_class("hint")
        about.pack_start(about_privacy, False, False, 0)
        about_credit = gtk.Label(
            label=(
                _("Passphrases use the EFF large wordlist, created by Joseph Bonneau "
                "and the Electronic Frontier Foundation, under CC BY 3.0 US. "
                "The EFF does not endorse this project.")
            ),
            xalign=0,
        )
        about_credit.set_line_wrap(True)
        about_credit.get_style_context().add_class("hint")
        about.pack_start(about_credit, False, False, 0)
        about_support = gtk.Label(
            label=(
                _("Local Password is free for everyone, with no ads and no paid features. "
                "Donations pay for code signing and an independent security review. "
                "The button opens a web page in your browser; the app sends nothing.")
            ),
            xalign=0,
        )
        about_support.set_line_wrap(True)
        about_support.get_style_context().add_class("hint")
        about.pack_start(about_support, False, False, 0)
        self.support_button = gtk.Button(label=_("Support the project"))
        self.support_button.get_style_context().add_class("secondary")
        self.support_button.set_tooltip_text(_("Opens how to support Local Password, in your browser"))
        self.support_button.connect("clicked", lambda _button: webbrowser.open(SUPPORT_URL))
        # Tell a friend copies the website address in the app's language. No link tracking.
        self.tell_friend_button = gtk.Button(label=_("Tell a friend"))
        self.tell_friend_button.get_style_context().add_class("secondary")
        self.tell_friend_button.set_tooltip_text(_("Copies the Local Password website address to share. Nothing is sent."))
        self.tell_friend_button.connect("clicked", lambda _button: self.on_copy_text(website_address()))
        share_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        share_row.pack_start(self.support_button, False, False, 0)
        share_row.pack_start(self.tell_friend_button, False, False, 0)
        about.pack_start(share_row, False, False, 0)
        page.pack_start(about, False, False, 0)
        self._build_danger_zone(page)
