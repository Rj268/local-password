"""The Codes view and the Add code dialogs in the desktop window."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from unittest.mock import patch

import page_codes
import password_app
import totp
import website_codes as codes
from tests.test_qr_reader import LINK, modules, picture

KEY = "JBSWY3DPEHPK3PXP"
OTHER = "GEZDGNBVGY3TQOJQ"


def login(name: str, username: str = "", password: str = "synthetic", key: str = "") -> password_app.SavedPassword:
    return password_app.SavedPassword(name, password, username=username, extras={"totp": key} if key else {})


def walk(widget) -> list:
    found = [widget]
    if hasattr(widget, "get_children"):
        for child in widget.get_children():
            found += walk(child)
    return found


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class CodesWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {"XDG_DATA_HOME": directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.window = window = password_app.PasswordWindow(Gtk, Gdk)
        self.addCleanup(window.window.destroy)
        window._vault_key = object()
        window.locked = False
        window.saved = [login("Bank", "alex", key=KEY), login("Shop", "alex@example.com"), login("Only", password="", key=OTHER)]
        self.written: list = []
        commit = patch.object(window, "_commit_vault", self.written.append)
        commit.start()
        self.addCleanup(commit.stop)
        self.copied: list[str] = []
        copy = patch.object(window, "on_copy_text", self.copied.append)
        copy.start()
        self.addCleanup(copy.stop)
        window._refresh_saved_rows()

    def texts(self, widget) -> list[str]:
        return [child.get_text() for child in walk(widget) if isinstance(child, self.gtk.Label)]

    def buttons(self, widget) -> list[str]:
        return [child.get_label() for child in walk(widget) if isinstance(child, self.gtk.Button) and child.get_label()]

    def answer(self, *steps):
        """Run each dialog as a user would: every step gets the dialog and returns the response."""
        waiting = list(steps)
        return patch.object(self.gtk.Dialog, "run", lambda dialog: waiting.pop(0)(dialog))

    def current(self, key: str) -> str:
        return totp.totp_code(totp.parse_totp(key))[0]

    def test_the_codes_view_lists_logins_with_a_code(self) -> None:
        window = self.window
        self.assertEqual(sorted(window._saved_row_buttons), ["Bank", "Only", "Shop"])
        window.codes_only.set_active(True)
        self.assertEqual(sorted(window._saved_row_buttons), ["Bank", "Only"])
        self.assertEqual(window.codes_only.get_label(), "✓ Codes")
        self.assertEqual(window.find_entry.get_placeholder_text(), "Search codes")
        before = self.current(KEY)
        shown = self.texts(window._saved_row_buttons["Bank"])
        self.assertTrue({totp.grouped_code(before), totp.grouped_code(self.current(KEY))} & set(shown), shown)
        self.assertIn("Add a code", self.buttons(window.saved_box))
        window.codes_only.set_active(False)
        self.assertEqual(sorted(window._saved_row_buttons), ["Bank", "Only", "Shop"])

    def test_choosing_a_row_copies_its_code(self) -> None:
        window = self.window
        window.codes_only.set_active(True)
        before = self.current(KEY)
        window._saved_row_buttons["Bank"].clicked()
        self.assertIn(self.copied[-1], {before, self.current(KEY)})
        self.assertEqual(window.manager_message.get_text(), "Code for Bank copied.")
        self.assertEqual(self.buttons(window.saved_detail)[1:3], ["Copy", "Copy code"])

    def test_an_empty_codes_view_says_what_to_do(self) -> None:
        window = self.window
        window.saved = [login("Shop")]
        window.codes_only.set_active(True)
        self.assertIn("No codes yet.", window.manager_message.get_text())
        self.assertTrue(window.first_code_button.get_visible())
        window.codes_only.set_active(False)
        self.assertFalse(window.first_code_button.get_visible())

    def test_a_login_with_only_a_code(self) -> None:
        window = self.window
        item = window.saved[2]
        row = window._saved_detail_row(item)
        self.assertIn("None. This login only has a website code. Use Edit to add a password.", self.texts(row))
        labels = self.buttons(row)
        self.assertNotIn("Copy password", labels)
        self.assertNotIn("Show", labels)
        self.assertIn("Copy code", labels)
        menu = [entry.get_label() for entry in window._saved_row_more_menu(item).get_children()]
        self.assertNotIn("Copy login", menu)
        self.assertNotIn("Check breach", menu)
        row.destroy()

    def test_edit_keeps_a_login_without_a_password_only_while_it_has_a_code(self) -> None:
        window = self.window

        def entries(dialog):
            return [child for child in walk(dialog.get_content_area()) if isinstance(child, self.gtk.Entry)]

        with self.answer(lambda _dialog: self.gtk.ResponseType.OK):
            self.assertEqual(window._edit_entry_dialog(window.saved[2]).password, "")

        def clear(dialog):
            next(one for one in entries(dialog) if one.get_text() == OTHER).set_text("")
            return self.gtk.ResponseType.OK

        def refused(dialog):
            self.assertTrue(any("password" in text.lower() and text.startswith(("Enter", "A password", "The password"))
                                for text in self.texts(dialog.get_content_area())), self.texts(dialog))
            return self.gtk.ResponseType.CANCEL

        with self.answer(clear, refused):
            self.assertIsNone(window._edit_entry_dialog(window.saved[2]))

    def test_a_scanned_code_goes_into_the_suggested_login(self) -> None:
        window = self.window
        setup = codes.read_setup(f"otpauth://totp/Shop:alex@example.com?secret={OTHER}&issuer=Shop")

        def accept(dialog):
            texts = self.texts(dialog.get_content_area())
            self.assertIn("Shop (alex@example.com)", texts)
            self.assertIn("Shop will ask for the code above to finish turning on two-factor sign-in.", texts)
            return self.gtk.ResponseType.OK

        with self.answer(accept):
            window._add_found(setup)
        saved = next(item for item in self.written[-1] if item.name == "Shop")
        self.assertEqual(saved.extras["totp"], setup.stored)
        self.assertEqual(saved.password, "synthetic")
        self.assertTrue(window.codes_only.get_active())
        self.assertEqual(len(self.copied[-1]), 6)
        self.assertEqual(window.manager_message.get_text(), "Code for Shop saved and copied.")

    def test_replacing_a_code_is_said_first(self) -> None:
        def look(dialog):
            self.assertIn("Bank already has a code. Saving replaces it with this one.", self.texts(dialog))
            return self.gtk.ResponseType.CANCEL

        with self.answer(look):
            self.window._add_found(codes.read_setup(f"otpauth://totp/Bank:alex?secret={OTHER}&issuer=Bank"))
        self.assertEqual(self.written, [])

    def test_a_new_login_can_be_named(self) -> None:
        def name(dialog):
            entry = next(one for one in walk(dialog) if isinstance(one, self.gtk.Entry) and one.get_text() == "Forum")
            entry.set_text("My forum")
            return self.gtk.ResponseType.OK

        with self.answer(name):
            self.window._add_found(codes.read_setup(f"otpauth://totp/Forum:alex?secret={OTHER}&issuer=Forum"))
        new = self.written[-1][0]
        self.assertEqual((new.name, new.username, new.password), ("My forum", "alex", ""))

    def test_a_typed_key_waits_for_a_choice(self) -> None:
        def look(dialog):
            save = dialog.get_widget_for_response(self.gtk.ResponseType.OK)
            self.assertFalse(save.get_sensitive())
            rows = next(one for one in walk(dialog) if isinstance(one, self.gtk.ListBox))
            rows.select_row(next(row for row in rows.get_children() if row.login.name == "Shop"))
            self.assertTrue(save.get_sensitive())
            return self.gtk.ResponseType.OK

        with self.answer(look):
            self.window._add_found(codes.read_setup("gezd gnbv gy3t qojq"))
        self.assertEqual(next(item for item in self.written[-1] if item.name == "Shop").extras["totp"], OTHER)

    def test_a_pasted_screenshot_is_read(self) -> None:
        from gi.repository import GdkPixbuf, GLib

        grey, width, height = picture(modules(LINK), 3)
        colours = bytes(value for pixel in grey for value in (pixel, pixel, pixel, 255))
        shot = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(colours), GdkPixbuf.Colorspace.RGB, True, 8,
                                               width, height, width * 4)

        def paste(dialog):
            answers: list[int] = []
            dialog.connect("response", lambda _dialog, response: answers.append(response))
            next(one for one in walk(dialog) if isinstance(one, self.gtk.Button)
                 and one.get_label() == "Paste a screenshot").clicked()
            until = time.monotonic() + 20
            while not answers and time.monotonic() < until:
                self.gtk.main_iteration_do(False)
            return answers[0]

        with self.answer(paste), patch.object(self.window, "_pasted_picture", return_value=shot):
            found = self.window._ask_for_code()
        self.assertEqual((found.issuer, found.account), ("Example", "alex@example.com"))

    def test_a_picture_file_and_a_file_that_is_none(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "code.pgm")
            grey, width, height = picture(modules(LINK), 3)
            with open(path, "wb") as stream:
                stream.write(b"P5 %d %d 255\n" % (width, height) + grey)
            try:
                found = page_codes.setup_in(page_codes.picture_texts(page_codes.load_picture(path)))
            except ValueError:
                self.skipTest("no loader for this picture kind here")
            self.assertEqual(found.issuer, "Example")
            with open(path, "wb") as stream:
                stream.write(b"not a picture")
            with self.assertRaisesRegex(ValueError, "not a picture"):
                page_codes.load_picture(path)

    def test_what_a_picture_s_codes_say(self) -> None:
        good = f"otpauth://totp/Site?secret={KEY}"
        self.assertEqual(page_codes.setup_in(["WIFI:S:home;;", "https://example.com", good]).stored, good)
        for texts, words in (([], "No QR code"), (["hello"], "not for two-factor"), (["https://example.com"], "not for two-factor"),
                             (["otpauth://hotp/Site?secret=JBSWY3DPEHPK3PXP&counter=1"], "counter-based")):
            with self.subTest(texts=texts), self.assertRaisesRegex(ValueError, words):
                page_codes.setup_in(texts)

    def test_google_authenticator_codes_are_reviewed_then_added(self) -> None:
        def part(index, *setups, skipped=0):
            return codes.Export(tuple(codes.read_setup(link) for link in setups), skipped, 9, index, 2)

        first = part(0, f"otpauth://totp/Bank:alex?secret={KEY}&issuer=Bank", "otpauth://totp/Shop:alex@example.com?secret=KRUGKIDROVUWG2ZA&issuer=Shop")
        second = part(1, "otpauth://totp/Forum:alex?secret=MFRGGZDFMZTWQ2LK&issuer=Forum", skipped=1)

        def review(dialog):
            texts = self.texts(dialog)
            for text in ("Already saved", "Existing login", "New login"):
                self.assertIn(text, texts)
            self.assertTrue(any(text.startswith("1 code is left out") for text in texts))
            self.assertIn("Add 2 codes", self.buttons(dialog))
            return self.gtk.ResponseType.OK

        with patch.object(self.window, "_ask_for_code", return_value=second) as asked, self.answer(review):
            self.window._add_found(first)
        self.assertEqual(asked.call_count, 1)
        self.assertEqual({item.name for item in self.written[-1]}, {"Bank", "Shop", "Only", "Forum"})
        self.assertEqual(self.window.manager_message.get_text(), "2 codes added.")
        self.written.clear()
        with patch.object(self.window, "_ask_for_code", return_value=None):
            self.window._add_found(first)
        self.assertEqual(self.written, [])

    def test_a_link_opens_the_vault_first_and_a_bad_one_says_why(self) -> None:
        window = self.window
        link = f"otpauth://totp/Shop?secret={OTHER}&issuer=Shop"
        window._vault_key = None
        with patch.object(window, "_ensure_vault_key", return_value=False) as unlock, patch.object(window, "_add_found") as added:
            window.open_code_link(link)
            self.assertIn("two-factor sign-in", unlock.call_args[0][0])
            added.assert_not_called()
            window._vault_key = object()
            window.open_code_link(link)
            added.assert_called_once()
            window.open_code_link("otpauth://totp/Shop?secret=!!!")
            added.assert_called_once()

    def test_a_browser_fill_copies_the_code_for_the_next_page(self) -> None:
        window = self.window
        with patch.object(window, "_unlock_for_browser", return_value=(None, False)), \
                patch("browser_native.matches", return_value=True), \
                patch("password_app.vault_path") as path:
            path.return_value.exists.return_value = True
            for index, copies in ((0, 1), (1, 0)):
                self.copied.clear()
                with patch.object(window, "_choose_browser_login", return_value=window.saved[index]):
                    self.assertTrue(window.answer_browser_request("https://example.com")["ok"])
                self.assertEqual(len(self.copied), copies)


if __name__ == "__main__":
    unittest.main()
