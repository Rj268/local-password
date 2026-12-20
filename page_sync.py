"""Moving the vault between devices: the sync folder, and Send vault / Receive vault."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from pathlib import Path

import folder_sync
import vault_sync
import wifi_join
import wifi_sync
from i18n import _, ngettext
from ui_common import set_accessible_name
from vault_model import SavedPassword
from vault_store import (
    VaultChangedError,
    backup_vault_file,
    require_recovery_key,
    items_from_same_vault,
    merge_saved,
    open_vault_bytes,
    store_vault_blob,
    vault_path,
    write_vault,
)

FOLDER_SYNC_SECONDS = 45


class SyncPage:
    """Moving the vault between devices: the sync folder, and Send vault / Receive vault.

    A part of PasswordWindow: its methods use the window's widgets and state through self.
    """

    def _sync_note(self, text: str) -> bool:
        self.sync_status.set_text(text)
        if text:
            self.sync_status.show()
        if self.section == "saved":
            self.manager_message.set_text(text)
            if text:
                self.manager_message.show()
        return False

    def _arm_folder_timer(self) -> None:
        from gi.repository import GLib

        if self._folder_timer_source or not self.folder_settings.folder:
            return
        self._folder_timer_source = GLib.timeout_add_seconds(FOLDER_SYNC_SECONDS, self._folder_tick)

    def _folder_tick(self) -> bool:
        if not self.folder_settings.folder:
            self._folder_timer_source = 0
            return False
        self.run_folder_sync()
        return True

    def _schedule_folder_sync(self) -> None:
        """Sync soon after an unlock or a save, once the current handler returns."""
        from gi.repository import GLib

        if self._folder_sync_source or not self.folder_settings.folder:
            return

        def run() -> bool:
            self._folder_sync_source = 0
            self.run_folder_sync()
            return False

        self._folder_sync_source = GLib.timeout_add(300, run)

    def _stop_folder_sync(self) -> None:
        from gi.repository import GLib

        for name in ("_folder_sync_source", "_folder_timer_source"):
            source = getattr(self, name)
            if source:
                GLib.source_remove(source)
                setattr(self, name, 0)

    # Sync over Wi-Fi. It merges through the sync machinery below, with a private
    # folder in place of a shared one: it is on when that folder is the sync folder.

    def _wifi_sync_on(self) -> bool:
        folder = self.folder_settings.folder
        return bool(folder) and Path(folder) == wifi_sync.wifi_folder()

    def _start_wifi_sync(self) -> None:
        service = getattr(self, "_wifi_service", None)
        if service is not None or not self._wifi_sync_on() or self.vault_key is None:
            return
        if not self.vault_key.recovery_wrap:
            return
        import wifi_discovery
        from gi.repository import GLib

        settings = self.folder_settings
        try:
            service = wifi_sync.WifiSync(
                Path(settings.folder),
                self.vault_key,
                settings.device or folder_sync.new_device_id(),
                wifi_discovery.system_discovery(),
                received=lambda _count: GLib.idle_add(self._schedule_folder_sync),
                host=getattr(self, "_wifi_host", None),
            )
            if not settings.device:
                self._store_folder_settings(replace(settings, device=service.store.device))
            service.start()
        except (OSError, ValueError):
            self._wifi_note(_("Sync over Wi-Fi could not start on this network."))
            return
        self._wifi_service = service
        if not self._wifi_status_source:
            self._wifi_status_source = GLib.timeout_add_seconds(5, self._wifi_status_tick)
        self._wifi_status_tick()

    def _stop_wifi_sync(self) -> None:
        service = getattr(self, "_wifi_service", None)
        self._wifi_service = None
        if service is not None:
            service.stop()
        source = getattr(self, "_wifi_status_source", 0)
        if source:
            from gi.repository import GLib

            GLib.source_remove(source)
            self._wifi_status_source = 0

    def _wifi_note(self, text: str) -> None:
        label = getattr(self, "wifi_status", None)
        if label is not None:
            label.set_text(text)

    def _wifi_status_tick(self) -> bool:
        service = getattr(self, "_wifi_service", None)
        if service is None:
            self._wifi_status_source = 0
            if self._wifi_sync_on():
                self._wifi_note(_("Sync over Wi-Fi is on. It runs while the vault is unlocked."))
            return False
        status = service.status()
        if status.problem == "no-network":
            text = _("Not connected to a local network. Sync over Wi-Fi starts again when you unlock on a network.")
        elif status.problem == "denied":
            text = _(
                "macOS is not letting Local Password use the local network. Turn on Local Password in "
                "System Settings > Privacy & Security > Local Network."
            )
        elif status.problem == "no-discovery":
            text = _(
                "This computer's Bonjour service is not available, so other devices cannot be found. "
                "On Linux, install and start Avahi (avahi-daemon)."
            )
        elif status.devices:
            text = ngettext(
                "Sync over Wi-Fi is on. In step with {count} device on this network, last at {time}.",
                "Sync over Wi-Fi is on. In step with {count} devices on this network, last at {time}.",
                status.devices,
            ).format(count=status.devices, time=time.strftime("%H:%M", time.localtime(status.last_sync)))
        else:
            text = _("Sync over Wi-Fi is on. No other device with this vault found on this Wi-Fi yet.")
        self._wifi_note(text)
        return True

    def on_wifi_sync_toggled(self, button) -> None:
        self._note_activity()
        wanted = bool(button.get_active())
        if wanted == self._wifi_sync_on():
            return
        settings = self.folder_settings
        if not wanted:
            self._stop_wifi_sync()
            self._store_folder_settings(folder_sync.SyncSettings("", settings.device, ""))
            self.folder_outcome = None
            self._stop_folder_sync()
            self._show_folder_settings()
            self._wifi_note(_("Sync over Wi-Fi is off."))
            return
        if not self._unlock_for_folder(_("Unlock the vault to sync it over Wi-Fi.")):
            button.set_active(False)
            self._wifi_note(_("Unlock the vault to turn on Sync over Wi-Fi."))
            return
        if not self.vault_key.recovery_wrap:
            button.set_active(False)
            self._wifi_note(_("Add a recovery key in Settings before syncing this vault."))
            return
        folder = wifi_sync.wifi_folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            button.set_active(False)
            self._wifi_note(_("Could not make the Wi-Fi sync folder on this computer."))
            return
        # One way at a time for now: Wi-Fi sync takes the place of a sync folder.
        self._store_folder_settings(folder_sync.SyncSettings(str(folder), settings.device, ""))
        self.folder_outcome = None
        self._show_folder_settings()
        self._arm_folder_timer()
        self.run_folder_sync(manual=True)
        self._start_wifi_sync()

    def _store_folder_settings(self, settings: folder_sync.SyncSettings) -> None:
        self.folder_settings = settings
        try:
            folder_sync.store_settings(settings)
        except (OSError, ValueError):
            self._folder_note(_("Could not save the sync settings on this computer."))

    def _forget_folder_base(self) -> None:
        """The vault was replaced on purpose: merge it next time instead of deleting what it lacks."""
        if self.folder_settings.folder and self.folder_settings.written:
            self._store_folder_settings(folder_sync.forget_base(self.folder_settings))

    def _folder_note(self, text: str) -> None:
        self.folder_status.set_text(text)

    def _show_folder_settings(self) -> None:
        folder = self.folder_settings.folder
        wifi_on = self._wifi_sync_on()
        button = getattr(self, "wifi_sync_button", None)
        if button is not None and button.get_active() != wifi_on:
            button.set_active(wifi_on)
        if wifi_on:
            self.folder_path_label.set_text(
                _("Sync over Wi-Fi is on. Choosing a sync folder turns it off: use one or the other.")
            )
            self.sync_now_button.set_sensitive(True)
            self.stop_folder_button.set_sensitive(True)
            self.join_device_button.set_visible(False)
            if getattr(self, "_wifi_service", None) is None:
                self._wifi_note(_("Sync over Wi-Fi is on. It runs while the vault is unlocked."))
            return
        if folder:
            self.folder_path_label.set_text(_("Syncing through {folder}").format(folder=folder))
        elif not vault_path().is_file():
            self.folder_path_label.set_text(
                _("Sync is off. Already use Local Password on another device? Choose the sync folder "
                  "it uses to get the same vault here.")
            )
        else:
            self.folder_path_label.set_text(_("Sync is off."))
        self.sync_now_button.set_sensitive(bool(folder))
        self.stop_folder_button.set_sensitive(bool(folder))
        outcome = self.folder_outcome
        self.join_device_button.set_visible(bool(folder) and outcome is not None and outcome.other_passphrase > 0)

    def _folder_summary(self, outcome: folder_sync.SyncOutcome) -> str:
        when = time.strftime("%H:%M")
        if outcome.devices:
            parts = [
                ngettext(
                    "Synced with {count} other device at {time}.",
                    "Synced with {count} other devices at {time}.",
                    outcome.devices,
                ).format(count=outcome.devices, time=when)
            ]
        elif self._wifi_sync_on():
            parts = [_("Checked at {time}. No other device's copy has arrived over Wi-Fi yet.").format(time=when)]
        else:
            parts = [_("Sync folder checked at {time}. No other device has synced there yet.").format(time=when)]
        changes = outcome.added + outcome.updated + outcome.removed if outcome.items is not None else 0
        if changes:
            parts.append(
                _("Changes here: added {added}, updated {updated}, removed {removed}.").format(
                    added=outcome.added, updated=outcome.updated, removed=outcome.removed
                )
            )
        if outcome.conflicts:
            parts.append(
                ngettext(
                    "{count} entry changed here was also changed or removed on another device. "
                    "The newer change was kept; a password it replaced is under Previous.",
                    "{count} entries changed here were also changed or removed on another device. "
                    "The newer changes were kept; passwords they replaced are under Previous.",
                    outcome.conflicts,
                ).format(count=outcome.conflicts)
            )
        if outcome.clamped:
            parts.append(
                _("A device's clock is ahead, so its changes were dated 10 minutes from now. "
                  "Check the date and time on your devices.")
            )
        if outcome.waiting:
            parts.append(
                ngettext(
                    "{count} device's file is still downloading from iCloud Drive. It is read on the next sync.",
                    "{count} devices' files are still downloading from iCloud Drive. They are read on the next sync.",
                    outcome.waiting,
                ).format(count=outcome.waiting)
            )
        if outcome.other_passphrase:
            parts.append(
                ngettext(
                    "{count} device uses a different passphrase, so its passwords were not read.",
                    "{count} devices use a different passphrase, so their passwords were not read.",
                    outcome.other_passphrase,
                ).format(count=outcome.other_passphrase)
            )
        if outcome.unreadable:
            parts.append(
                ngettext(
                    "{count} file could not be read yet. The sync app may still be copying it.",
                    "{count} files could not be read yet. The sync app may still be copying them.",
                    outcome.unreadable,
                ).format(count=outcome.unreadable)
            )
        return " ".join(parts)

    def run_folder_sync(self, *, manual: bool = False) -> bool:
        """Merge with the other devices' files in the sync folder. Returns True when it started.

        Reading, decrypting and merging the folder run on a worker thread. The GTK
        thread then saves the merged list and writes this device's copy, only if the
        vault, its key, the sync settings and the list are still the ones the worker
        started from; otherwise nothing is written and the sync runs again. Automatic
        runs wait while a dialog is open, and any run waits to apply while a dialog
        opened since it started is open, since the dialog's caller writes with the
        list it read before.
        """
        settings = self.folder_settings
        if not settings.folder or self.vault_key is None or self._folder_syncing:
            return False
        already_open = self._open_modal_windows()
        if not manual and already_open:
            return False
        self._folder_syncing = True
        key = self.vault_key
        local = list(self.saved)
        cache = self._peer_cache

        def work() -> tuple[folder_sync.SyncPlan | None, str]:
            try:
                return folder_sync.plan_sync(Path(settings.folder), settings, key, local, cache=cache), ""
            except ValueError as exc:
                return None, str(exc)
            except OSError:
                return None, _("Could not write to the sync folder. Check that it still exists and is writable.")
            except Exception:
                # The GTK thread must always hear back, or sync would stay marked running.
                return None, _("Sync stopped because of an unexpected error. It will try again later.")

        def apply(result: tuple[folder_sync.SyncPlan | None, str]) -> bool:
            if any(window not in already_open for window in self._open_modal_windows()):
                from gi.repository import GLib

                GLib.timeout_add(500, lambda: apply(result))  # Apply once the dialog has closed.
                return False
            try:
                self._apply_folder_sync(settings, key, local, *result)
            finally:
                self._folder_syncing = False
            return False

        if self._folder_sync_inline:
            apply(work())
            return True

        from gi.repository import GLib

        def run() -> None:
            result = work()
            GLib.idle_add(lambda: apply(result))

        threading.Thread(target=run, name="folder-sync", daemon=True).start()
        return True

    def _apply_folder_sync(
        self,
        settings: folder_sync.SyncSettings,
        key,
        local: list[SavedPassword],
        plan: folder_sync.SyncPlan | None,
        problem: str,
    ) -> None:
        if self.vault_key is not key or self.folder_settings != settings:
            # Locked, rekeyed or sync settings changed while the worker ran. Nothing
            # was written, so the folder and the settings still agree.
            return
        if plan is None:
            self._folder_note(problem)
            return
        if self.saved != local:
            # Edited here while the worker ran: merge again with the edit.
            self._schedule_folder_sync()
            return
        items = plan.outcome.items
        if items is not None:
            # Save the merged list before publishing it, so a failed save leaves this
            # device's file and stored base as they were.
            self._folder_syncing = True
            try:
                self._commit_vault(items)
            except VaultChangedError as exc:
                self._folder_note(str(exc))
                return
            except (OSError, ValueError):
                self._folder_note(_("Could not save the synced passwords on this computer."))
                return
            self.saved = items
            names = {item.name for item in items}
            self.revealed_names &= names
            self.expanded_entries &= names
            self._refresh_saved_rows()
            if self.section == "dashboard":
                self._refresh_dashboard()
        try:
            outcome = folder_sync.publish_sync(plan)
        except OSError:
            self._folder_note(_("Could not write to the sync folder. Check that it still exists and is writable."))
            return
        self._store_folder_settings(outcome.settings)
        self.folder_outcome = outcome
        service = getattr(self, "_wifi_service", None)
        if service is not None and plan.blob is not None:
            service.poke()  # Send this device's new copy to the others now.
        if outcome.settings.written:
            # This computer's encrypted copy is in the sync folder.
            self._note_copy_left_computer()
        if any((outcome.added, outcome.updated, outcome.removed, outcome.conflicts,
                outcome.other_passphrase, outcome.unreadable)):
            # Quiet syncs that changed nothing are not logged; they run every few minutes.
            self._log_activity(
                "sync", added=outcome.added, updated=outcome.updated, removed=outcome.removed,
                conflicts=outcome.conflicts, devices=outcome.devices,
                other_passphrase=outcome.other_passphrase, unreadable=outcome.unreadable,
            )
        self._folder_note(self._folder_summary(outcome))
        self._show_folder_settings()

    def on_choose_sync_folder(self, *_args) -> None:
        self._note_activity()
        if not vault_path().is_file():
            # No vault here yet: join the one the other devices share in that folder.
            self.on_join_devices()
            return
        chosen = self._choose_folder(_("Choose sync folder"))
        if chosen is not None:
            self.use_sync_folder(chosen)

    def _choose_folder(self, title: str) -> Path | None:
        gtk = self.gtk
        dialog = gtk.FileChooserDialog(
            title=title,
            transient_for=self.window,
            action=gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Use this folder"), gtk.ResponseType.OK)
        if self.folder_settings.folder and Path(self.folder_settings.folder).is_dir():
            dialog.set_current_folder(self.folder_settings.folder)
        response = dialog.run()
        chosen = dialog.get_filename()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not chosen:
            return None
        return Path(chosen)

    def on_join_devices(self, *_args) -> None:
        """Set up this computer with the vault your other devices share in a sync folder."""
        self._note_activity()
        if vault_path().is_file():
            self._folder_note(_("This computer already has a vault. Choose sync folder to sync it with your other devices."))
            return
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Join my other devices"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("With a sync folder"), 2)
        dialog.add_button(_("Over Wi-Fi"), 1)
        dialog.set_default_response(1)
        content = dialog.get_content_area()
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(16)
        label = gtk.Label(
            label=_(
                "Over Wi-Fi: on a device that has your vault, choose Add a device in Settings, then type "
                "the 6-digit code it shows. With a sync folder: choose the folder your other devices "
                "share through Syncthing, Dropbox, iCloud Drive or a similar app."
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(48)
        content.pack_start(label, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        if response == 1:
            self.on_join_over_wifi()
        elif response == 2:
            chosen = self._choose_folder(_("Choose the sync folder your other devices use"))
            if chosen is not None:
                self.join_sync_folder(chosen)

    def on_join_over_wifi(self, *_args) -> None:
        """Get the vault from a device showing Add a device, with only its code."""
        import wifi_discovery
        from gi.repository import GLib

        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Join over Wi-Fi"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Join"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(8)
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(16)
        label = gtk.Label(
            label=_(
                "On a device that has your vault, open Settings and choose Add a device. Type the code it "
                "shows. Both devices need the same Wi-Fi. The passphrase is not sent."
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        code_entry = gtk.Entry()
        code_entry.set_placeholder_text(_("6-digit code"))
        code_entry.set_max_length(6)
        set_accessible_name(code_entry, _("6-digit code"))
        content.pack_start(code_entry, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        code_entry.grab_focus()
        code_entry.connect("activate", lambda *_args: dialog.response(gtk.ResponseType.OK))
        while True:
            if dialog.run() != gtk.ResponseType.OK:
                dialog.destroy()
                return
            try:
                code = vault_sync.normalize_code(code_entry.get_text())
            except ValueError as exc:
                problem.set_text(str(exc))
                continue
            dialog.destroy()
            break
        self._joined_note(_("Looking for the device that shows the code."))

        def work() -> None:
            try:
                blob = wifi_join.join_vault(
                    code, lambda: wifi_discovery.system_discovery(wifi_discovery.JOIN_SERVICE_TYPE)
                )
            except ValueError as exc:
                GLib.idle_add(self._joined_note, str(exc))
                return
            GLib.idle_add(self._joined_over_wifi, blob)

        threading.Thread(target=work, name="wifi-join", daemon=True).start()

    def _joined_note(self, text: str) -> bool:
        self._folder_note(text)
        self._sync_note(text)
        return False

    def _joined_over_wifi(self, blob: bytes) -> bool:
        self._apply_received(blob)
        material = getattr(self, "vault_key", None)
        if vault_path().is_file() and not self.locked and material is not None and material.recovery_wrap:
            self._turn_on_wifi_sync()
            self._joined_note(_("This computer has joined your other devices. Sync over Wi-Fi is on."))
        return False

    def _turn_on_wifi_sync(self) -> None:
        """Switch on Sync over Wi-Fi as if the person had; its handler checks and starts it."""
        button = getattr(self, "wifi_sync_button", None)
        if button is not None and not button.get_active():
            button.set_active(True)

    def on_add_device(self, *_args) -> None:
        """Offer the vault to a new device that types the code, found without an address."""
        self._note_activity()
        import wifi_discovery

        path = vault_path()
        if not path.is_file():
            self._wifi_note(_("Save a password on this computer first."))
            return
        try:
            offer = wifi_join.DeviceOffer(
                path.read_bytes(), wifi_discovery.system_discovery(wifi_discovery.JOIN_SERVICE_TYPE)
            )
            offer.start()
        except (OSError, ValueError) as exc:
            self._wifi_note(str(exc) or _("Could not offer the vault on this network."))
            return
        text = _(
            "On the new device, choose Join my other devices, then Over Wi-Fi, and enter this code. "
            "Both devices need the same Wi-Fi. The passphrase stays on this computer."
        )
        if not offer.announced:
            text = wifi_join.bonjour_missing()
        sent = self._show_offer(offer, title=_("Add a device"), text=text, show_where=not offer.announced)
        if sent:
            self._turn_on_wifi_sync()
            self._wifi_note(
                _("The vault was sent. When the new device unlocks it, Sync over Wi-Fi keeps them in step.")
            )
        elif offer.expired:
            self._wifi_note(offer.error)

    def join_sync_folder(self, folder: Path) -> bool:
        """Make this computer's vault from the device files in [folder], with their passphrase.

        The passphrase or recovery key is checked here against the files; nothing is
        sent anywhere. This computer then uses the same passphrase and recovery key as
        the other devices, and syncs with them.
        """
        folder = folder.resolve()
        if vault_path().is_file():
            self._folder_note(_("This computer already has a vault. Choose sync folder to sync it with your other devices."))
            return False
        if folder == vault_path().parent.resolve():
            self._folder_note(_("Choose a folder that your sync app shares, not the folder that holds the vault."))
            return False
        if not folder.is_dir():
            self._folder_note(_("The sync folder is missing. Check that the sync app is running, or choose the folder again."))
            return False
        if not folder_sync.peer_files(folder, "") and not folder_sync.request_cloud_downloads(folder):
            self._folder_note(
                _("No other device has synced to this folder yet. On a device that has your vault, "
                  "turn on sync with this folder first.")
            )
            return False
        joined: dict = {}

        def attempt(secret: str) -> None:
            joined["result"] = folder_sync.join_folder(folder, secret)

        secret = self._prompt_passphrase(
            confirm=False,
            biometrics=False,
            message=_("Enter the passphrase or recovery key your other devices use. "
                      "It is checked on this computer and not sent anywhere."),
            attempt=attempt,
        )
        result: folder_sync.JoinResult | None = joined.get("result")
        if secret is None or result is None:
            self._folder_note(_("Nothing was changed."))
            return False
        try:
            write_vault(result.material, result.items, expect_fingerprint=None)
        except VaultChangedError:
            self._folder_note(
                _("Another Local Password window or another app created a vault here meanwhile, so this "
                  "computer did not join. Unlock the existing vault to continue.")
            )
            return False
        except (OSError, ValueError):
            self._folder_note(_("Could not save the vault on this computer."))
            return False
        # Store the folder before the key: setting the key schedules the first sync,
        # which publishes this computer's copy.
        self._store_folder_settings(result.settings)
        self.folder_outcome = None
        self.vault_key = result.material
        self.saved = result.items
        self.locked = False
        self.revealed_names.clear()
        self._clear_stale_lock_status()
        self._update_lock_button()
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        self._show_folder_settings()
        self._arm_folder_timer()
        self._log_activity("sync", added=len(result.items), updated=0, removed=0, conflicts=0,
                           devices=result.devices, other_passphrase=result.other_passphrase, unreadable=0)
        note = ngettext(
            "Joined your other devices. {count} login came from them.",
            "Joined your other devices. {count} logins came from them.",
            len(result.items),
        ).format(count=len(result.items))
        if result.other_passphrase:
            note += " " + ngettext(
                "{count} device uses a different passphrase, so its passwords were not read.",
                "{count} devices use a different passphrase, so their passwords were not read.",
                result.other_passphrase,
            ).format(count=result.other_passphrase)
        self._folder_note(note)
        self.status.set_text(note)
        if not _looks_like_recovery_key(secret):
            self._offer_biometrics(secret)
        return True

    def use_sync_folder(self, folder: Path) -> None:
        """Start syncing through [folder], keeping this device's name."""
        folder = folder.resolve()
        if folder == vault_path().parent.resolve():
            self._folder_note(_("Choose a folder that your sync app shares, not the folder that holds the vault."))
            return
        if not self._unlock_for_folder(_("Unlock the vault to start syncing it.")):
            self._folder_note(_("Unlock the vault to start syncing. Sync was not turned on."))
            return
        current = self.folder_settings
        same = current.folder and Path(current.folder) == folder
        if self._wifi_sync_on():
            self._stop_wifi_sync()
            self._wifi_note(_("Sync over Wi-Fi is off: this computer now syncs through the folder."))
        self._store_folder_settings(
            folder_sync.SyncSettings(str(folder), current.device, current.written if same else "")
        )
        self._show_folder_settings()
        self._arm_folder_timer()
        self.run_folder_sync(manual=True)

    def _unlock_for_folder(self, message: str) -> bool:
        if self.vault_key is not None:
            return True
        if not self._ensure_vault_key(message):
            return False
        self.revealed_names.clear()
        self._clear_stale_lock_status()
        self._update_lock_button()
        self._refresh_saved_rows()
        return True

    def on_sync_now(self, *_args) -> None:
        self._note_activity()
        if not self._unlock_for_folder(_("Unlock the vault to sync it.")):
            self._folder_note(_("The vault is locked."))
            return
        self.run_folder_sync(manual=True)

    def on_turn_off_folder_sync(self, *_args) -> None:
        self._note_activity()
        settings = self.folder_settings
        if not settings.folder:
            return
        wifi_on = self._wifi_sync_on()
        self._stop_wifi_sync()
        self._store_folder_settings(folder_sync.SyncSettings("", settings.device, ""))
        self.folder_outcome = None
        self._stop_folder_sync()
        self._show_folder_settings()
        if wifi_on:
            self._wifi_note(_("Sync over Wi-Fi is off."))
            self._folder_note("")
            return
        if not settings.device:
            self._folder_note(_("Sync is off."))
            return
        self._folder_note(
            _(
                "Sync is off. This device's file {name} stays in the folder so the other devices keep "
                "what it shared; delete it there if this device should no longer take part."
            ).format(name=folder_sync.file_name(settings.device))
        )

    def on_join_other_device(self, *_args) -> None:
        """Switch this vault to the passphrase another device in the folder uses."""
        gtk = self.gtk
        self._note_activity()
        settings = self.folder_settings
        if not settings.folder or not self._ensure_vault_key():
            return
        secret = self._prompt_passphrase(
            confirm=False,
            message=_(
                "Enter the passphrase or recovery key that the other device uses. "
                "It is checked here and not sent anywhere."
            ),
        )
        if secret is None:
            return
        try:
            other = folder_sync.unlock_other_copy(Path(settings.folder), settings, self.vault_key, secret)
        finally:
            del secret
        if other is None:
            self._folder_note(_("That passphrase or recovery key did not open any other device's file in the sync folder."))
            return
        confirm = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.WARNING,
            buttons=gtk.ButtonsType.OK_CANCEL,
            text=_("Use the other device's passphrase on this computer?"),
        )
        confirm.format_secondary_text(
            _(
                "Your passwords here are kept and merged with that device's. Afterwards this vault "
                "opens only with the other device's passphrase or its recovery key, not the current ones. "
                "The current vault is copied to Backups first; that copy still opens with the current passphrase."
            )
        )
        answer = confirm.run()
        confirm.destroy()
        if answer != gtk.ResponseType.OK:
            self._folder_note(_("Nothing was changed."))
            return
        self._backup_before("before-merge")
        try:
            write_vault(other, self.saved, expect_fingerprint=self._vault_fingerprint)
        except VaultChangedError:
            self._folder_note(
                _("The vault was changed by another Local Password window or another app, so the passphrase "
                "was not switched. Try again.")
            )
            return
        except (OSError, ValueError):
            self._folder_note(_("Could not rewrite the vault with the other device's passphrase."))
            return
        self.vault_key = other
        self.run_folder_sync(manual=True)

    def on_send_vault(self, *_args) -> None:
        """Offer the encrypted vault until another device presents the pairing code."""
        path = vault_path()
        if not path.is_file():
            self._sync_note(_("Save a password on this computer first."))
            return
        try:
            offer = vault_sync.VaultOffer(path.read_bytes())
            offer.start()
        except (OSError, ValueError) as exc:
            self._sync_note(str(exc))
            return
        if offer.error or offer.port == 0:
            offer.stop()
            self._sync_note(offer.error or _("Could not offer the vault on this network."))
            return
        self._show_offer(offer)

    def _show_offer(
        self,
        offer: vault_sync.VaultOffer | wifi_join.DeviceOffer,
        title: str | None = None,
        text: str | None = None,
        show_where: bool = True,
    ) -> bool:
        from gi.repository import GLib

        gtk = self.gtk
        dialog = gtk.Dialog(title=title or _("Send vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        # Sending reads only the encrypted file, so an idle lock may happen underneath.
        dialog._lp_lock_safe = True
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        label = gtk.Label(
            label=text
            or (
                _("On the other device, choose Receive vault and enter this code. "
                "Both devices need the same Wi-Fi. The passphrase stays on this computer. "
                "The first time, Windows may ask to allow this app on private networks.")
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        code = gtk.Label(label=offer.code, xalign=0)
        code.set_selectable(True)
        code.get_style_context().add_class("pairing-code")
        content.pack_start(code, False, False, 0)
        where = offer.where() if show_where else ""
        if where:
            address = gtk.Label(
                label=_("On the other device, pick this address: {where}").format(where=where),
                xalign=0,
            )
            address.set_line_wrap(True)
            address.set_max_width_chars(42)
            address.set_selectable(True)
            content.pack_start(address, False, False, 0)
        limit = gtk.Label(label=_("The offer lasts two minutes."), xalign=0)
        limit.get_style_context().add_class("hint")
        content.pack_start(limit, False, False, 0)
        dialog.show_all()

        def tick() -> bool:
            if offer.sent:
                dialog.response(gtk.ResponseType.OK)
                return False
            if offer.error:
                dialog.response(gtk.ResponseType.CANCEL)
                return False
            return True

        source = GLib.timeout_add(400, tick)
        dialog.run()
        GLib.source_remove(source)
        sent = offer.sent
        problem = offer.error
        expired = offer.expired
        offer.stop()
        dialog.destroy()
        if expired and not sent:
            self._sync_note(problem)
            notice = gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=gtk.MessageType.INFO,
                buttons=gtk.ButtonsType.OK,
                text=_("The offer timed out"),
            )
            notice.format_secondary_text(problem)
            notice.run()
            notice.destroy()
            return False
        if sent:
            self._log_activity("send_vault")
            self._sync_note(_("The encrypted vault was sent. The passphrase stayed on this computer."))
        elif problem:
            self._sync_note(problem)
        else:
            self._sync_note(_("The offer was cancelled. Nothing was sent."))
        return sent

    def on_receive_vault(self, *_args) -> None:
        """Pull an encrypted vault from a device that is offering one."""
        from gi.repository import GLib

        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Receive vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Receive"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        label = gtk.Label(
            label=(
                _("Enter the 6-digit code from the other device. "
                "Both devices need the same Wi-Fi. The passphrase is not sent.")
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        code_entry = gtk.Entry()
        code_entry.set_placeholder_text(_("6-digit code"))
        code_entry.set_max_length(6)
        set_accessible_name(code_entry, _("6-digit code"))
        content.pack_start(code_entry, False, False, 0)
        address_entry = gtk.Entry()
        address_entry.set_placeholder_text(_("Optional address, such as 192.168.1.20:12345"))
        set_accessible_name(address_entry, _("Optional address"))
        content.pack_start(address_entry, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        code_entry.grab_focus()
        code_entry.connect("activate", lambda *_args: dialog.response(gtk.ResponseType.OK))
        code = ""
        address = ""
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return
            try:
                code = vault_sync.normalize_code(code_entry.get_text())
            except ValueError as exc:
                problem.set_text(str(exc))
                continue
            address = address_entry.get_text().strip()
            dialog.destroy()
            break
        if address:
            # An address the user typed needs no picking.
            self._pull_vault(code, address)
            return
        self._sync_note(_("Looking for the other device."))

        def look() -> None:
            try:
                found = vault_sync.find_offers()
            except ValueError as exc:
                GLib.idle_add(self._sync_note, str(exc))
                return
            GLib.idle_add(self._pick_offer, code, found)

        threading.Thread(target=look, name="vault-find", daemon=True).start()

    def _pick_offer(self, code: str, found: list[vault_sync.FoundOffer]) -> bool:
        """Ask which device to receive from. The code goes only to the one picked."""
        if not found:
            self._sync_note(vault_sync.NO_OFFERS)
            return False
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Receive vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Receive"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        label = gtk.Label(
            label=(
                _("Pick the address the other device shows. "
                "If none of these match it, cancel: another device may be pretending to offer a vault.")
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        choices: list[tuple[object, vault_sync.FoundOffer]] = []
        group = None
        for offer in found:
            button = gtk.RadioButton.new_with_label_from_widget(group, offer.address)
            group = group or button
            content.pack_start(button, False, False, 0)
            choices.append((button, offer))
        dialog.show_all()
        response = dialog.run()
        picked = next((offer for button, offer in choices if button.get_active()), None)
        dialog.destroy()
        if response != gtk.ResponseType.OK or picked is None:
            self._sync_note(_("Nothing was received."))
            return False
        self._pull_vault(code, picked.address)
        return False

    def _pull_vault(self, code: str, address: str) -> None:
        from gi.repository import GLib

        self._sync_note(_("Receiving from {address}.").format(address=address))

        def work() -> None:
            try:
                blob = vault_sync.receive_vault(code, address)
            except ValueError as exc:
                GLib.idle_add(self._sync_note, str(exc))
                return
            GLib.idle_add(self._apply_received, blob)

        threading.Thread(target=work, name="vault-receive", daemon=True).start()

    def _apply_received(self, blob: bytes) -> bool:
        try:
            self._merge_or_store(blob)
        except ValueError as exc:
            self._sync_note(str(exc))
        except OSError:
            self._sync_note(_("Could not save the vault from the other device."))
        return False

    def _merge_or_store(self, blob: bytes) -> None:
        path = vault_path()
        if not path.is_file():
            # Keep a received vault only once it unlocks here. Otherwise a device
            # that only pretends to offer one could plant its own vault.
            message = _(
                "Enter the passphrase or recovery key for the vault you received. "
                "Nothing is saved until it unlocks."
            )
            while True:
                secret = self._prompt_passphrase(confirm=False, message=message)
                if secret is None:
                    self._sync_note(_("Nothing was saved from the other device."))
                    return
                try:
                    material, items = open_vault_bytes(secret, blob)
                except ValueError as exc:
                    message = _("{problem} Try again, or cancel to save nothing.").format(problem=exc)
                    continue
                break
            try:
                # Refuse if another window or app created a vault meanwhile;
                # then this falls through to the merge path below.
                store_vault_blob(blob, path, expect_fingerprint=None)
            except VaultChangedError:
                pass
            else:
                self._forget_folder_base()
                self._log_activity("receive_vault", entries=len(items))
                if not material.recovery_wrap:
                    self._prepare_saved()
                    self.show_section("saved")
                    self._sync_note(
                        _("Vault received. Unlock it to add a recovery key. The passphrase was not sent.")
                    )
                    return
                self.vault_key = material
                self.saved = items
                self.locked = False
                self.showing_saved = False
                self._update_lock_button()
                self.show_section("saved")
                self._refresh_saved_rows()
                self._sync_note(_("Vault received and unlocked. The passphrase was not sent."))
                return
        if not self._ensure_vault_key():
            self._sync_note(_("Unlock this computer's vault before merging. Nothing was replaced."))
            return
        incoming = items_from_same_vault(blob, self.vault_key)
        if incoming is None:
            self._merge_foreign(blob)
            return
        self._finish_merge(incoming)

    def _merge_foreign(self, blob: bytes) -> None:
        while True:
            secret = self._prompt_passphrase(
                confirm=False,
                message=(
                    _("This vault uses a different passphrase. Enter it to merge the passwords. "
                    "It is not sent.")
                ),
            )
            if secret is None:
                self._sync_note(_("Nothing was merged."))
                return
            try:
                _material, incoming = open_vault_bytes(secret, blob)
            except ValueError as exc:
                self._sync_note(str(exc))
                continue
            self._finish_merge(incoming)
            return

    def _backup_before(self, reason: str) -> None:
        try:
            backup_vault_file(reason=reason)
        except (OSError, ValueError):
            pass

    def _finish_merge(self, incoming: list[SavedPassword]) -> None:
        merged, splits = merge_saved(self.saved, incoming)
        self._backup_before("before-merge")
        self._commit_vault(merged)
        self._log_activity("receive_vault", added=max(len(merged) - len(self.saved), 0), renamed=splits)
        self.saved = merged
        self.locked = False
        self.show_section("saved")
        self._refresh_saved_rows()
        self._update_lock_button()
        if splits:
            extra = ngettext(
                " {splits} name differed, so both copies were kept.",
                " {splits} names differed, so both copies were kept.",
                splits,
            ).format(splits=splits)
        else:
            extra = ""
        self._sync_note(_("Passwords arrived. The passphrase was not sent.") + extra)


def _looks_like_recovery_key(secret: str) -> bool:
    """True for eight words, the shape of a recovery key. Touch ID and Windows Hello keep passphrases."""
    try:
        require_recovery_key(secret)
    except ValueError:
        return False
    return True
