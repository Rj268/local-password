"""Danger zone: deleting the vault leaves nothing of it on this computer."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import folder_sync
import preferences
import vault_store
import wifi_sync
from vault_model import SavedPassword

PASSPHRASE = "correct horse battery staple"
try:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    HAS_DISPLAY = Gdk.Display.get_default() is not None
except (ImportError, ValueError):
    HAS_DISPLAY = False


class _Home(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {"XDG_DATA_HOME": directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        folder = patch("vault_store.data_directory", return_value=Path(directory.name))
        folder.start()
        self.addCleanup(folder.stop)
        settings = patch("preferences.data_directory", return_value=Path(directory.name))
        settings.start()
        self.addCleanup(settings.stop)
        self.path = vault_store.vault_path()
        self.path.parent.mkdir(parents=True)
        self.key = vault_store.new_vault_key(PASSPHRASE, vault_store.new_recovery_key(), n=2**14)
        vault_store.write_vault(self.key, [SavedPassword("Bank", "secret")])
        vault_store.backup_vault_file(reason="before-import")

    def left(self) -> list[str]:
        return sorted(
            str(found.relative_to(self.path.parent)) for found in self.path.parent.rglob("*")
            if found.is_file() and found.suffix != ".lock"
        )


class DeleteVaultTests(_Home):
    def test_the_vault_its_backups_and_unfinished_files_go(self) -> None:
        (self.path.parent / ".vault-abc.tmp").write_bytes(b"part of a vault")
        (self.path.parent / "saved.txt").write_text("Bank\tsecret\n", encoding="utf-8")
        self.assertTrue(vault_store.list_vault_backups())
        vault_store.delete_vault()
        self.assertEqual(self.left(), [])

    def test_other_files_stay(self) -> None:
        mine = self.path.parent / "backups" / "my own notes.txt"
        mine.write_text("keep", encoding="utf-8")
        vault_store.delete_vault()
        self.assertEqual(self.left(), [os.path.join("backups", "my own notes.txt")])

    def test_a_backup_that_cannot_be_deleted_leaves_the_vault(self) -> None:
        with patch.object(Path, "unlink", side_effect=PermissionError), self.assertRaises(OSError):
            vault_store.delete_vault()
        self.assertTrue(self.path.is_file())

    def test_deleting_twice_is_fine(self) -> None:
        vault_store.delete_vault()
        vault_store.delete_vault()

    @unittest.skipIf(os.name == "nt", "symbolic links need rights on Windows")
    def test_a_link_is_refused_and_its_target_kept(self) -> None:
        target = self.path.with_name("elsewhere")
        self.path.rename(target)
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            vault_store.delete_vault()
        self.assertTrue(target.is_file())


@unittest.skipUnless(HAS_DISPLAY, "needs a display")
class DangerZoneWindowTests(_Home):
    def setUp(self) -> None:
        super().setUp()
        import password_app

        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.addCleanup(self.window.window.destroy)
        self.window.vault_key = self.key
        self.window.saved = [SavedPassword("Bank", "secret")]
        self.window.locked = False

    def type_and_answer(self, typed: str, response) -> tuple[bool, bool]:
        """Type [typed], answer [response]; returns (what the window decided, was Delete enabled)."""
        seen = {}

        def run(_dialog):
            self.window.delete_vault_entry.set_text(typed)
            seen["enabled"] = self.window.delete_vault_confirm.get_sensitive()
            return response

        with patch.object(Gtk.Dialog, "run", run):
            return self.window._confirm_delete_vault(), seen["enabled"]

    def test_it_is_the_last_thing_in_settings(self) -> None:
        zone = self.window.delete_vault_button.get_parent()
        self.assertIs(zone.get_parent().get_children()[-1], zone)

    def test_delete_needs_the_word(self) -> None:
        self.assertEqual(self.type_and_answer("", Gtk.ResponseType.OK), (False, False))
        self.assertEqual(self.type_and_answer("yes", Gtk.ResponseType.OK), (False, False))
        self.assertEqual(self.type_and_answer(" delete ", Gtk.ResponseType.OK), (True, True))
        self.assertEqual(self.type_and_answer("DELETE", Gtk.ResponseType.CANCEL), (False, True))

    def test_cancel_changes_nothing(self) -> None:
        with patch.object(self.window, "_confirm_delete_vault", return_value=False):
            self.window.on_delete_vault()
        self.assertTrue(self.path.is_file())
        self.assertIsNotNone(self.window.vault_key)

    def test_deleting_returns_to_no_vault_yet(self) -> None:
        w = self.window
        shared = self.path.parent.parent / "shared"
        shared.mkdir()
        wifi = wifi_sync.wifi_folder()
        wifi.mkdir()
        (wifi / folder_sync.file_name("0" * 16)).write_bytes(b"copy")
        w._store_folder_settings(folder_sync.SyncSettings(str(shared), "1" * 16, "2026-01-01T00:00:00Z"))
        exported = shared / folder_sync.file_name("1" * 16)
        exported.write_bytes(b"this device's shared copy")
        preferences.store_onboarding_done()
        w._last_used_pending = True  # A late save must not bring the vault back.
        with patch.object(w, "_confirm_delete_vault", return_value=True), patch.object(w, "_show_notice") as notice:
            w.on_delete_vault()
        self.assertIn("was deleted", notice.call_args.args[0])
        self.assertFalse(self.path.exists())
        self.assertEqual(vault_store.list_vault_backups(), [])
        self.assertEqual(list(wifi.iterdir()), [])
        self.assertFalse(preferences.load_onboarding_done())
        self.assertIsNone(w.vault_key)
        self.assertEqual(w.saved, [])
        self.assertFalse(w.locked)
        self.assertEqual(w.vault_status.get_text(), "No vault yet")
        self.assertEqual(folder_sync.load_settings(), folder_sync.SyncSettings())
        self.assertTrue(exported.is_file())  # Other devices may still need it.

    def test_nothing_to_delete_says_so(self) -> None:
        vault_store.delete_vault()
        with patch.object(self.window, "_confirm_delete_vault") as asked, \
             patch.object(self.window, "_show_notice") as notice:
            self.window.on_delete_vault()
        asked.assert_not_called()
        self.assertIn("no vault", notice.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
