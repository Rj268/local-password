"""Two desktop windows, each with its own data folder, kept in step through one sync folder."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import folder_sync as sync
import password_app
from tests.test_folder_sync import Device
from vault_model import SavedPassword, with_changed_password

FAST_N = 2**14
PASSPHRASE = "correct horse battery"
OTHER_PASSPHRASE = "another horse battery staple"


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class FolderSyncWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        self.gdk = Gdk
        password_app.install_styles(Gtk, Gdk)
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.folder = root / "Sync"
        self.folder.mkdir()
        self.homes = {name: root / name for name in ("laptop", "desktop")}
        self.material = password_app.new_vault_key(PASSPHRASE, password_app.new_recovery_key(), n=FAST_N)
        self.windows: dict[str, password_app.PasswordWindow] = {}
        start = [SavedPassword("Mail", "Synthetic-Mail-Value-42!"), SavedPassword("Bank", "Synthetic-Bank-Value-42!")]
        for name in self.homes:
            with self.on(name):
                password_app.write_vault(self.material, start, auto_backup=False)
                window = password_app.PasswordWindow(Gtk, Gdk)
                window.saved = password_app.items_from_same_vault(password_app.vault_path().read_bytes(), self.material)
                window.vault_key = self.material
                window.locked = False
                window.show_section("saved")
                window._folder_sync_inline = True
                self.windows[name] = window

    def tearDown(self) -> None:
        for window in self.windows.values():
            window._cancel_pending_search()
            window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.directory.cleanup()

    @contextmanager
    def on(self, name: str):
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.homes[name])}):
            yield

    def sync(self, name: str) -> password_app.PasswordWindow:
        window = self.windows[name]
        with self.on(name):
            self.assertTrue(window.run_folder_sync(manual=True))
        return window

    def stored(self, name: str, material=None) -> dict[str, SavedPassword]:
        with self.on(name):
            blob = password_app.vault_path().read_bytes()
        items = password_app.items_from_same_vault(blob, material or self.material)
        return {item.name: item for item in items}

    def start_syncing(self, *names: str) -> None:
        for name in names:
            with self.on(name):
                self.windows[name].use_sync_folder(self.folder)

    def test_edits_and_deletions_reach_the_other_window_and_its_vault(self) -> None:
        self.start_syncing("laptop", "desktop")
        laptop, desktop = self.windows["laptop"], self.windows["desktop"]
        self.assertEqual(len(list(self.folder.glob("*.lpsync"))), 2)
        self.assertIn(str(self.folder.resolve()), laptop.folder_path_label.get_text())

        with self.on("laptop"):
            laptop.on_toggle_favorite(next(item for item in laptop.saved if item.name == "Mail"))
        self.sync("laptop")
        self.sync("desktop")
        self.assertTrue(next(item for item in desktop.saved if item.name == "Mail").favorite)
        self.assertTrue(self.stored("desktop")["Mail"].favorite)
        self.assertIn("Synced with 1 other device", desktop.folder_status.get_text())

        with self.on("desktop"), patch.object(desktop, "_confirm_remove", return_value=True):
            desktop.on_remove("Bank")
        self.sync("desktop")
        self.sync("laptop")
        self.assertEqual(sorted(item.name for item in laptop.saved), ["Mail"])
        self.assertEqual(sorted(self.stored("laptop")), ["Mail"])
        self.assertIn("removed 1", laptop.folder_status.get_text())

    def test_a_login_removed_there_and_changed_here_is_kept_and_both_windows_say_so(self) -> None:
        self.start_syncing("laptop", "desktop")
        laptop, desktop = self.windows["laptop"], self.windows["desktop"]
        with self.on("desktop"):
            desktop.saved = [with_changed_password(item, "New-Bank-Value-42!") if item.name == "Bank" else item
                             for item in desktop.saved]
            desktop._commit_vault(desktop.saved)
        with self.on("laptop"), patch.object(laptop, "_confirm_remove", return_value=True):
            laptop.on_remove("Bank")
        self.sync("laptop")
        for window, name in ((desktop, "desktop"), (laptop, "laptop")):
            self.sync(name)
            self.assertEqual(self.stored(name)["Bank"].password, "New-Bank-Value-42!")
            self.assertIn("1 entry removed on one device was changed on another, so it was kept.",
                          window.folder_status.get_text())
        self.sync("desktop")
        self.assertNotIn("so it was kept", desktop.folder_status.get_text())

    def test_settings_live_beside_the_vault_and_survive_a_restart(self) -> None:
        self.start_syncing("laptop")
        with self.on("laptop"):
            path = sync.settings_path()
            self.assertEqual(path.parent, password_app.vault_path().parent)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            reopened = password_app.PasswordWindow(self.gtk, self.gdk)
        try:
            self.assertEqual(reopened.folder_settings, self.windows["laptop"].folder_settings)
            self.assertTrue(reopened.sync_now_button.get_sensitive())
        finally:
            reopened._cancel_pending_search()
            reopened.window.destroy()

    def test_a_failed_save_does_not_turn_the_other_devices_entries_into_deletions(self) -> None:
        self.start_syncing("laptop")
        laptop = self.windows["laptop"]
        phone = Device(self.folder, self.material, list(laptop.saved))
        phone.sync(1)
        phone.put(SavedPassword("Shop", "Synthetic-Shop-Value-42!", modified="2026-12-01T00:00:05Z"))
        phone.sync(6)

        with self.on("laptop"), patch.object(laptop, "_commit_vault", side_effect=OSError):
            self.assertTrue(laptop.run_folder_sync(manual=True))
        self.assertIn("Could not save the synced passwords", laptop.folder_status.get_text())
        self.assertNotIn("Shop", [item.name for item in laptop.saved])

        self.sync("laptop")
        self.assertIn("Shop", self.stored("laptop"))
        phone.sync(20)
        self.assertIsNotNone(phone.entry("Shop"), "the phone keeps the entry the laptop failed to save")

    def test_a_replaced_vault_merges_with_the_folder_instead_of_deleting(self) -> None:
        self.start_syncing("laptop", "desktop")
        laptop = self.windows["laptop"]
        with self.on("laptop"):
            laptop._forget_folder_base()
            laptop._commit_vault([item for item in laptop.saved if item.name == "Mail"])
            laptop.saved = [item for item in laptop.saved if item.name == "Mail"]
        self.sync("laptop")
        self.sync("desktop")
        self.assertEqual(sorted(self.stored("laptop")), ["Bank", "Mail"])
        self.assertEqual(sorted(item.name for item in self.windows["desktop"].saved), ["Bank", "Mail"])
        self.assertEqual(len(list(self.folder.glob("*.lpsync"))), 2)

    def test_joining_a_device_with_another_passphrase(self) -> None:
        other = password_app.new_vault_key(OTHER_PASSPHRASE, password_app.new_recovery_key(), n=FAST_N)
        phone = Device(self.folder, other, [SavedPassword("Router", "Synthetic-Router-Value-42!")])
        phone.sync(1)
        self.start_syncing("laptop")
        laptop = self.windows["laptop"]
        self.assertIn("1 device uses a different passphrase", laptop.folder_status.get_text())
        self.assertTrue(laptop.join_device_button.get_visible())
        self.assertNotIn("Router", [item.name for item in laptop.saved])

        with self.on("laptop"), patch.object(laptop, "_prompt_passphrase", return_value="wrong horse battery staple"):
            laptop.on_join_other_device()
        self.assertIn("did not open", laptop.folder_status.get_text())
        self.assertIs(laptop.vault_key, self.material)

        confirm = patch.object(self.gtk.MessageDialog, "run", return_value=self.gtk.ResponseType.OK)
        with self.on("laptop"), patch.object(laptop, "_prompt_passphrase", return_value=OTHER_PASSPHRASE), confirm:
            laptop.on_join_other_device()
        self.assertEqual(laptop.vault_key.key, other.key)
        self.assertEqual(sorted(item.name for item in laptop.saved), ["Bank", "Mail", "Router"])
        with self.on("laptop"):
            _material, items = password_app.open_vault(OTHER_PASSPHRASE)
        self.assertEqual(sorted(item.name for item in items), ["Bank", "Mail", "Router"])
        self.assertFalse(laptop.join_device_button.get_visible())
        self.assertEqual(len(list(self.folder.glob("*.lpsync"))), 2, "the old-key file was replaced, not left behind")
        phone.sync(30)
        self.assertEqual(phone.names(), ["Bank", "Mail", "Router"])

    def change_passphrase(self, name: str) -> password_app.PasswordWindow:
        window = self.windows[name]
        with self.on(name), patch.object(
            window, "_prompt_passphrase", side_effect=[PASSPHRASE, OTHER_PASSPHRASE]
        ), patch.object(window, "_confirm_recovery_key", return_value=True):
            window.on_change_passphrase()
        return window

    def test_a_login_removed_before_a_passphrase_change_stays_removed(self) -> None:
        self.start_syncing("laptop", "desktop")
        self.sync("laptop")
        laptop, desktop = self.windows["laptop"], self.windows["desktop"]
        with self.on("laptop"), patch.object(laptop, "_confirm_remove", return_value=True):
            laptop.on_remove("Bank")
        self.sync("laptop")
        # The desktop has not synced since. The passphrase changes, and the desktop takes it over.
        self.change_passphrase("laptop")
        device = laptop.folder_settings.device
        blob = (self.folder / sync.file_name(device)).read_bytes()
        self.assertIsNone(sync.same_key_bytes(blob, self.material), "the old key no longer opens this computer's file")
        self.assertIn("the old passphrase still opens each other device's file", laptop.sync_status.get_text())
        self.sync("laptop")
        self.assertEqual(laptop.folder_settings.device, device)
        self.sync("desktop")
        self.assertIn("1 device uses a different passphrase", desktop.folder_status.get_text())
        confirm = patch.object(self.gtk.MessageDialog, "run", return_value=self.gtk.ResponseType.OK)
        with self.on("desktop"), patch.object(desktop, "_prompt_passphrase", return_value=OTHER_PASSPHRASE), confirm:
            desktop.on_join_other_device()
        self.sync("laptop")
        for window in (laptop, desktop):
            self.assertEqual([item.name for item in window.saved], ["Mail"])
            self.assertNotIn("different passphrase", window.folder_status.get_text())

    def test_manage_devices_removes_a_file_only_the_old_passphrase_opens(self) -> None:
        self.start_syncing("laptop", "desktop")
        self.sync("laptop")
        laptop = self.change_passphrase("laptop")
        self.sync("laptop")
        lost = self.windows["desktop"].folder_settings.device
        self.assertEqual(laptop.folder_outcome.locked, (lost,))
        title = laptop.device_title(lost, "")
        seen: dict[str, list[str]] = {}

        def widgets(widget, kind) -> list:
            found = [widget] if isinstance(widget, kind) else []
            if isinstance(widget, self.gtk.Container):
                for child in widget.get_children():
                    found.extend(widgets(child, kind))
            return found

        def run(dialog):
            content = dialog.get_content_area()
            seen["before"] = [label.get_text() for label in widgets(content, self.gtk.Label)]
            remove = [button for button in widgets(content, self.gtk.Button) if button.get_label() == "Remove"]
            self.assertEqual(len(remove), 1)
            remove[0].clicked()
            seen["after"] = [label.get_text() for label in widgets(content, self.gtk.Label)]
            return self.gtk.ResponseType.CLOSE

        with self.on("laptop"), patch.object(self.gtk.Dialog, "run", run), patch.object(
            self.gtk.MessageDialog, "run", return_value=self.gtk.ResponseType.OK
        ):
            laptop.on_manage_devices()
        self.assertIn(title, seen["before"])
        self.assertIn("Uses another passphrase, so its passwords are not read.", seen["before"])
        self.assertNotIn(title, seen["after"])
        self.assertTrue(any("no longer in the sync folder" in text for text in seen["after"]))
        self.assertEqual(
            [path.name for path in self.folder.iterdir()], [sync.file_name(laptop.folder_settings.device)]
        )
        self.assertNotIn("different passphrase", laptop.folder_status.get_text())
        # A device still in use writes its file again, and keeps its logins.
        self.sync("desktop")
        self.assertTrue((self.folder / sync.file_name(lost)).exists())
        self.assertEqual(sorted(self.stored("desktop")), ["Bank", "Mail"])

    def test_a_computer_with_no_vault_joins_the_other_devices(self) -> None:
        self.start_syncing("laptop", "desktop")
        tablet_home = Path(self.directory.name) / "tablet"
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(tablet_home)}):
            tablet = password_app.PasswordWindow(self.gtk, self.gdk)
            tablet._folder_sync_inline = True
            self.windows["tablet"] = tablet
            tablet.show_section("dashboard")
            self.assertTrue(tablet.dashboard_join.get_visible())

            def typed(secret: str):
                def prompt(*, attempt, **_kwargs):
                    try:
                        attempt(secret)
                    except ValueError as exc:
                        tablet.status.set_text(str(exc))
                        return None
                    return secret
                return prompt

            with patch.object(tablet, "_prompt_passphrase", side_effect=typed("wrong horse battery staple")):
                self.assertFalse(tablet.join_sync_folder(self.folder))
            self.assertFalse(password_app.vault_path().exists())
            self.assertIn("Nothing was changed", tablet.folder_status.get_text())

            with patch.object(tablet, "_prompt_passphrase", side_effect=typed(PASSPHRASE)), \
                    patch.object(tablet, "_offer_biometrics") as offer:
                self.assertTrue(tablet.join_sync_folder(self.folder))
            offer.assert_called_once_with(PASSPHRASE)
            self.assertEqual(tablet.vault_key.key, self.material.key)
            self.assertEqual(sorted(item.name for item in tablet.saved), ["Bank", "Mail"])
            self.assertIn("2 logins came from them", tablet.folder_status.get_text())
            _material, items = password_app.open_vault(PASSPHRASE)
            self.assertEqual(sorted(item.name for item in items), ["Bank", "Mail"])
            self.assertFalse(tablet.dashboard_join.get_visible())
            self.assertTrue(tablet.run_folder_sync(manual=True))
        self.assertEqual(len(list(self.folder.glob("*.lpsync"))), 3)
        with self.on("laptop"):
            self.windows["laptop"].saved = self.windows["laptop"].saved + [
                SavedPassword("Shop", "Synthetic-Shop-Value-42!")]
            self.windows["laptop"]._commit_vault(self.windows["laptop"].saved)
        self.sync("laptop")
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(tablet_home)}):
            self.assertTrue(tablet.run_folder_sync(manual=True))
        self.assertEqual(sorted(item.name for item in tablet.saved), ["Bank", "Mail", "Shop"])

    def test_join_needs_a_folder_another_device_synced_to(self) -> None:
        empty = Path(self.directory.name) / "Empty"
        empty.mkdir()
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(self.directory.name) / "tablet")}):
            tablet = password_app.PasswordWindow(self.gtk, self.gdk)
            self.windows["tablet"] = tablet
            with patch.object(tablet, "_prompt_passphrase") as prompt:
                self.assertFalse(tablet.join_sync_folder(empty))
            prompt.assert_not_called()
            self.assertIn("No other device has synced", tablet.folder_status.get_text())
        # A computer that already has a vault syncs it instead of joining.
        with self.on("laptop"):
            self.assertFalse(self.windows["laptop"].join_sync_folder(self.folder))
        self.assertIn("already has a vault", self.windows["laptop"].folder_status.get_text())

    def test_manage_devices_lists_the_other_device_and_removes_it(self) -> None:
        self.start_syncing("laptop", "desktop")
        self.sync("laptop")
        laptop = self.windows["laptop"]
        desktop_id = self.windows["desktop"].folder_settings.device
        self.assertIn("Synced with 1 other device", laptop.folder_status.get_text())
        self.assertIs(laptop.manage_devices_button.get_parent(), laptop.sync_now_button.get_parent())
        seen: dict[str, list[str]] = {}

        def texts(widget) -> list[str]:
            out = []
            if isinstance(widget, self.gtk.Label):
                out.append(widget.get_text())
            if isinstance(widget, self.gtk.Container):
                for child in widget.get_children():
                    out.extend(texts(child))
            return out

        def buttons(widget) -> list:
            found = [widget] if isinstance(widget, self.gtk.Button) else []
            if isinstance(widget, self.gtk.Container):
                for child in widget.get_children():
                    found.extend(buttons(child))
            return found

        def run(dialog):
            seen["before"] = texts(dialog.get_content_area())
            remove = [button for button in buttons(dialog.get_content_area()) if button.get_label() == "Remove"]
            self.assertEqual(len(remove), 1)
            remove[0].clicked()
            seen["after"] = texts(dialog.get_content_area())
            return self.gtk.ResponseType.CLOSE

        with self.on("laptop"), patch.object(self.gtk.Dialog, "run", run), patch.object(
            self.gtk.MessageDialog, "run", return_value=self.gtk.ResponseType.OK
        ):
            laptop.on_manage_devices()
        kind = laptop.device_title(desktop_id, sync.this_device_kind())
        self.assertIn(kind, seen["before"])
        self.assertTrue(any(text.startswith("This computer · ") for text in seen["before"]))
        self.assertNotIn(kind, seen["after"])
        self.assertTrue(any("was removed" in text for text in seen["after"]))
        self.assertFalse((self.folder / sync.file_name(desktop_id)).exists())
        self.assertEqual(laptop._pending_forget, {})
        self.assertIn("No other device", laptop.folder_status.get_text())
        self.assertEqual(sorted(item.name for item in laptop.saved), ["Bank", "Mail"])

    def test_automatic_sync_waits_for_an_open_dialog(self) -> None:
        self.start_syncing("laptop")
        laptop = self.windows["laptop"]
        dialog = self.gtk.Window(title="Edit")
        dialog.set_modal(True)
        dialog.set_transient_for(laptop.window)
        dialog.show()
        try:
            with self.on("laptop"):
                self.assertFalse(laptop.run_folder_sync())
                self.assertTrue(laptop.run_folder_sync(manual=True))
        finally:
            dialog.destroy()
        with self.on("laptop"):
            self.assertTrue(laptop.run_folder_sync())

    def test_saving_schedules_a_sync(self) -> None:
        self.start_syncing("laptop")
        laptop = self.windows["laptop"]
        with self.on("laptop"):
            laptop.on_toggle_favorite(next(item for item in laptop.saved if item.name == "Bank"))
            self.assertTrue(laptop._folder_sync_source)
            with patch.object(laptop, "run_folder_sync") as run:
                deadline = time.monotonic() + 5
                while not run.called and time.monotonic() < deadline:
                    self.gtk.main_iteration_do(False)
                    time.sleep(0.02)
            run.assert_called_once_with()

    def test_locked_vault_and_turning_sync_off(self) -> None:
        self.start_syncing("laptop")
        laptop = self.windows["laptop"]
        own = self.folder / sync.file_name(laptop.folder_settings.device)
        self.assertTrue(own.is_file())
        with self.on("laptop"):
            laptop._lock_saved()
            self.assertFalse(laptop.run_folder_sync(manual=True))
            laptop.on_turn_off_folder_sync()
            self.assertEqual(sync.load_settings().folder, "")
        self.assertFalse(laptop.sync_now_button.get_sensitive())
        self.assertFalse(laptop._folder_timer_source)
        self.assertTrue(own.is_file(), "turning sync off leaves the other devices' copy of this device")
        self.assertIn(own.name, laptop.folder_status.get_text())

    def drop_scheduled_syncs(self) -> None:
        """Cancel the syncs that edits scheduled 300 ms ahead; these tests run each sync themselves.

        One window's timer must not fire while the test speaks for the other device: it would
        run with the other device's files, and through any patched folder_sync function.
        """
        from gi.repository import GLib

        for window in self.windows.values():
            if window._folder_sync_source:
                GLib.source_remove(window._folder_sync_source)
                window._folder_sync_source = 0

    def settle(self, window: password_app.PasswordWindow) -> None:
        deadline = time.monotonic() + 20
        while window._folder_syncing and time.monotonic() < deadline:
            self.gtk.main_iteration_do(False)
            time.sleep(0.01)
        self.assertFalse(window._folder_syncing, "the sync worker finished")

    def test_sync_runs_on_a_worker_thread_and_applies_on_the_gtk_thread(self) -> None:
        self.start_syncing("laptop", "desktop")
        laptop, desktop = self.windows["laptop"], self.windows["desktop"]
        with self.on("laptop"):
            laptop.on_toggle_favorite(next(item for item in laptop.saved if item.name == "Mail"))
        self.sync("laptop")
        self.drop_scheduled_syncs()
        desktop._folder_sync_inline = False
        threads: list[str] = []
        real = sync.plan_sync

        def spy(*args, **kwargs):
            import threading

            threads.append(threading.current_thread().name)
            return real(*args, **kwargs)

        with self.on("desktop"), patch.object(sync, "plan_sync", side_effect=spy):
            self.assertTrue(desktop.run_folder_sync(manual=True))
            self.assertFalse(desktop.run_folder_sync(manual=True), "one sync at a time")
            self.settle(desktop)
        self.assertEqual(threads, ["folder-sync"])
        self.assertTrue(next(item for item in desktop.saved if item.name == "Mail").favorite)
        self.assertTrue(self.stored("desktop")["Mail"].favorite)

    def test_an_edit_while_the_worker_runs_is_kept(self) -> None:
        self.start_syncing("laptop", "desktop")
        laptop, desktop = self.windows["laptop"], self.windows["desktop"]
        with self.on("laptop"):
            laptop.on_toggle_favorite(next(item for item in laptop.saved if item.name == "Mail"))
        self.sync("laptop")
        self.drop_scheduled_syncs()
        desktop._folder_sync_inline = False
        real = sync.plan_sync
        own = self.folder / sync.file_name(desktop.folder_settings.device)
        before = own.read_bytes()

        edited = threading.Event()

        def edit_then_sync(*args, **kwargs):
            result = real(*args, **kwargs)
            if threading.current_thread().name != "folder-sync":
                return result
            # An edit lands on the GTK thread before the result is applied. The worker waits
            # for it rather than sleeping, so a busy main loop on a slow runner cannot reorder them.
            from gi.repository import GLib

            def edit() -> bool:
                desktop.on_toggle_favorite(next(item for item in desktop.saved if item.name == "Bank"))
                edited.set()
                return False

            GLib.idle_add(edit)
            self.assertTrue(edited.wait(20), "the edit ran on the GTK thread")
            return result

        with self.on("desktop"), patch.object(sync, "plan_sync", side_effect=edit_then_sync):
            desktop.run_folder_sync(manual=True)
            self.settle(desktop)
        self.assertTrue(self.stored("desktop")["Bank"].favorite, "the edit made during the sync was saved")
        self.assertEqual(own.read_bytes(), before, "the stale merge was not published")
        desktop._folder_sync_inline = True
        if desktop._folder_sync_source:
            from gi.repository import GLib

            GLib.source_remove(desktop._folder_sync_source)
            desktop._folder_sync_source = 0
        self.sync("desktop")
        stored = self.stored("desktop")
        self.assertTrue(stored["Bank"].favorite and stored["Mail"].favorite, "the next run merges both")

    def test_a_dialog_opened_during_the_sync_holds_the_result_back(self) -> None:
        self.start_syncing("laptop", "desktop")
        laptop, desktop = self.windows["laptop"], self.windows["desktop"]
        with self.on("laptop"):
            laptop.on_toggle_favorite(next(item for item in laptop.saved if item.name == "Mail"))
        self.sync("laptop")
        self.drop_scheduled_syncs()
        desktop._folder_sync_inline = False
        dialog = self.gtk.Window(title="Edit")
        dialog.set_modal(True)
        dialog.set_transient_for(desktop.window)
        with self.on("desktop"):
            desktop.run_folder_sync(manual=True)
            dialog.show()
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                self.gtk.main_iteration_do(False)
                time.sleep(0.01)
            self.assertTrue(desktop._folder_syncing, "held back while the dialog is open")
            self.assertFalse(next(item for item in desktop.saved if item.name == "Mail").favorite)
            dialog.destroy()
            self.settle(desktop)
        self.assertTrue(next(item for item in desktop.saved if item.name == "Mail").favorite)

    def test_locking_while_the_worker_runs_discards_its_result(self) -> None:
        self.start_syncing("laptop", "desktop")
        laptop, desktop = self.windows["laptop"], self.windows["desktop"]
        with self.on("laptop"):
            laptop.on_toggle_favorite(next(item for item in laptop.saved if item.name == "Mail"))
        self.sync("laptop")
        self.drop_scheduled_syncs()
        desktop._folder_sync_inline = False
        with self.on("desktop"):
            desktop.run_folder_sync(manual=True)
            desktop._lock_saved()
            self.settle(desktop)
        self.assertEqual(desktop.saved, [])
        self.assertFalse(self.stored("desktop")["Mail"].favorite, "nothing was written after the lock")

    def test_unchanged_peer_files_are_not_opened_again(self) -> None:
        self.start_syncing("laptop", "desktop")
        laptop = self.windows["laptop"]
        with self.on("desktop"), patch.object(sync, "same_key_bytes", wraps=sync.same_key_bytes) as opened:
            self.sync("desktop")
            self.sync("desktop")
        # Each run opens this device's own file; the laptop's unchanged file was read
        # once when sync started and comes from the cache since.
        self.assertEqual(opened.call_count, 2)
        with self.on("laptop"):
            laptop.on_toggle_favorite(next(item for item in laptop.saved if item.name == "Bank"))
        self.sync("laptop")
        self.sync("desktop")
        self.assertTrue(self.stored("desktop")["Bank"].favorite, "a changed peer file is read again")

    def test_the_vault_folder_itself_is_refused(self) -> None:
        laptop = self.windows["laptop"]
        with self.on("laptop"):
            laptop.use_sync_folder(password_app.vault_path().parent)
            self.assertEqual(sync.load_settings().folder, "")
        self.assertIn("not the folder that holds the vault", laptop.folder_status.get_text())

    def test_a_missing_folder_is_reported(self) -> None:
        self.start_syncing("laptop")
        self.folder.rename(self.folder.with_name("Moved"))
        self.sync("laptop")
        self.assertIn("The sync folder is missing", self.windows["laptop"].folder_status.get_text())


if __name__ == "__main__":
    unittest.main()
