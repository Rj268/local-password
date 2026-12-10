from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import password_app

KEY = "alpha bravo charlie delta echo foxtrot golf hotel"


class RecoveryCheckTests(unittest.TestCase):
    def test_positions_are_two_distinct_words_in_order(self) -> None:
        seen = set()
        for _ in range(300):
            positions = password_app.recovery_check_positions()
            self.assertEqual(len(positions), 2)
            self.assertLess(positions[0], positions[1])
            self.assertTrue(all(0 <= p < password_app.RECOVERY_WORD_COUNT for p in positions))
            seen.add(positions)
        self.assertGreater(len(seen), 15, "positions should vary between keys")

    def test_answers_match_ignoring_case_and_spaces(self) -> None:
        self.assertTrue(password_app.recovery_words_match(KEY, (2, 6), ["charlie", "golf"]))
        self.assertTrue(password_app.recovery_words_match(KEY, (2, 6), ["  Charlie ", "GOLF"]))
        self.assertTrue(password_app.recovery_words_match("Alpha  BRAVO charlie delta echo foxtrot golf hotel", (0, 1), ["alpha", "bravo"]))

    def test_wrong_or_missing_answers_do_not_match(self) -> None:
        self.assertFalse(password_app.recovery_words_match(KEY, (2, 6), ["charlie", "hotel"]))
        self.assertFalse(password_app.recovery_words_match(KEY, (2, 6), ["golf", "charlie"]))
        self.assertFalse(password_app.recovery_words_match(KEY, (2, 6), ["charlie"]))
        self.assertFalse(password_app.recovery_words_match(KEY, (2, 6), ["", ""]))
        self.assertFalse(password_app.recovery_words_match(KEY, (2, 9), ["charlie", ""]))

    def test_sheet_numbers_every_word_and_warns(self) -> None:
        sheet = password_app.recovery_sheet_text(KEY, created=date(2026, 11, 30))
        self.assertIn("Created 2026-11-30", sheet)
        self.assertIn("   1. alpha", sheet)
        self.assertIn("   8. hotel", sheet)
        self.assertIn("Anyone with this sheet and your vault file can open the vault.", sheet)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class RecoveryDialogTests(unittest.TestCase):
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

    def descendants(self, widget):
        found = [widget]
        if isinstance(widget, self.gtk.Container):
            for child in widget.get_children():
                found.extend(self.descendants(child))
        return found

    def stack(self, dialog):
        return next(w for w in self.descendants(dialog) if isinstance(w, self.gtk.Stack))

    def answers(self, dialog):
        page = self.stack(dialog).get_child_by_name("check")
        return [w for w in self.descendants(page) if isinstance(w, self.gtk.Entry)]

    def run_script(self, *steps):
        script = list(steps)
        seen = []

        def run(dialog):
            seen.append(self.stack(dialog).get_visible_child_name())
            return script.pop(0)(dialog)

        with patch.object(self.gtk.Dialog, "run", run), patch(
            "password_app.recovery_check_positions", return_value=(2, 6)
        ):
            result = self.window._confirm_recovery_key(KEY)
        self.assertEqual(script, [], "every scripted step ran")
        return result, seen

    def type_words(self, *words):
        def step(dialog):
            for entry, word in zip(self.answers(dialog), words):
                entry.set_text(word)
            return self.gtk.ResponseType.OK

        return step

    def respond(self, response):
        return lambda _dialog: response

    def test_typing_the_right_words_finishes(self) -> None:
        ok = self.gtk.ResponseType.OK
        result, pages = self.run_script(self.respond(ok), self.type_words("Charlie", "golf"))
        self.assertTrue(result)
        self.assertEqual(pages, ["key", "check"])

    def test_wrong_words_keep_asking_and_back_shows_the_key(self) -> None:
        ok = self.gtk.ResponseType.OK
        problems = []

        def note_problem(dialog):
            page = self.stack(dialog).get_child_by_name("check")
            problems.extend(
                w.get_text() for w in self.descendants(page) if isinstance(w, self.gtk.Label) and w.get_text().startswith("Those words")
            )
            return 1

        result, pages = self.run_script(
            self.respond(ok),
            self.type_words("charlie", "hotel"),
            note_problem,
            self.respond(ok),
            self.type_words("charlie", "golf"),
        )
        self.assertTrue(result)
        self.assertEqual(pages, ["key", "check", "check", "key", "check"])
        self.assertEqual(len(problems), 1)

    def test_the_check_page_hides_the_key(self) -> None:
        def inspect(dialog):
            key_labels = [
                w for w in self.descendants(dialog) if isinstance(w, self.gtk.Label) and w.get_text() == KEY
            ]
            self.assertEqual(len(key_labels), 1)
            self.assertFalse(key_labels[0].get_mapped())
            self.assertEqual([e.get_text() for e in self.answers(dialog)], ["", ""])
            return self.gtk.ResponseType.CANCEL

        result, pages = self.run_script(self.respond(self.gtk.ResponseType.OK), inspect)
        self.assertFalse(result)
        self.assertEqual(pages, ["key", "check"])

    def test_cancel_before_checking_does_not_finish(self) -> None:
        result, _pages = self.run_script(self.respond(self.gtk.ResponseType.CANCEL))
        self.assertFalse(result)

    def test_save_as_pdf_writes_a_private_sheet_and_says_where(self) -> None:
        target = Path(self.directory.name) / "Recovery"  # the .pdf ending is added
        notes = []

        def save(dialog):
            button = next(
                w for w in self.descendants(dialog) if isinstance(w, self.gtk.Button) and w.get_label() == "Save as PDF"
            )
            with patch.object(self.window, "_choose_recovery_pdf", return_value=target.with_suffix(".pdf")):
                button.clicked()
            notes.extend(
                w.get_text() for w in self.descendants(dialog) if isinstance(w, self.gtk.Label) and w.get_text().startswith("Saved to")
            )
            return self.gtk.ResponseType.CANCEL

        result, _pages = self.run_script(save)
        self.assertFalse(result)
        saved = target.with_suffix(".pdf")
        self.assertTrue(saved.read_bytes().startswith(b"%PDF"))
        if os.name != "nt":
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(notes), 1)
        self.assertIn(str(saved), notes[0])
        self.assertIn("never in a synced or shared folder", notes[0])

    def test_the_pdf_chooser_adds_the_pdf_ending(self) -> None:
        chosen = str(Path(self.directory.name) / "my sheet")

        with patch.object(self.gtk.FileChooserDialog, "run", lambda _self: self.gtk.ResponseType.ACCEPT), patch.object(
            self.gtk.FileChooserDialog, "get_filename", lambda _self: chosen
        ):
            self.assertEqual(self.window._choose_recovery_pdf(self.window.window), Path(chosen + ".pdf"))
        with patch.object(self.gtk.FileChooserDialog, "run", lambda _self: self.gtk.ResponseType.CANCEL):
            self.assertIsNone(self.window._choose_recovery_pdf(self.window.window))

    def test_recovery_sheet_prints(self) -> None:
        target = Path(self.directory.name) / "sheet.pdf"
        self.assertTrue(self.window._print_recovery_sheet(KEY, export_to=target))
        self.assertTrue(target.read_bytes().startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
