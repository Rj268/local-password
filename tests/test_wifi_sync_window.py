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
import password_app
import wifi_discovery
import wifi_sync
from tests.test_wifi_sync import Bus
from vault_model import SavedPassword

FAST_N = 2**14
PASSPHRASE = "correct horse battery"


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
