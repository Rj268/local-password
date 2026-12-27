"""Recovery words entries: cleaning matches Android, and checks and fill leave them out."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import browser_native
import password_app
import recovery_words
import vault_store
from vault_health import HealthIndex, password_health_summary, stale_password_names, weak_password_names
from vault_model import SavedPassword

VECTORS_PATH = (
    Path(__file__).resolve().parents[1] / "android" / "vault" / "src" / "test" / "resources" / "recovery_words_vectors.json"
)
WORDS = {recovery_words.KIND_KEY: recovery_words.RECOVERY_WORDS}


class RecoveryWordsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))

    def test_words_are_cleaned_like_on_android(self) -> None:
        self.assertEqual(self.vectors["max_words"], recovery_words.MAX_WORDS)
        self.assertEqual(self.vectors["max_length"], recovery_words.MAX_WORDS_LENGTH)
        for case in self.vectors["clean"]:
            with self.subTest(case["name"]):
                self.assertEqual(recovery_words.clean_words(case["input"]), case["stored"])

    def test_empty_or_overlong_lists_are_refused(self) -> None:
        for case in self.vectors["rejected"]:
            with self.subTest(case["name"]):
                with self.assertRaises(ValueError):
                    recovery_words.clean_words(case["input"])

    def test_words_are_numbered_in_order(self) -> None:
        self.assertEqual(recovery_words.numbered("abandon ability able"), ["1. abandon", "2. ability", "3. able"])

    def test_the_marker_survives_a_save_and_reopen(self) -> None:
        entry = SavedPassword("Wallet", "abandon ability able", extras=dict(WORDS))
        reopened = vault_store._entry_from_json(vault_store._entry_to_json(entry))
        self.assertTrue(recovery_words.is_recovery_words(reopened))
        self.assertFalse(recovery_words.is_recovery_words(SavedPassword("Mail", "x")))

    def test_recovery_words_are_never_weak_reused_stale_or_breach_checked(self) -> None:
        old = "2020-01-01T00:00:00Z"
        words = SavedPassword("Wallet", "cat dog", created=old, modified=old, extras=dict(WORDS))
        login = SavedPassword("Mail", "cat dog", created=old, modified=old)
        items = [words, login]
        health = HealthIndex(items, breach_counts={"ignored": 1})
        self.assertFalse(health.needs_attention(words))
        self.assertEqual(health.reused_with(login), [])
        self.assertEqual(weak_password_names(items), ["Mail"])
        self.assertEqual(stale_password_names(items), ["Mail"])
        weak, reused, stale, _breached, attention = password_health_summary(items)
        self.assertEqual((weak, reused, stale, attention), (1, 0, 1, 1))
        self.assertEqual(recovery_words.password_entries(items), [login])

    def test_browser_fill_never_offers_recovery_words(self) -> None:
        words = SavedPassword("Wallet", "cat dog", url="https://example.com", extras=dict(WORDS))
        login = SavedPassword("Example", "secret", url="https://example.com")
        self.assertFalse(browser_native.matches(words, "https://example.com"))
        self.assertTrue(browser_native.matches(login, "https://example.com"))


def _descendants(widget) -> list:
    found = [widget]
    children = getattr(widget, "get_children", None)
    if children is not None:
        for child in children():
            found.extend(_descendants(child))
    return found


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class RecoveryWordsWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        password_app.install_styles(Gtk, Gdk)
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(self.directory.name))})
        self.environment.start()
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self) -> None:
        self.window.window.destroy()
        self.environment.stop()
        self.directory.cleanup()

    def texts(self, widget) -> list[str]:
        return [child.get_text() for child in _descendants(widget) if isinstance(child, self.gtk.Label)]

    def buttons(self, widget) -> list[str]:
        return [child.get_label() for child in _descendants(widget) if isinstance(child, self.gtk.Button)]

    def test_the_window_cleans_the_words_and_marks_the_entry(self) -> None:
        answers = iter(["", "1. abandon\n2. ability,\n3. able"])
        seen: dict[str, object] = {}

        def type_words(dialog):
            parts = _descendants(dialog)
            entry = next(child for child in parts if isinstance(child, self.gtk.Entry))
            view = next(child for child in parts if isinstance(child, self.gtk.TextView))
            entry.set_text("Bitcoin wallet")
            view.get_buffer().set_text(next(answers))
            seen.setdefault("problems", []).extend(t for t in self.texts(dialog) if t.startswith("Enter the recovery words"))
            seen["count"] = [t for t in self.texts(dialog) if t[:1].isdigit() and t.endswith((" word", " words"))]
            seen["view"] = view
            return self.gtk.ResponseType.OK

        blank = SavedPassword("", "", extras=dict(WORDS))
        with patch.object(self.gtk.Dialog, "run", type_words):
            saved = self.window._edit_words_dialog(blank, title="Add recovery words")
        self.assertEqual(saved.name, "Bitcoin wallet")
        self.assertEqual(saved.password, "abandon ability able")
        self.assertTrue(recovery_words.is_recovery_words(saved))
        self.assertEqual(seen["problems"], ["Enter the recovery words to save."])
        self.assertEqual(seen["count"], ["3 words"])

    def test_cancel_saves_nothing(self) -> None:
        with patch.object(self.gtk.Dialog, "run", return_value=self.gtk.ResponseType.CANCEL):
            self.assertIsNone(self.window._edit_words_dialog(SavedPassword("", "", extras=dict(WORDS))))

    def test_details_hide_the_words_until_shown_then_number_them(self) -> None:
        item = SavedPassword("Wallet", "abandon ability able", modified="2020-01-01T00:00:00Z", extras=dict(WORDS))
        self.window.saved = [item]
        hidden = self.window._saved_detail_row(item)
        texts = self.texts(hidden)
        self.assertIn("3 words, hidden", texts)
        self.assertNotIn("abandon ability able", " ".join(texts))
        self.assertFalse([t for t in texts if "weak" in t.lower() or "changed since" in t.lower()])
        self.assertIn("Copy words", self.buttons(hidden))
        self.assertNotIn("Replace", self.buttons(hidden))
        self.window.revealed_names.add("Wallet")
        shown = self.texts(self.window._saved_detail_row(item))
        self.assertEqual(sorted(t for t in shown if t[:1].isdigit()), ["1. abandon", "2. ability", "3. able"])

    def test_manage_menu_has_no_login_copy_or_breach_check(self) -> None:
        item = SavedPassword("Wallet", "abandon ability", extras=dict(WORDS))
        labels: list[str] = []
        with patch.object(self.window, "_menu_action", lambda _menu, label, _callback: labels.append(label)):
            self.window._saved_row_more_menu(item)
        self.assertIn("Edit", labels)
        for gone in ("Copy login", "Copy username", "Check breach"):
            self.assertNotIn(gone, labels)

    def test_edit_opens_the_recovery_words_window(self) -> None:
        item = SavedPassword("Wallet", "abandon ability", extras=dict(WORDS))
        self.window.vault_key = vault_store.VaultKey(b"k", b"", 0, 0, 0)
        self.window.saved = [item]
        with patch.object(self.window, "_edit_words_dialog", return_value=None) as words, patch.object(
            self.window, "_edit_entry_dialog"
        ) as login:
            self.window.on_edit_entry(item)
        words.assert_called_once()
        login.assert_not_called()

    def test_check_breaches_never_sends_recovery_words(self) -> None:
        self.window.vault_key = vault_store.VaultKey(b"k", b"", 0, 0, 0)
        self.window.saved = [
            SavedPassword("Wallet", "abandon ability", extras=dict(WORDS)),
            SavedPassword("Mail", "secret"),
        ]
        with patch.object(self.window, "_confirm_breach_check", return_value=True), patch.object(
            self.window, "_start_breach_check"
        ) as start:
            self.window.on_check_breaches()
        start.assert_called_once_with(["secret"])


if __name__ == "__main__":
    unittest.main()
