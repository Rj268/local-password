from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import page_sync
import password_app

# Header rows as each manager writes them; the data rows are synthetic.
MANAGER_EXPORTS = {
    "Chrome": (
        "name,url,username,password,note\n"
        "Example,https://example.com/login,ada@example.com,Fixture-Pass-1,Work account\n"
    ),
    "Microsoft Edge": (
        "name,url,username,password,note\n"
        "Example,https://example.com/login,ada@example.com,Fixture-Pass-1,Work account\n"
    ),
    "Firefox": (
        '"url","username","password","httpRealm","formActionOrigin","guid","timeCreated","timeLastUsed","timePasswordChanged"\n'
        '"https://example.com","ada@example.com","Fixture-Pass-1",,"https://example.com","{0}","1","1","1"\n'
    ),
    "Bitwarden": (
        "folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp\n"
        "Work,1,login,Example,Work account,,0,https://example.com/login,ada@example.com,Fixture-Pass-1,\n"
    ),
    "1Password": (
        "Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes\n"
        "Example,https://example.com/login,ada@example.com,Fixture-Pass-1,,false,false,,Work account\n"
    ),
    "LastPass": (
        "url,username,password,totp,extra,name,grouping,fav\n"
        "https://example.com/login,ada@example.com,Fixture-Pass-1,,Work account,Example,Work,0\n"
    ),
    "KeePassXC": (
        '"Group","Title","Username","Password","URL","Notes","TOTP","Icon","Last Modified","Created"\n'
        '"Work","Example","ada@example.com","Fixture-Pass-1","https://example.com/login","Work account","","0","2026-01-01T00:00:00Z","2026-01-01T00:00:00Z"\n'
    ),
}


