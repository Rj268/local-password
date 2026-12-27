"""Stored passkeys: the shared rules match Android, and passkey-only logins are saved and synced safely."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import browser_native
import folder_sync as sync
import passkeys
import vault_store
from vault_health import HealthIndex, password_health_summary, stale_password_names, weak_password_names
from vault_entries import duplicate_entry, passkey_dates, passkey_title
from vault_model import SavedPassword, with_changed_password

RESOURCES = Path(__file__).resolve().parents[1] / "android" / "vault" / "src" / "test" / "resources"
VECTORS = json.loads((RESOURCES / "passkey_format_vectors.json").read_text(encoding="utf-8"))
NETWORK_MODULES = ("socket", "ssl", "http", "urllib", "requests", "asyncio")


def synthetic_key(credential: str = "Y3JlZC0x") -> dict:
    return {
        "credential_id": credential,
        "rp_id": "forum.example",
        "algorithm": -7,
        "private_key": "c3ludGhldGljLWtleQ",
        "user_handle": "dXNlci0x",
        "created": "2026-12-01T10:00:00Z",
    }


def passkey_only(name: str = "Forum") -> SavedPassword:
    return SavedPassword(name, "", url="https://forum.example", extras={"passkeys": [synthetic_key()]})


class SharedVectorTests(unittest.TestCase):
    """The same cases PasskeysTest.kt checks on Android."""

    def test_which_passkeys_are_valid(self) -> None:
        self.assertGreaterEqual(len(VECTORS["valid"]), 15)
        for case in VECTORS["valid"]:
            with self.subTest(case["why"]):
                self.assertEqual(passkeys.is_valid(case["passkey"]), case["valid"])

    def test_listing_passkeys(self) -> None:
        for case in VECTORS["lists"]:
            with self.subTest(case["why"]):
                found = [passkey["credential_id"] for passkey in passkeys.passkeys_of(case["extras"])]
                self.assertEqual(found, case["credential_ids"])

    def test_passkey_only_entries(self) -> None:
        for case in VECTORS["passkey_only"]:
            with self.subTest(case["why"]):
                self.assertEqual(passkeys.entry_is_passkey_only(case["entry"]), case["passkey_only"])

    def test_merging(self) -> None:
        for case in VECTORS["merge"]:
            with self.subTest(case["why"]):
                self.assertEqual(passkeys.merge_extras(case["versions"]), case["expect"])

    def test_deleting(self) -> None:
        for case in VECTORS["delete"]:
            with self.subTest(case["why"]):
                self.assertEqual(
                    passkeys.without_passkey(case["extras"], case["credential_id"], case["now"]), case["expect"]
                )


class VaultVersionTests(unittest.TestCase):
    def test_a_vault_without_passkey_only_logins_keeps_version_2(self) -> None:
        both = SavedPassword("Forum", "secret", extras={"passkeys": [synthetic_key()]})
        written = json.loads(vault_store._encode_saved([both]))
        self.assertEqual(written["version"], 2)
        self.assertEqual(written["entries"][0]["passkeys"], [synthetic_key()])

    def test_a_passkey_only_login_is_saved_as_version_3_and_read_back(self) -> None:
        raw = vault_store._encode_saved([SavedPassword("Email", "secret"), passkey_only()])
        written = json.loads(raw)
        self.assertEqual(written["version"], 3)
        self.assertEqual(written["entries"][1]["password"], "")
        items = vault_store._decode_saved(raw)
        self.assertEqual([(item.name, item.password) for item in items], [("Email", "secret"), ("Forum", "")])
        self.assertTrue(passkeys.is_passkey_only(items[1]))

    def test_an_empty_password_without_a_passkey_is_still_refused(self) -> None:
        with self.assertRaises(ValueError):
            vault_store._encode_saved([SavedPassword("Forum", "")])
        with self.assertRaises(ValueError):
            vault_store._encode_saved([SavedPassword("Forum", "", extras={"passkeys": [{"credential_id": "x"}]})])

    def test_a_newer_version_asks_to_update(self) -> None:
        with self.assertRaisesRegex(ValueError, "newer version"):
            vault_store._decode_saved(b'{"version": 5, "entries": []}')

    def test_a_sync_copy_is_version_2_only_with_a_passkey_only_login(self) -> None:
        plain = sync.DeviceCopy("e" * 16, "2026-12-01T00:00:00Z",
                                {"Email": sync.StampedEntry({"name": "Email", "password": "x"}, "2026-12-01T00:00:00Z")}, {})
        self.assertEqual(json.loads(sync.encode_copy(plain))["version"], 1)
        entry = vault_store._entry_to_json(passkey_only())
        with_key = sync.DeviceCopy("e" * 16, "2026-12-01T00:00:00Z",
                                   {"Forum": sync.StampedEntry(entry, "2026-12-01T00:00:00Z")}, {})
        raw = sync.encode_copy(with_key)
        self.assertEqual(json.loads(raw)["version"], 2)
        self.assertEqual(sync.decode_copy(raw).entries["Forum"].entry, entry)

    def test_import_merge_keeps_the_passkeys_of_both_copies(self) -> None:
        here = SavedPassword("Forum", "secret", extras={"passkeys": [synthetic_key("YQ")]})
        there = SavedPassword("Forum", "secret", extras={"passkeys": [synthetic_key("Yg")]})
        merged, _renamed = vault_store.merge_entries([here], [there])
        self.assertEqual([p["credential_id"] for p in passkeys.passkeys_of(merged[0].extras)], ["YQ", "Yg"])


class LeftOutOfPasswordFeaturesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.items = [passkey_only(), passkey_only("Shop"), SavedPassword("Mail", "abc")]

    def test_checks_skip_passkey_only_logins(self) -> None:
        index = HealthIndex(self.items)
        self.assertEqual(index.reused_with(self.items[0]), [])
        self.assertFalse(index.needs_attention(self.items[0]))
        self.assertNotIn("Forum", weak_password_names(self.items))
        self.assertNotIn("Forum", stale_password_names(self.items, days=1))
        self.assertIsNotNone(password_health_summary(self.items))

    def test_browser_fill_skips_passkey_only_logins(self) -> None:
        self.assertFalse(browser_native.matches(self.items[0], "https://forum.example"))
        with_password = SavedPassword("Forum", "pw", url="https://forum.example", extras={"passkeys": [synthetic_key()]})
        self.assertTrue(browser_native.matches(with_password, "https://forum.example"))


class PasskeyEditingTests(unittest.TestCase):
    """Changing passwords, duplicating and syncing logins that have passkeys."""

    def test_a_passkey_only_login_can_get_a_password_without_an_empty_history(self) -> None:
        changed = with_changed_password(passkey_only(), "new-secret")
        self.assertEqual(changed.password, "new-secret")
        self.assertEqual(changed.history, ())

    def test_a_login_with_a_passkey_may_drop_its_password(self) -> None:
        item = replace(passkey_only(), password="old-secret")
        changed = with_changed_password(item, "")
        self.assertEqual(changed.password, "")
        self.assertEqual([revision.password for revision in changed.history], ["old-secret"])

    def test_a_login_without_a_passkey_still_needs_a_password(self) -> None:
        with self.assertRaises(ValueError):
            with_changed_password(SavedPassword("Mail", "secret"), "")

    def test_duplicate_leaves_the_passkeys_on_the_original(self) -> None:
        item = replace(passkey_only(), password="secret", extras={**passkey_only().extras, "passkeys_deleted": []})
        copies = duplicate_entry([item], item, when="2026-12-12T00:00:00Z")
        self.assertEqual(copies[0].password, "secret")
        self.assertNotIn("passkeys", copies[0].extras)
        self.assertNotIn("passkeys_deleted", copies[0].extras)
        self.assertEqual(passkeys.passkeys_of(copies[1].extras), passkeys.passkeys_of(item.extras))

    def test_a_passkey_only_login_is_not_duplicated(self) -> None:
        with self.assertRaises(ValueError):
            duplicate_entry([passkey_only()], passkey_only())

    def test_sync_does_not_remember_an_empty_password(self) -> None:
        there = sync.merge([replace(passkey_only(), password="new-secret", modified="2026-12-12T00:00:00Z")], None, [],
                           "b" * 16, "2026-12-13T00:00:00Z").copy
        (merged,) = sync.merge([passkey_only()], None, [there], "a" * 16, "2026-12-13T00:00:00Z").items
        self.assertEqual((merged.password, merged.history), ("new-secret", ()))

    def test_passkey_rows_name_the_account_site_and_dates(self) -> None:
        key = {**synthetic_key(), "user_name": "sam", "last_used": "2026-12-05T08:00:00Z"}
        self.assertEqual(passkey_title(key), "sam on forum.example")
        self.assertEqual(passkey_dates(key), "Created Dec 1, 2026\nLast used Dec 5, 2026")
        self.assertEqual(passkey_title(synthetic_key()), "no account name on forum.example")
        self.assertEqual(passkey_dates(synthetic_key()), "Created Dec 1, 2026\nNot used yet")


class PasskeyWindowTests(unittest.TestCase):
    """The desktop Vault page lists passkeys on a login and deletes them."""

    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        import password_app

        self.gtk = Gtk
        password_app.install_styles(Gtk, Gdk)
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(self.directory.name))})
        self.environment.start()
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.window.vault_key = vault_store.VaultKey(b"k", b"", 0, 0, 0)
        self.written: list[list[SavedPassword]] = []
        self.commit = patch.object(self.window, "_commit_vault", side_effect=self.written.append)
        self.commit.start()

    def tearDown(self) -> None:
        self.commit.stop()
        self.window.window.destroy()
        self.environment.stop()
        self.directory.cleanup()

    def widgets(self, widget, kind) -> list:
        found = []
        pending = [widget]
        while pending:
            current = pending.pop()
            if isinstance(current, kind):
                found.append(current)
            if isinstance(current, self.gtk.Container):
                pending.extend(current.get_children())
        return found

    def texts(self, widget) -> list[str]:
        return [label.get_text() for label in self.widgets(widget, self.gtk.Label)]

    def buttons(self, widget) -> list[str]:
        return [button.get_label() for button in self.widgets(widget, self.gtk.Button)]

    def two_keys(self) -> SavedPassword:
        first = {**synthetic_key("YQ"), "user_name": "sam"}
        second = {**synthetic_key("Yg"), "user_name": "work", "created": "2026-12-02T10:00:00Z"}
        return SavedPassword("Forum", "secret", url="https://forum.example", extras={"passkeys": [first, second]})

    def test_details_list_each_passkey_with_a_delete_button(self) -> None:
        item = self.two_keys()
        self.window.saved = [item]
        row = self.window._saved_detail_row(item)
        self.assertIn("Passkey: sam on forum.example", self.texts(row))
        self.assertIn("Passkey: work on forum.example", self.texts(row))
        self.assertEqual(self.buttons(row).count("Delete passkey"), 2)
        self.assertIn("Copy password", self.buttons(row))

    def test_a_passkey_only_login_offers_no_password_actions(self) -> None:
        item = replace(passkey_only(), modified="2020-01-01T00:00:00Z")
        self.window.saved = [item]
        row = self.window._saved_detail_row(item)
        self.assertIn("None. This login signs in with a passkey.", self.texts(row))
        self.assertFalse([text for text in self.texts(row) if "weak" in text.lower() or "changed since" in text.lower()])
        for gone in ("Show", "Copy password", "Replace"):
            self.assertNotIn(gone, self.buttons(row))
        self.assertIn("Edit", self.buttons(row))
        labels: list[str] = []
        with patch.object(self.window, "_menu_action", lambda _menu, label, _callback: labels.append(label)):
            self.window._saved_row_more_menu(replace(item, username="sam"))
        self.assertIn("Copy username", labels)
        for gone in ("Copy login", "Check breach", "Duplicate"):
            self.assertNotIn(gone, labels)

    def test_deleting_a_passkey_keeps_the_login_and_records_the_deletion(self) -> None:
        item = self.two_keys()
        self.window.saved = [item]
        with patch.object(self.window, "_confirm_delete_passkey", return_value=True) as confirm:
            self.window.on_delete_passkey(item, "YQ")
        self.assertFalse(confirm.call_args.kwargs["removes_login"])
        saved = self.written[-1][0]
        self.assertEqual(saved.password, "secret")
        self.assertEqual([key["credential_id"] for key in passkeys.passkeys_of(saved.extras)], ["Yg"])
        self.assertIn("YQ", passkeys.deletions_of(saved.extras))
        self.assertEqual(self.window.saved, self.written[-1])

    def test_cancel_deletes_nothing(self) -> None:
        item = self.two_keys()
        self.window.saved = [item]
        with patch.object(self.window, "_confirm_delete_passkey", return_value=False):
            self.window.on_delete_passkey(item, "YQ")
        self.assertEqual(self.written, [])
        self.assertEqual(self.window.saved, [item])

    def test_deleting_the_only_passkey_of_a_passkey_only_login_removes_it_with_undo(self) -> None:
        item = passkey_only()
        self.window.saved = [item, SavedPassword("Mail", "secret")]
        with patch.object(self.window, "_confirm_delete_passkey", return_value=True) as confirm:
            self.window.on_delete_passkey(item, "Y3JlZC0x")
        self.assertTrue(confirm.call_args.kwargs["removes_login"])
        self.assertEqual([entry.name for entry in self.window.saved], ["Mail"])
        self.assertEqual(self.window.removed_entry, item)
        self.window.on_undo_remove()
        self.assertEqual(sorted(entry.name for entry in self.window.saved), ["Forum", "Mail"])

    def test_a_locked_vault_deletes_nothing(self) -> None:
        item = self.two_keys()
        self.window.saved = [item]
        self.window.vault_key = None
        with patch.object(self.window, "_confirm_delete_passkey") as confirm:
            self.window.on_delete_passkey(item, "YQ")
        confirm.assert_not_called()
        self.assertEqual(self.written, [])

    def test_edit_saves_a_passkey_only_login_with_no_password(self) -> None:
        item = passkey_only()
        self.window.saved = [item]

        def rename(dialog):
            entries = self.widgets(dialog, self.gtk.Entry)
            next(entry for entry in entries if entry.get_text() == "Forum").set_text("Forum account")
            self.assertTrue(any(text.startswith("Optional: this login has 1 passkey") for text in self.texts(dialog)))
            return self.gtk.ResponseType.OK

        with patch.object(self.gtk.Dialog, "run", rename):
            self.window.on_edit_entry(item)
        saved = self.written[-1][0]
        self.assertEqual((saved.name, saved.password), ("Forum account", ""))
        self.assertEqual(passkeys.passkeys_of(saved.extras), passkeys.passkeys_of(item.extras))

    def press_ok(self, action, change, press=None) -> None:
        """Answer the window [action] opens with OK, after [change] was saved to the login behind it."""

        def run(dialog):
            if press is not None:
                press(dialog)
            self.window.saved = [change(entry) if entry.name == "Forum" else entry for entry in self.window.saved]
            return self.gtk.ResponseType.OK

        with patch.object(self.gtk.Dialog, "run", run), patch.object(self.window, "on_copy_text"):
            action()

    def with_new_passkey(self, item: SavedPassword) -> SavedPassword:
        keys = [*passkeys.passkeys_of(item.extras), synthetic_key("bmV3")]
        return replace(item, extras={**item.extras, "passkeys": keys}, last_used="2026-12-20T08:00:00Z")

    def credentials(self, item: SavedPassword) -> list[str]:
        return [key["credential_id"] for key in passkeys.passkeys_of(item.extras)]

    def test_edit_keeps_a_passkey_a_website_saved_while_the_window_was_open(self) -> None:
        item = SavedPassword("Forum", "secret", username="sam", extras={"future": 1})
        self.window.saved = [item, SavedPassword("Mail", "secret")]

        def type_username(dialog):
            next(entry for entry in self.widgets(dialog, self.gtk.Entry) if entry.get_text() == "sam").set_text("sam2")

        self.press_ok(lambda: self.window.on_edit_entry(item), self.with_new_passkey, type_username)
        saved = next(entry for entry in self.window.saved if entry.name == "Forum")
        self.assertEqual((saved.username, saved.password, saved.last_used), ("sam2", "secret", "2026-12-20T08:00:00Z"))
        self.assertEqual((self.credentials(saved), saved.extras["future"]), (["bmV3"], 1))
        self.assertEqual(self.window.saved, self.written[-1])

    def test_edit_keeps_a_password_saved_while_the_window_was_open(self) -> None:
        item = SavedPassword("Forum", "old", username="sam")
        self.window.saved = [item]

        def star(dialog):
            next(box for box in self.widgets(dialog, self.gtk.CheckButton) if box.get_label() == "Favorite").set_active(True)

        self.press_ok(lambda: self.window.on_edit_entry(item), lambda entry: with_changed_password(entry, "newer"), star)
        (saved,) = self.window.saved
        self.assertEqual((saved.password, saved.favorite), ("newer", True))
        self.assertEqual([revision.password for revision in saved.history], ["old"])

    def test_replace_keeps_a_passkey_saved_while_it_asked(self) -> None:
        item = SavedPassword("Forum", "secret")
        self.window.saved = [item]
        self.press_ok(lambda: self.window.on_replace_password(item), self.with_new_passkey)
        (saved,) = self.window.saved
        self.assertNotEqual(saved.password, "secret")
        self.assertEqual(([revision.password for revision in saved.history], self.credentials(saved)), (["secret"], ["bmV3"]))

    def test_undo_brings_back_a_passkey_saved_while_remove_asked(self) -> None:
        self.window.saved = [SavedPassword("Forum", "secret")]
        self.press_ok(lambda: self.window.on_remove("Forum"), self.with_new_passkey)
        self.assertEqual(self.window.saved, [])
        self.window.on_undo_remove()
        self.assertEqual(self.credentials(self.window.saved[0]), ["bmV3"])

    def test_deleting_a_passkey_keeps_one_saved_while_it_asked(self) -> None:
        item = passkey_only()
        self.window.saved = [item]
        self.press_ok(lambda: self.window.on_delete_passkey(item, "Y3JlZC0x"), self.with_new_passkey)
        (saved,) = self.window.saved
        self.assertEqual(self.credentials(saved), ["bmV3"])
        self.assertIn("Y3JlZC0x", passkeys.deletions_of(saved.extras))

    def test_restore_takes_the_password_chosen_when_the_list_moved(self) -> None:
        item = with_changed_password(with_changed_password(SavedPassword("Forum", "first"), "second"), "third")
        self.window.saved = [with_changed_password(item, "fourth")]
        self.assertEqual([revision.password for revision in item.history], ["second", "first"])
        with patch.object(self.window, "on_copy_text"):
            self.window._restore_previous(item, 1)
        (saved,) = self.window.saved
        self.assertEqual(saved.password, "first")
        self.assertEqual([revision.password for revision in saved.history], ["fourth", "third", "second"])

    def test_windows_for_a_login_that_is_gone_change_nothing(self) -> None:
        item = SavedPassword("Forum", "secret")
        for action in (
            lambda: self.window.on_edit_entry(item),
            lambda: self.window.on_replace_password(item),
            lambda: self.window._restore_previous(with_changed_password(item, "new"), 0),
        ):
            self.window.saved = [SavedPassword("Mail", "secret")]
            with patch.object(self.gtk.Dialog, "run", return_value=self.gtk.ResponseType.OK):
                action()
            self.assertEqual(self.window.status.get_text(), "That login is gone.")
        self.assertEqual(self.written, [])


class OfflineTests(unittest.TestCase):
    def test_the_passkey_module_does_not_use_the_network(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "passkeys.py").read_text(encoding="utf-8")
        for module in NETWORK_MODULES:
            self.assertNotRegex(source, rf"(?m)^\s*(import|from)\s+{module}\b")


if __name__ == "__main__":
    unittest.main()
