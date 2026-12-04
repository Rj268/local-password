"""The one-field editors on a Saved row: name, category, username, URL and notes."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

import password_app


def _descendants(widget):
    found = []
    for child in getattr(widget, "get_children", lambda: [])():
        found.append(child)
        found.extend(_descendants(child))
    return found


class FieldEditorTests(unittest.TestCase):
    def setUp(self):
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
        material = password_app.new_vault_key("passphrase", password_app.new_recovery_key(), n=2**14)
        self.items = [
            password_app.SavedPassword(
                "Email", "secret", category="Work", username="me", url="https://mail.example", notes="old"
            ),
            password_app.SavedPassword("Bank", "other"),
        ]
        password_app.write_vault(material, self.items)
        w = self.window
        w.vault_key = material
        w.saved = list(self.items)
        w.locked = False

    def tearDown(self):
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.environment.stop()
        self.directory.cleanup()

    def _entry(self, name):
        return next(item for item in self.window.saved if item.name == name)

    def _stored(self, name):
        blob = password_app.vault_path().read_bytes()
        items = password_app.items_from_same_vault(blob, self.window.vault_key) or []
        return next((item for item in items if item.name == name), None)

    def _run(self, handler, answers, *, item="Email"):
        """Run a handler, typing each answer into its dialog in turn; None cancels."""
        gtk = self.gtk
        answers = iter(answers)
        seen: list[dict] = []

        def run(dialog):
            parts = _descendants(dialog.get_content_area())
            labels = [p.get_text() for p in parts if isinstance(p, gtk.Label)]
            entry = next((p for p in parts if isinstance(p, (gtk.Entry, gtk.TextView))), None)
            buttons = [p.get_label() for p in _descendants(dialog) if isinstance(p, gtk.Button)]
            if isinstance(entry, gtk.TextView):
                buffer = entry.get_buffer()
                shown = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
            else:
                shown = entry.get_text()
            problems = [
                p.get_text() for p in parts
                if isinstance(p, gtk.Label) and p.get_style_context().has_class("danger") and p.get_text()
            ]
            seen.append({
                "title": dialog.get_title(),
                "labels": labels,
                "shown": shown,
                "buttons": buttons,
                "entry": entry,
                "problems": problems,
            })
            answer = next(answers)
            if answer is None:
                return gtk.ResponseType.CANCEL
            if isinstance(entry, gtk.TextView):
                entry.get_buffer().set_text(answer)
            else:
                entry.set_text(answer)
            return gtk.ResponseType.OK

        with patch.object(gtk.Dialog, "run", run):
            handler(self._entry(item))
        return seen

    def test_each_dialog_shows_its_field_and_title(self):
        w = self.window
        cases = [
            (w.on_rename_entry, "Rename saved password", "Rename", "Email", "Name"),
            (w.on_set_category, "Category", "Save", "Work", "Category"),
            (w.on_set_username, "Username", "Save", "me", "Username"),
            (w.on_set_url, "Website URL", "Save", "https://mail.example", "URL"),
            (w.on_set_notes, "Notes", "Save", "old", "Notes"),
        ]
        for handler, title, button, shown, caption in cases:
            with self.subTest(title=title):
                seen = self._run(handler, [None])
                self.assertEqual(len(seen), 1)
                self.assertEqual(seen[0]["title"], title)
                self.assertEqual(seen[0]["shown"], shown)
                self.assertIn(button, seen[0]["buttons"])
                self.assertIn(caption, seen[0]["labels"])
                self.assertTrue(any('"Email"' in label for label in seen[0]["labels"]))
        self.assertEqual(w.saved, self.items)

    def test_url_has_a_placeholder_and_notes_are_multiline(self):
        seen = self._run(self.window.on_set_url, [None])
        self.assertEqual(seen[0]["entry"].get_placeholder_text(), "https://example.com")
        seen = self._run(self.window.on_set_notes, [None])
        self.assertIsInstance(seen[0]["entry"], self.gtk.TextView)

    def test_category_offers_preset_chips(self):
        seen = self._run(self.window.on_set_category, [None])
        self.assertIn("Work", seen[0]["buttons"])

    def test_cancel_changes_nothing(self):
        before = self.window.status.get_text()
        self._run(self.window.on_set_username, [None])
        self.assertEqual(self.window.saved, self.items)
        self.assertEqual(self.window.status.get_text(), before)

    def test_setting_each_field_saves_and_says_so(self):
        w = self.window
        cases = [
            (w.on_set_category, "Home", "category", "Set category on Email to Home."),
            (w.on_set_username, "you", "username", "Set username on Email to you."),
            (w.on_set_url, "https://new.example", "url", "Set URL on Email."),
            (w.on_set_notes, "line one\nline two", "notes", "Updated notes on Email."),
        ]
        for handler, value, attr, message in cases:
            with self.subTest(attr=attr):
                self._run(handler, [value])
                self.assertEqual(getattr(self._entry("Email"), attr), value)
                self.assertEqual(getattr(self._stored("Email"), attr), value)
                self.assertEqual(w.status.get_text(), message)

    def test_clearing_each_field_says_so(self):
        w = self.window
        cases = [
            (w.on_set_category, "category", "Cleared category on Email."),
            (w.on_set_username, "username", "Cleared username on Email."),
            (w.on_set_url, "url", "Cleared URL on Email."),
            (w.on_set_notes, "notes", "Cleared notes on Email."),
        ]
        for handler, attr, message in cases:
            with self.subTest(attr=attr):
                self._run(handler, [""])
                self.assertEqual(getattr(self._stored("Email"), attr), "")
                self.assertEqual(w.status.get_text(), message)

    def test_an_unchanged_value_is_reported_without_writing(self):
        w = self.window
        cases = [
            (w.on_rename_entry, "Email", "Email", "Email already uses that name."),
            (w.on_set_category, "Email", "Work", "Email already uses that category."),
            (w.on_set_username, "Email", "me", "Email already uses that username."),
            (w.on_set_url, "Email", "https://mail.example", "Email already uses that URL."),
            (w.on_set_notes, "Email", "old", "Email already uses those notes."),
            (w.on_set_category, "Bank", "", "Bank has no category."),
            (w.on_set_username, "Bank", "", "Bank has no username."),
            (w.on_set_url, "Bank", "", "Bank has no URL."),
            (w.on_set_notes, "Bank", "", "Bank has no notes."),
        ]
        before = password_app.vault_path().read_bytes()
        for handler, item, value, message in cases:
            with self.subTest(message=message):
                self._run(handler, [value], item=item)
                self.assertEqual(w.status.get_text(), message)
        self.assertEqual(password_app.vault_path().read_bytes(), before)

    def test_rename_keeps_a_revealed_row_revealed(self):
        w = self.window
        w.revealed_names.add("Email")
        self._run(w.on_rename_entry, ["Mail"])
        self.assertEqual(w.status.get_text(), "Renamed to Mail.")
        self.assertIsNotNone(self._stored("Mail"))
        self.assertIsNone(self._stored("Email"))
        self.assertIn("Mail", w.revealed_names)
        self.assertNotIn("Email", w.revealed_names)

    def test_rename_onto_another_entry_is_refused(self):
        w = self.window
        self._run(w.on_rename_entry, ["bank"])
        self.assertIsNotNone(self._stored("Email"))
        self.assertEqual(w.status.get_text(), "Another saved password already uses that name.")

    def test_unreadable_input_keeps_the_dialog_open_with_a_problem(self):
        seen = self._run(self.window.on_rename_entry, ["   ", "Mail"])
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0]["problems"], [])
        self.assertEqual(len(seen[1]["problems"]), 1)
        self.assertEqual(self.window.status.get_text(), "Renamed to Mail.")

    def test_a_write_failure_is_reported(self):
        w = self.window
        cases = [
            (w.on_rename_entry, "Mail", "Could not rename that entry."),
            (w.on_set_category, "Home", "Could not update that category."),
            (w.on_set_username, "you", "Could not update that username."),
            (w.on_set_url, "https://x.example", "Could not update that URL."),
            (w.on_set_notes, "new", "Could not update those notes."),
        ]
        for handler, value, message in cases:
            with self.subTest(message=message), patch.object(w, "_commit_vault", side_effect=OSError):
                self._run(handler, [value])
                self.assertEqual(w.status.get_text(), message)
        self.assertEqual(w.saved, self.items)

    def test_the_vault_page_shows_the_message_too(self):
        w = self.window
        w.show_section("saved")
        self._run(w.on_set_username, ["me"])
        self.assertEqual(w.manager_message.get_text(), "Email already uses that username.")
        self.assertTrue(w.manager_message.get_visible())

    def test_locked_or_gone(self):
        w = self.window
        gone = password_app.SavedPassword("Nobody", "x")
        with patch.object(self.gtk.Dialog, "run") as run:
            w.on_set_url(gone)
            self.assertEqual(w.status.get_text(), "That saved password is gone.")
            w.vault_key = None
            w.on_set_url(self.items[0])
            self.assertEqual(w.status.get_text(), "Saved passwords are locked.")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