class ManagerExportTests(unittest.TestCase):
    def test_every_listed_manager_has_a_fixture(self) -> None:
        listed = {manager for manager, _steps, _url in password_app.CSV_EXPORT_STEPS}
        self.assertEqual(listed, set(MANAGER_EXPORTS))

    def test_each_manager_export_imports_its_fields(self) -> None:
        for manager, text in MANAGER_EXPORTS.items():
            with self.subTest(manager=manager):
                [item] = password_app.parse_password_csv(text)
                self.assertEqual(item.password, "Fixture-Pass-1")
                self.assertEqual(item.username, "ada@example.com")
                self.assertTrue(item.url.startswith("https://example.com"))
                if manager == "Firefox":
                    self.assertEqual(item.name, "https://example.com")
                else:
                    self.assertEqual(item.name, "Example")
                    self.assertEqual(item.notes, "Work account")
                if manager in {"Bitwarden", "LastPass", "KeePassXC"}:
                    self.assertEqual(item.category, "Work")


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class ImportEntryPointTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self) -> None:
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.environment.stop()
        self.directory.cleanup()

    def entry(self, name: str = "Existing") -> password_app.SavedPassword:
        now = password_app.utc_now()
        return password_app.SavedPassword(name, "Fixture-Pass-9", created=now, modified=now)

    def choose_file(self, response, path: Path | None = None):
        return (
            patch.object(self.gtk.FileChooserNative, "run", lambda _dialog: response),
            patch.object(
                self.gtk.FileChooserNative, "get_filename", lambda _dialog: str(path) if path else None
            ),
        )

    def test_empty_vault_page_offers_import(self) -> None:
        self.window.show_section("saved")
        self.assertTrue(self.window.import_panel.get_visible())
        self.window.saved = [self.entry()]
        self.window._refresh_saved_rows()
        self.assertFalse(self.window.import_panel.get_visible())

    def test_empty_dashboard_offers_import(self) -> None:
        self.window.show_section("dashboard")
        self.assertTrue(self.window.dashboard_import.get_visible())
        self.window.saved = [self.entry()]
        self.window._refresh_dashboard()
        self.assertFalse(self.window.dashboard_import.get_visible())

    def test_onboarding_import_button_opens_the_import(self) -> None:
        with patch.object(
            self.gtk.Dialog, "run", lambda _dialog: password_app.ONBOARDING_IMPORT_RESPONSE
        ), patch.object(self.window, "on_import_csv") as on_import:
            self.window._show_onboarding()
        on_import.assert_called_once_with()
        self.assertTrue(password_app.load_onboarding_done())

    def test_onboarding_get_started_does_not_import(self) -> None:
        with patch.object(self.gtk.Dialog, "run", lambda _dialog: self.gtk.ResponseType.OK), patch.object(
            self.window, "on_import_csv"
        ) as on_import:
            self.window._show_onboarding()
        on_import.assert_not_called()

    def test_cancelling_the_file_choice_creates_no_vault(self) -> None:
        run, filename = self.choose_file(self.gtk.ResponseType.CANCEL)
        with run, filename, patch.object(self.window, "_ensure_vault_key") as ensure:
            self.window.on_import_csv()
        ensure.assert_not_called()
        self.assertFalse(password_app.vault_path().exists())

    def test_unusable_csv_is_rejected_before_asking_for_a_passphrase(self) -> None:
        source = Path(self.directory.name) / "bad.csv"
        source.write_text("name,username\nExample,ada\n", encoding="utf-8")
        run, filename = self.choose_file(self.gtk.ResponseType.ACCEPT, source)
        with run, filename, patch.object(self.window, "_ensure_vault_key") as ensure:
            self.window.on_import_csv()
        ensure.assert_not_called()
        self.assertEqual(self.window.sync_status.get_text(), "That CSV file needs a password column.")

    def test_a_file_in_another_encoding_is_not_guessed_at(self) -> None:
        source = Path(self.directory.name) / "excel.csv"
        source.write_bytes("name,password\nTienda,contraseña€\n".encode("cp1252"))
        run, filename = self.choose_file(self.gtk.ResponseType.ACCEPT, source)
        with run, filename, patch.object(self.window, "_ensure_vault_key") as ensure:
            self.window.on_import_csv()
        ensure.assert_not_called()
        self.assertEqual(self.window.sync_status.get_text(),
                         "That CSV file is not UTF-8 text. Export it again as UTF-8.")

    def test_first_import_creates_the_vault_with_the_entries(self) -> None:
        source = Path(self.directory.name) / "bitwarden.csv"
        source.write_text(MANAGER_EXPORTS["Bitwarden"], encoding="utf-8")
        phrase = "correct horse battery staple orbit"
        run, filename = self.choose_file(self.gtk.ResponseType.ACCEPT, source)
        with run, filename, patch.object(self.window, "_prompt_passphrase", return_value=phrase), patch.object(
            self.window, "_confirm_recovery_key", return_value=True
        ):
            self.window.on_import_csv()
        _material, items = password_app.open_vault_bytes(phrase, password_app.read_vault_blob())
        self.assertEqual([(item.name, item.username) for item in items], [("Example", "ada@example.com")])
        self.assertEqual(self.window.section, "saved")
        self.assertIn("Imported 1 new entry", self.window.sync_status.get_text())

    def test_nothing_is_imported_without_a_backup(self) -> None:
        source = Path(self.directory.name) / "bitwarden.csv"
        source.write_text(MANAGER_EXPORTS["Bitwarden"], encoding="utf-8")
        phrase = "correct horse battery staple orbit"
        run, filename = self.choose_file(self.gtk.ResponseType.ACCEPT, source)
        with run, filename, patch.object(self.window, "_prompt_passphrase", return_value=phrase), patch.object(
            self.window, "_confirm_recovery_key", return_value=True
        ), patch.object(page_sync, "backup_vault_file", side_effect=OSError("disk full")):
            self.window.on_import_csv()
        _material, items = password_app.open_vault_bytes(phrase, password_app.read_vault_blob())
        self.assertEqual((items, self.window.saved), ([], []))
        self.assertIn("so nothing was changed", self.window.sync_status.get_text())

    def test_export_steps_link_to_each_makers_help(self) -> None:
        help_box = self.window._csv_export_help()
        lines = [w for w in help_box.get_child().get_children() if "<a href=" in (w.get_label() or "")]
        self.assertEqual(len(lines), len(password_app.CSV_EXPORT_STEPS))
        for (manager, _steps, url), line in zip(password_app.CSV_EXPORT_STEPS, lines):
            with self.subTest(manager=manager):
                self.assertTrue(url.startswith("https://"))
                self.assertTrue(line.get_text().startswith(f"{manager}:"))
                self.assertIn(url, line.get_label())
                with patch("page_settings.webbrowser.open") as opened:
                    line.emit("activate-link", url)
                opened.assert_called_once_with(url)

    def test_every_import_button_has_the_export_steps_nearby(self) -> None:
        # The system's file window has no room for them, so they sit next to the buttons instead.
        def has_steps(root) -> bool:
            if isinstance(root, self.gtk.Expander) and "How to export" in (root.get_label() or ""):
                return True
            return isinstance(root, self.gtk.Container) and any(has_steps(child) for child in root.get_children())

        self.assertTrue(has_steps(self.window.import_csv_button.get_parent().get_parent()))
        self.assertTrue(has_steps(self.window.import_panel))

    def test_dashboard_import_opens_the_vault_page_with_its_steps(self) -> None:
        self.window.show_section("dashboard")
        self.window.dashboard_import.clicked()
        self.assertEqual(self.window.section, "saved")
        self.assertTrue(self.window.import_panel.get_visible())

if __name__ == "__main__":
    unittest.main()
