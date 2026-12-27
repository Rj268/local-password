"""Two desktop windows with Sync over Wi-Fi turned on keep one vault in step over localhost."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import folder_sync
import page_sync
import password_app
import wifi_discovery
import wifi_sync
import wifi_sync_protocol
from tests.test_wifi_sync import Bus
from vault_model import SavedPassword
from vault_store import open_sealed_bytes

FAST_N = 2**14
PASSPHRASE = "correct horse battery"
NEW_PASSPHRASE = "another horse battery staple"


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class WifiSyncWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        password_app.install_styles(Gtk, Gdk)
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.homes = {name: root / name for name in ("laptop", "desktop")}
        self.material = password_app.new_vault_key(PASSPHRASE, password_app.new_recovery_key(), n=FAST_N)
        self.bus = Bus()
        self.windows: dict[str, password_app.PasswordWindow] = {}
        lists = {
            "laptop": [SavedPassword("Mail", "Synthetic-Mail-Value-42!")],
            "desktop": [SavedPassword("Bank", "Synthetic-Bank-Value-42!")],
        }
        for name in self.homes:
            with self.on(name):
                password_app.write_vault(self.material, lists[name], auto_backup=False)
                window = password_app.PasswordWindow(Gtk, Gdk)
                window.saved = password_app.items_from_same_vault(password_app.vault_path().read_bytes(), self.material)
                window.vault_key = self.material
                window.locked = False
                window._folder_sync_inline = True
                window._wifi_host = "127.0.0.1"
                self.windows[name] = window

    def tearDown(self) -> None:
        for name, window in self.windows.items():
            with self.on(name):
                window._stop_wifi_sync()
                window._cancel_pending_search()
                window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.directory.cleanup()

    @contextmanager
    def on(self, name: str):
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.homes[name])}):
            yield

    def test_nothing_is_merged_without_a_backup(self) -> None:
        with self.on("laptop"):
            sent = password_app.vault_path().read_bytes()
        other = password_app.new_vault_key(NEW_PASSPHRASE, password_app.new_recovery_key(), n=FAST_N)
        desktop = self.windows["desktop"]
        with self.on("desktop"), patch.object(page_sync, "backup_vault_file", side_effect=OSError("disk full")):
            before = password_app.vault_path().read_bytes()
            desktop._apply_received(sent)
            self.assertIn("so nothing was changed", desktop.sync_status.get_text())
            self.assertIn("so nothing was changed", desktop._use_other_passphrase(other))
            self.assertEqual(password_app.vault_path().read_bytes(), before)
        self.assertEqual([item.name for item in desktop.saved], ["Bank"])

    def turn_on(self, name: str) -> None:
        window = self.windows[name]
        with self.on(name), patch.object(wifi_discovery, "system_discovery", self.bus.member):
            window.wifi_sync_button.set_active(True)
            self.assertTrue(window._wifi_sync_on())
            self.assertIsNotNone(window._wifi_service)
            window._wifi_service.received = lambda _count: None  # Merged below, inside on().

    def copies(self, name: str) -> set[str]:
        with self.on(name):
            return {path.name for path in wifi_sync.wifi_folder().glob("*.lpsync")}

    def names(self, name: str) -> list[str]:
        return sorted(item.name for item in self.windows[name].saved)

    def test_turning_it_on_on_both_merges_the_vaults(self) -> None:
        self.turn_on("laptop")
        self.turn_on("desktop")
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not (
            len(self.copies("laptop")) == 2 and len(self.copies("desktop")) == 2
        ):
            time.sleep(0.1)
        self.assertEqual(len(self.copies("laptop")), 2)
        for name in self.windows:
            with self.on(name):
                self.assertTrue(self.windows[name].run_folder_sync(manual=True))
            self.assertEqual(self.names(name), ["Bank", "Mail"])
        with self.on("laptop"):
            status = self.windows["laptop"]._wifi_service.status()
        self.assertTrue(status.running)
        self.assertEqual(status.devices, 1)

    def test_locking_stops_it_and_turning_it_off_clears_the_setting(self) -> None:
        self.turn_on("laptop")
        window = self.windows["laptop"]
        with self.on("laptop"):
            service = window._wifi_service
            window._lock_saved()
            self.assertIsNone(window._wifi_service)
            self.assertEqual(service.key, b"")
            self.assertTrue(window._wifi_sync_on())
            window.vault_key = self.material
            self.assertIsNotNone(window._wifi_service)
            window.wifi_sync_button.set_active(False)
            self.assertIsNone(window._wifi_service)
            self.assertFalse(window._wifi_sync_on())
            self.assertEqual(folder_sync.load_settings().folder, "")

    def in_step(self) -> None:
        """Both windows on, each holding the other's copy and its logins."""
        self.turn_on("laptop")
        self.turn_on("desktop")
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and min(len(self.copies(name)) for name in self.windows) < 2:
            time.sleep(0.05)
        for name in self.windows:
            self.assertEqual(len(self.copies(name)), 2)
            with self.on(name):
                self.assertTrue(self.windows[name].run_folder_sync(manual=True))

    def opened_by(self, name: str, secret: str) -> list[str]:
        """Every file in this computer's data folder that [secret] opens."""
        found = []
        for path in sorted(self.homes[name].rglob("*")):
            if not path.is_file():
                continue
            try:
                open_sealed_bytes(secret, path.read_bytes())
            except ValueError:
                continue
            found.append(path.name)
        return found

    def change_passphrase(self, name: str) -> password_app.PasswordWindow:
        window = self.windows[name]
        with self.on(name), patch.object(
            window, "_prompt_passphrase", side_effect=[PASSPHRASE, NEW_PASSPHRASE]
        ), patch.object(window, "_confirm_recovery_key", return_value=True), patch.object(
            wifi_discovery, "system_discovery", self.bus.member
        ):
            window.on_change_passphrase()
        return window

    def test_after_a_passphrase_change_the_old_one_opens_nothing_here(self) -> None:
        self.in_step()
        with self.on("laptop"):
            password_app.backup_vault_file(reason="before-import")
            own = folder_sync.file_name(self.windows["laptop"].folder_settings.device)
        self.assertGreaterEqual(len(self.opened_by("laptop", PASSPHRASE)), 4, "the vault, a backup and two copies")
        old_service = self.windows["laptop"]._wifi_service
        laptop = self.change_passphrase("laptop")
        self.assertEqual(self.opened_by("laptop", PASSPHRASE), [])
        self.assertEqual(self.opened_by("laptop", NEW_PASSPHRASE), ["saved.vault", own])
        self.assertIsNot(laptop._wifi_service, old_service)
        self.assertEqual(laptop._wifi_service.key, wifi_sync_protocol.sync_key_for(laptop.vault_key))
        note = laptop.sync_status.get_text()
        self.assertIn("were deleted", note)
        self.assertIn("Receive vault on each of them", note)
        with self.on("laptop"):
            self.assertTrue(laptop.run_folder_sync(manual=True))
        self.assertEqual(self.names("laptop"), ["Bank", "Mail"])

    def test_a_copy_that_cannot_be_deleted_is_reported(self) -> None:
        self.in_step()
        unlink = Path.unlink

        def refuse(path: Path, *args, **kwargs) -> None:
            if path.suffix == ".lpsync":
                raise PermissionError(13, "in use")
            unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", refuse):
            laptop = self.change_passphrase("laptop")
        note = laptop.sync_status.get_text()
        self.assertIn("could not be deleted", note)
        self.assertIn(str(self.homes["laptop"]), note)
        self.assertEqual(len(self.opened_by("laptop", PASSPHRASE)), 1)

    def test_copies_an_earlier_version_left_go_at_the_next_unlock(self) -> None:
        old = password_app.new_vault_key(PASSPHRASE, password_app.new_recovery_key(), n=FAST_N)
        window = self.windows["laptop"]
        with self.on("laptop"):
            folder = wifi_sync.wifi_folder()
            folder.mkdir()
            for device, material in (("c" * 16, old), ("d" * 16, self.material)):
                folder_sync.sync_folder(
                    folder, folder_sync.SyncSettings(str(folder), device, ""), material, window.saved
                )
            (folder / f".{folder_sync.file_name('e' * 16)}.tmp").write_bytes(b"half a copy")
            window._lock_saved()
            window.vault_key = self.material
            self.assertEqual([path.name for path in folder.iterdir()], [folder_sync.file_name("d" * 16)])

    def test_receive_vault_takes_over_a_passphrase_changed_on_the_other_device(self) -> None:
        self.in_step()
        laptop = self.change_passphrase("laptop")
        with self.on("laptop"):
            sent = password_app.vault_path().read_bytes()
        desktop = self.windows["desktop"]

        def receive(answer) -> None:
            with self.on("desktop"), patch.object(
                desktop, "_prompt_passphrase", return_value=NEW_PASSPHRASE
            ), patch.object(self.gtk.MessageDialog, "run", return_value=answer), patch.object(
                wifi_discovery, "system_discovery", self.bus.member
            ):
                desktop._apply_received(sent)

        receive(self.gtk.ResponseType.CANCEL)
        self.assertIs(desktop.vault_key, self.material, "nothing changes without a yes")
        self.assertIn("saved.vault", self.opened_by("desktop", PASSPHRASE))

        receive(self.gtk.ResponseType.OK)
        self.assertEqual(desktop.vault_key.key, laptop.vault_key.key)
        self.assertEqual(desktop._wifi_service.key, laptop._wifi_service.key, "they find each other again")
        self.assertIn("now opens with the other device's passphrase", desktop.sync_status.get_text())
        self.assertIn("saved.vault", self.opened_by("desktop", NEW_PASSPHRASE))
        left = self.opened_by("desktop", PASSPHRASE)
        self.assertTrue(all(name.startswith("saved-") for name in left), "only backups, as the dialog says")
        self.assertEqual(self.names("desktop"), ["Bank", "Mail"])

    def test_choosing_a_sync_folder_turns_it_off(self) -> None:
        self.turn_on("laptop")
        window = self.windows["laptop"]
        folder = Path(self.directory.name) / "Shared"
        folder.mkdir()
        with self.on("laptop"):
            window.use_sync_folder(folder)
            self.assertIsNone(window._wifi_service)
            self.assertFalse(window.wifi_sync_button.get_active())
            self.assertEqual(Path(window.folder_settings.folder), folder.resolve())


if __name__ == "__main__":
    unittest.main()
