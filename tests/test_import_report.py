"""Imports say what was added, matched, renamed and skipped, the same way on desktop and Android."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

import password_app as app
from vault_model import SavedPassword

ROOT = Path(__file__).resolve().parents[1]
VECTORS = json.loads((ROOT / "android/vault/src/test/resources/import_vectors.json").read_text(encoding="utf-8"))


class ImportReportVectorTests(unittest.TestCase):
    """The same cases ImportReportTest.kt checks on Android."""

    def test_csv_rows_skipped_and_renamed(self) -> None:
        for key in ("csv", "csv_blank_rows"):
            with self.subTest(key):
                case = VECTORS[key]
                parsed = app.read_password_csv(case["text"])
                self.assertEqual([item.name for item in parsed.items], case["names"])
                self.assertEqual([[row.row, row.reason] for row in parsed.skipped], case["skipped"])
                self.assertEqual([list(pair) for pair in parsed.renamed], case["renamed"])
                self.assertEqual(
                    [(i.name, i.password) for i in app.parse_password_csv(case["text"])],
                    [(i.name, i.password) for i in parsed.items],
                )

    def test_passwords_are_kept_exactly_as_the_file_has_them(self) -> None:
        case = VECTORS["csv_exact_passwords"]
        parsed = app.read_password_csv(case["text"])
        self.assertEqual([[item.name, item.password] for item in parsed.items], case["passwords"])
        self.assertEqual([[row.row, row.reason] for row in parsed.skipped], case["skipped"])
        padded = app.parse_password_csv(case["padded_text"])
        self.assertEqual([[item.name, item.password] for item in padded], case["padded_passwords"])

    def test_one_very_long_cell_costs_only_its_row(self) -> None:
        parsed = app.read_password_csv(f"name,password,notes\nLong,one,{'x' * 200_000}\nMail,two,\n")
        self.assertEqual([item.name for item in parsed.items], ["Mail"])
        self.assertEqual([(row.row, row.reason) for row in parsed.skipped], [(2, "invalid_field")])

    def test_merge_report(self) -> None:
        case = VECTORS["merge"]
        incoming = app.read_password_csv(VECTORS["csv"]["text"]).items
        merged, report = app.merge_with_report([SavedPassword(n, p) for n, p in case["local"]], incoming)
        self.assertEqual([[item.name, item.password] for item in merged], case["expect"])
        self.assertEqual((report.added, report.matched), (case["added"], case["matched"]))
        self.assertEqual([list(pair) for pair in report.renamed], case["renamed"])

    def test_two_accounts_under_one_name_are_both_kept(self) -> None:
        case = VECTORS["merge_accounts"]
        local, incoming = (
            [SavedPassword(name, password, username=username) for name, password, username in case[key]]
            for key in ("local", "incoming")
        )
        merged, report = app.merge_with_report(local, incoming)
        self.assertEqual([[item.name, item.password, item.username] for item in merged], case["expect"])
        self.assertEqual((report.added, report.matched), (case["added"], case["matched"]))
        self.assertEqual([list(pair) for pair in report.renamed], case["renamed"])
        again, report = app.merge_with_report(merged, incoming)
        self.assertEqual(again, merged)
        self.assertEqual((report.added, report.matched, report.renamed), (0, len(incoming), ()))


class ImportDetailsTests(unittest.TestCase):
    def test_every_rename_and_skipped_row_gets_a_line(self) -> None:
        parsed = app.read_password_csv(VECTORS["csv"]["text"])
        _merged, report = app.merge_with_report([SavedPassword("Mail", "one")], parsed.items)
        extra, lines = app.import_details(report, parsed.skipped, parsed.renamed)
        self.assertIn("1 was already saved with the same password", extra)
        self.assertIn("3 rows were skipped. Keep the CSV file", extra)
        self.assertEqual(lines[0], "Renamed to avoid a clash: mail → mail (imported)")
        self.assertIn("Row 3: no password.", lines)
        self.assertIn("Row 4: the password has a line break.", lines)
        self.assertIn("Row 6: The URL must be 500 characters or fewer.", lines)

    def test_a_clean_import_has_nothing_to_list(self) -> None:
        _merged, report = app.merge_with_report([], [SavedPassword("A", "1")])
        self.assertEqual(app.import_details(report), ("", []))

    def test_merge_entries_still_counts_renames(self) -> None:
        merged, splits = app.merge_entries([SavedPassword("A", "1")], [SavedPassword("a", "2"), SavedPassword("A", "1")])
        self.assertEqual(([item.name for item in merged], splits), (["A", "a (imported)"], 1))


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class ImportReportWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        app.install_styles(Gtk, Gdk)
        self.window = app.PasswordWindow(Gtk, Gdk)

    def tearDown(self) -> None:
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)

    def test_the_report_lists_the_details_without_blocking(self) -> None:
        dialog = self.window._show_import_report("Import passwords", "Imported 3.", ["Row 3: no password."])
        self.assertIsNotNone(dialog)
        self.assertFalse(dialog.get_modal())
        views = [w for w in _descendants(dialog.get_content_area()) if isinstance(w, self.gtk.TextView)]
        buffer = views[0].get_buffer()
        self.assertEqual(buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False), "Row 3: no password.")
        dialog.response(self.gtk.ResponseType.CLOSE)

    def test_locking_closes_the_report(self) -> None:
        first = self.window._show_import_report("Import passwords", "Imported 3.", ["Row 3: no password."])
        second = self.window._show_import_report("Import passwords", "Imported 1.", ["Row 2: no password."])
        self.assertFalse(first.get_visible())
        self.window._lock_saved()
        self.assertIsNone(self.window._import_report)
        self.assertFalse(second.get_visible())

    def test_nothing_to_list_shows_no_window(self) -> None:
        self.assertIsNone(self.window._show_import_report("Import passwords", "Imported 3.", []))


def _descendants(widget):
    yield widget
    if hasattr(widget, "get_children"):
        for child in widget.get_children():
            yield from _descendants(child)


if __name__ == "__main__":
    unittest.main()
