"""Get set up and Security checkup: offline suggestions on the dashboard (P5, MK5)."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import preferences
import vault_checkup

TODAY = date(2026, 12, 4)


class CheckupLogicTests(unittest.TestCase):
    def test_copy_age_counts_days_and_ignores_bad_dates(self) -> None:
        self.assertIsNone(vault_checkup.copy_age_days("", TODAY))
        self.assertIsNone(vault_checkup.copy_age_days("not a date", TODAY))
        self.assertEqual(vault_checkup.copy_age_days("2026-12-04", TODAY), 0)
        self.assertEqual(vault_checkup.copy_age_days("2026-11-01", TODAY), 33)
        # A clock set back does not show a negative age.
        self.assertEqual(vault_checkup.copy_age_days("2026-12-10", TODAY), 0)

    def test_the_date_is_saved_at_most_once_a_day(self) -> None:
        self.assertEqual(vault_checkup.copy_recorded("", TODAY), "2026-12-04")
        self.assertEqual(vault_checkup.copy_recorded("2026-12-01", TODAY), "2026-12-04")
        self.assertIsNone(vault_checkup.copy_recorded("2026-12-04", TODAY))

    def test_setup_steps_follow_what_was_done(self) -> None:
        steps = vault_checkup.setup_steps(has_recovery_key=True, last_copy="", sync_on=False, updates_on=False)
        self.assertEqual(steps, [("recovery_key", True), ("copy", False), ("updates", False)])
        self.assertTrue(dict(vault_checkup.setup_steps(
            has_recovery_key=True, last_copy="", sync_on=True, updates_on=False))["copy"])
        self.assertTrue(dict(vault_checkup.setup_steps(
            has_recovery_key=True, last_copy="2026-01-01", sync_on=False, updates_on=False))["copy"])

    def test_checkup_flags_an_old_copy_and_weak_passwords(self) -> None:
        never, sync, passwords, passkey_line = vault_checkup.checkup_lines(
            last_copy="", sync_on=False, weak=2, reused=1, today=TODAY
        )
        self.assertFalse(passkey_line.needs_attention)
        self.assertIn("none saved", passkey_line.text)
        self.assertIn("3 saved, on 2 logins", vault_checkup.passkey_line(3, 2).text)
        self.assertTrue(never.needs_attention)
        self.assertFalse(sync.needs_attention)
        self.assertTrue(passwords.needs_attention)
        self.assertIn("2 weak, 1 reused", passwords.text)
        recent = vault_checkup.copy_line("2026-11-20", TODAY)
        self.assertFalse(recent.needs_attention)
        self.assertIn("14 days ago", recent.text)
        self.assertTrue(vault_checkup.copy_line("2026-10-01", TODAY).needs_attention)
        self.assertIn("today", vault_checkup.copy_line("2026-12-04", TODAY).text)
        self.assertFalse(vault_checkup.password_line(0, 0).needs_attention)

    def test_preferences_remember_the_copy_day_and_hidden_card(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences"
            self.assertEqual(preferences.load_preferences(path).last_copy, "")
            preferences.store_preferences(preferences.Preferences(last_copy="2026-12-01", setup_hidden=True), path)
            loaded = preferences.load_preferences(path)
            self.assertEqual((loaded.last_copy, loaded.setup_hidden), ("2026-12-01", True))
            preferences.store_preferences(preferences.Preferences(list_in_system=False), path)
            self.assertFalse(preferences.load_preferences(path).list_in_system)
            preferences.store_preferences(
                preferences.Preferences(passphrase_unlocks=3, biometric_reminder_shown=True), path)
            loaded = preferences.load_preferences(path)
            self.assertEqual((loaded.passphrase_unlocks, loaded.biometric_reminder_shown), (3, True))
            self.assertTrue(loaded.lock_on_sleep)
            preferences.store_preferences(preferences.Preferences(lock_on_sleep=False), path)
            self.assertFalse(preferences.load_preferences(path).lock_on_sleep)
            path.write_text("last_copy=yesterday\n", encoding="utf-8")
            self.assertEqual(preferences.load_preferences(path).last_copy, "")

    def test_a_damaged_settings_file_does_not_stop_the_app(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences"
            for damage in (b"\xff\xfe", b"\0" * 200):
                path.write_bytes(b"lock_on_open=1\n" + damage + b"\nlast_copy=2026-12-01\n")
                loaded = preferences.load_preferences(path)
                self.assertEqual((loaded.lock_on_open, loaded.last_copy), (True, "2026-12-01"), "the other lines still count")
                path.write_bytes(damage)
                self.assertEqual(preferences.load_preferences(path), preferences.Preferences())
                self.assertEqual(preferences.load_appearance_mode(path), preferences.THEME_LIGHT)
                self.assertFalse(preferences.load_onboarding_done(path))
            with patch.object(Path, "read_text", side_effect=PermissionError):
                self.assertEqual(preferences.load_preferences(path), preferences.Preferences())


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class DashboardCardTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        import password_app

        self.app = password_app
        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self) -> None:
        self.window._cancel_pending_search()
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.environment.stop()
        self.directory.cleanup()

    def unlocked_with_a_login(self) -> None:
        now = self.app.utc_now()
        self.window.saved = [self.app.SavedPassword("Mail", "Fixture-Pass-9", created=now, modified=now)]
        self.window.locked = False
        self.window.show_section("dashboard")

    def test_cards_wait_for_an_unlocked_vault_with_logins(self) -> None:
        self.window.show_section("dashboard")
        self.assertFalse(self.window.setup_card.get_visible())
        self.assertFalse(self.window.checkup_card.get_visible())
        self.unlocked_with_a_login()
        self.assertTrue(self.window.setup_card.get_visible())
        self.assertTrue(self.window.checkup_card.get_visible())
        self.assertEqual(self.window.setup_progress.get_text(), "1 of 3 done")
        self.assertIn("No copy of the vault", self.window.checkup_labels[0].get_text())

    def test_turn_on_updates_from_the_card_matches_settings(self) -> None:
        self.unlocked_with_a_login()
        _title, _label, button = self.window.setup_rows["updates"]
        button.clicked()
        self.assertTrue(self.window.weekly_updates_switch.get_active())
        self.assertTrue(preferences.load_preferences().check_updates_weekly)
        self.assertEqual(self.window.setup_progress.get_text(), "2 of 3 done")

    def test_an_export_completes_the_copy_step_and_the_card_goes(self) -> None:
        self.unlocked_with_a_login()
        self.window.weekly_updates_switch.set_active(True)
        self.window._note_copy_left_computer()
        self.assertEqual(preferences.load_preferences().last_copy, date.today().isoformat())
        self.window._refresh_dashboard()
        self.assertFalse(self.window.setup_card.get_visible())
        self.assertIn("today", self.window.checkup_labels[0].get_text())

    def test_hide_is_remembered(self) -> None:
        self.unlocked_with_a_login()
        next(
            child for child in self.window.setup_card.get_children()[0].get_children()
            if isinstance(child, self.gtk.Button)
        ).clicked()
        self.assertFalse(self.window.setup_card.get_visible())
        self.assertTrue(preferences.load_preferences().setup_hidden)
        self.window._refresh_dashboard()
        self.assertFalse(self.window.setup_card.get_visible())

    def test_welcome_offers_the_weekly_update_check(self) -> None:
        def run(dialog) -> int:
            self.window.onboarding_updates.set_active(True)
            return self.gtk.ResponseType.OK

        with patch.object(self.gtk.Dialog, "run", run):
            self.window._show_onboarding()
        self.assertTrue(self.window.weekly_updates_switch.get_active())
        self.assertTrue(preferences.load_preferences().check_updates_weekly)

    def test_welcome_leaves_updates_off_by_default(self) -> None:
        with patch.object(self.gtk.Dialog, "run", lambda _dialog: self.gtk.ResponseType.OK):
            self.window._show_onboarding()
        self.assertFalse(preferences.load_preferences().check_updates_weekly)


if __name__ == "__main__":
    unittest.main()
