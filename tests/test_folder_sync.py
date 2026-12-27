"""Several devices sharing one sync folder end up with the same vault."""

from __future__ import annotations

import contextlib
import json
import os
import random
import shutil
import stat
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import folder_sync as sync
import password_app
from vault_model import PasswordRevision, SavedPassword


def _material(passphrase: str = "shared-passphrase"):
    return password_app.new_vault_key(passphrase, password_app.new_recovery_key(), n=2**14)


def _stamp(second: int) -> str:
    minutes, seconds = divmod(second, 60)
    hours, minutes = divmod(minutes, 60)
    return f"2026-12-01T{hours:02d}:{minutes:02d}:{seconds:02d}Z"


class Device:
    """One device: its own vault list and sync settings, sharing [folder] with the others."""

    def __init__(self, folder: Path, material, items=None, device: str = ""):
        self.folder = folder
        self.material = material
        self.items: list[SavedPassword] = list(items or [])
        self.settings = sync.SyncSettings(str(folder), device, "")
        self.last = None

    def sync(self, second: int):
        outcome = sync.sync_folder(self.folder, self.settings, self.material, self.items, now=_stamp(second))
        self.settings = outcome.settings
        if outcome.items is not None:
            self.items = outcome.items
        self.last = outcome
        return outcome

    def entry(self, name: str) -> SavedPassword | None:
        return next((item for item in self.items if item.name == name), None)

    def names(self) -> list[str]:
        return sorted(item.name for item in self.items)

    def put(self, item: SavedPassword) -> None:
        self.items = [entry for entry in self.items if entry.name != item.name] + [item]

    def edit(self, name: str, second: int, /, **changes) -> None:
        """Like the app's windows: an edit moves modified, and a new password puts the old one in the history."""
        current = self.entry(name)
        if "password" in changes:
            changes["history"] = (PasswordRevision(current.password, _stamp(second)), *current.history)[:5]
        self.items = [replace(entry, modified=_stamp(second), **changes) if entry is current else entry
                      for entry in self.items]

    def remove(self, name: str) -> SavedPassword:
        gone = self.entry(name)
        self.items = [entry for entry in self.items if entry is not gone]
        return gone

    def change_key(self, new) -> None:
        """What the app does with this device's copy when its passphrase changes."""
        self.settings = sync.reseal_own_copy(self.settings, self.material, new)
        self.material = new


def _login(name: str, password: str, second: int = 0, **fields) -> SavedPassword:
    return SavedPassword(name, password, created=_stamp(second), modified=_stamp(second), **fields)


def _view(device: Device) -> list[tuple]:
    return sorted(
        (item.name, item.password, item.username, item.favorite, item.archived,
         tuple(revision.password for revision in item.history))
        for item in device.items
    )


@contextlib.contextmanager
def file_size_limit(size: int):
    """No file can grow past this size, as on a full disk: a write stops partway, and the next one fails."""
    import resource

    before = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, before[1]))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, before)


class FolderSyncTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.folder = Path(self.directory.name) / "Sync"
        self.folder.mkdir()
        self.material = _material()
        start = [_login("Email", "email-one"), _login("Bank", "bank-one", username="me")]
        self.a = Device(self.folder, self.material, start, "a" * 16)
        self.b = Device(self.folder, self.material, start, "b" * 16)

    def tearDown(self):
        self.directory.cleanup()

    def files(self) -> list[str]:
        return sorted(path.name for path in self.folder.iterdir())

    def settle(self, second: int, *devices: Device) -> None:
        devices = devices or (self.a, self.b)
        for round_ in range(2):
            for device in devices:
                device.sync(second + round_)

    def test_each_device_writes_only_its_own_sealed_file(self):
        self.settle(10)
        self.assertEqual(self.files(), [sync.file_name("a" * 16), sync.file_name("b" * 16)])
        blob = (self.folder / sync.file_name("a" * 16)).read_bytes()
        self.assertTrue(blob.startswith(b"LPV2"))
        self.assertNotIn(b"email-one", blob)
        with self.assertRaises(ValueError):
            password_app.open_vault_bytes("shared-passphrase", blob)
        copy = sync.decode_copy(password_app.same_key_bytes(blob, self.material))
        self.assertEqual(set(copy.entries), {"Email", "Bank"})
        mode = stat.S_IMODE(os.stat(self.folder / sync.file_name("a" * 16)).st_mode)
        if os.name == "posix":
            self.assertEqual(mode, 0o600)

    def test_every_file_is_written_in_binary_mode(self):
        marker = 1 << 30
        opened = []
        real_open = os.open

        def recording_open(path, flags, *args):
            if not Path(path).is_dir():  # Folders are opened only to flush them.
                opened.append((Path(path).name, flags))
            return real_open(path, flags & ~marker, *args)

        with patch.object(sync, "_BINARY", marker), patch.object(sync.os, "open", recording_open):
            self.settle(10)
        self.assertTrue(opened)
        self.assertEqual([name for name, flags in opened if not flags & marker], [])
        self.assertEqual(sync._BINARY, getattr(os, "O_BINARY", 0))

    def test_an_added_login_reaches_the_other_device(self):
        self.settle(10)
        self.a.put(_login("Shop", "shop-one", 20))
        self.a.sync(21)
        outcome = self.b.sync(22)
        self.assertEqual((outcome.added, outcome.updated, outcome.removed), (1, 0, 0))
        self.assertEqual(self.b.entry("Shop").password, "shop-one")

    def test_an_edit_wins_and_keeps_the_old_password_in_history(self):
        self.settle(10)
        self.b.edit("Email", 30, password="email-two")
        self.b.sync(31)
        self.a.sync(32)
        self.assertEqual(self.a.entry("Email").password, "email-two")
        self.assertIn("email-one", [revision.password for revision in self.a.entry("Email").history])

    def test_a_deletion_reaches_the_other_device_and_stays_deleted(self):
        stale = Device(self.folder, self.material, self.a.items, "c" * 16)
        self.settle(10, self.a, self.b, stale)
        self.a.remove("Bank")
        self.a.sync(40)
        outcome = self.b.sync(41)
        self.assertEqual(outcome.removed, 1)
        self.assertIsNone(self.b.entry("Bank"))
        # A device that was off when Bank was deleted still has it; syncing does not bring it back.
        stale.sync(50)
        self.assertIsNone(stale.entry("Bank"))
        self.settle(60, self.a, self.b, stale)
        self.assertEqual(self.a.names(), ["Email"])
        self.assertEqual(self.b.names(), ["Email"])

    def test_an_edit_after_a_deletion_brings_the_login_back(self):
        self.settle(10)
        self.a.remove("Bank")
        self.a.sync(40)
        self.b.edit("Bank", 45, password="bank-two")
        self.assertEqual(self.b.sync(46).kept, 1)
        self.a.sync(47)
        self.assertEqual(self.a.entry("Bank").password, "bank-two")
        self.settle(50)
        self.assertEqual(_view(self.a), _view(self.b))

    def test_a_deletion_after_an_edit_wins(self):
        self.settle(10)
        self.b.edit("Bank", 30, password="bank-two")
        self.b.sync(31)
        self.a.sync(35)
        self.a.remove("Bank")
        self.a.sync(40)
        self.b.sync(41)
        self.assertIsNone(self.b.entry("Bank"))

    def test_a_deletion_does_not_take_an_unseen_password_along(self):
        self.settle(10)
        self.b.edit("Bank", 30, password="bank-two")
        self.b.sync(31)
        self.a.remove("Bank")
        self.assertEqual(self.a.sync(40).kept, 1)
        self.settle(50)
        for device in (self.a, self.b):
            self.assertEqual(device.entry("Bank").password, "bank-two")
        # Removed again, now that this device has the new password.
        self.a.remove("Bank")
        self.assertEqual(self.a.sync(60).kept, 0)
        self.settle(70)
        self.assertEqual([self.a.names(), self.b.names()], [["Email"], ["Email"]])

    def test_undo_after_a_sync_keeps_the_login(self):
        self.settle(10)
        gone = self.a.remove("Bank")
        self.a.sync(20)
        self.a.items.append(gone)
        self.assertEqual(self.a.sync(25).removed, 0)
        self.settle(30)
        self.assertEqual([self.a.names(), self.b.names()], [["Bank", "Email"], ["Bank", "Email"]])

    def test_another_change_never_brings_an_old_password_back(self):
        """The password changed on one device, and then something else on one that had not synced yet."""
        used = {"credential_id": "YQ", "rp_id": "bank.example", "algorithm": -7, "private_key": "eA"}
        changes = {
            "a star": lambda device: device.put(replace(device.entry("Bank"), favorite=True)),
            "the archive": lambda device: device.put(replace(device.entry("Bank"), archived=True)),
            "a note": lambda device: device.edit("Bank", 40, notes="n"),
            "a website code": lambda device: device.edit(
                "Bank", 40, extras={**device.entry("Bank").extras, "totp": "JBSWY3DPEHPK3PXP"}),
            "a new name": lambda device: device.edit("Bank", 40, name="Credit union"),
            "a passkey sign-in": lambda device: device.put(replace(
                device.entry("Bank"), extras={"passkeys": [{**used, "last_used": _stamp(40)}]})),
        }
        for index, (what, change) in enumerate(changes.items()):
            with self.subTest(what):
                folder = Path(self.directory.name) / f"change-{index}"
                folder.mkdir()
                start = [_login("Bank", "bank-one", username="me", extras={"passkeys": [used]})]
                here, there = (Device(folder, self.material, start, letter * 16) for letter in "ab")
                self.settle(10, here, there)
                there.edit("Bank", 30, password="bank-two")
                there.sync(31)
                change(here)
                changed = here.items[0]
                self.settle(50, here, there)
                self.assertEqual(_view(here), _view(there))
                for device in (here, there):
                    (login,) = device.items
                    self.assertEqual(login.password, "bank-two")
                    self.assertEqual([revision.password for revision in login.history], ["bank-one"])
                    self.assertEqual((login.name, login.favorite, login.archived, login.notes, login.extras),
                                     (changed.name, changed.favorite, changed.archived, changed.notes, changed.extras))

    def test_edits_on_both_devices_keep_the_newer_and_save_the_other(self):
        self.settle(10)
        self.a.edit("Email", 20, password="from-a")
        self.b.edit("Email", 25, password="from-b")
        self.a.sync(30)
        self.b.sync(31)
        self.settle(40)
        for device in (self.a, self.b):
            entry = device.entry("Email")
            self.assertEqual(entry.password, "from-b")
            self.assertIn("from-a", [revision.password for revision in entry.history])
        self.assertEqual(_view(self.a), _view(self.b))

    def test_a_rename_moves_the_login(self):
        self.settle(10)
        bank = self.a.entry("Bank")
        self.a.remove("Bank")
        self.a.put(replace(bank, name="Credit union", modified=_stamp(20)))
        self.settle(30)
        self.assertEqual(self.b.names(), ["Credit union", "Email"])
        self.assertEqual(self.b.entry("Credit union").username, "me")

    def test_a_login_renamed_on_both_devices_stays_one_login(self):
        self.settle(10)
        self.a.edit("Bank", 20, name="Credit union")
        self.b.edit("Bank", 25, name="My bank")
        self.a.sync(30)
        self.settle(40)
        self.assertEqual(self.a.names(), ["Email", "My bank"])
        self.a.edit("My bank", 50, name="Bank")
        self.settle(60)
        self.assertEqual([self.a.names(), self.b.names()], [["Bank", "Email"], ["Bank", "Email"]])

    def test_two_accounts_saved_under_one_name_are_both_kept(self):
        self.settle(10)
        self.a.put(_login("Shop", "for-ann", 20, username="ann"))
        self.b.put(_login("Shop", "for-bob", 25, username="bob"))
        self.a.sync(30)
        self.settle(40)
        for device in (self.a, self.b):
            self.assertEqual({item.username: (item.name, item.password) for item in device.items if "Shop" in item.name},
                             {"ann": ("Shop", "for-ann"), "bob": ("Shop (2)", "for-bob")})

    def test_favorite_and_archive_changes_sync_without_a_new_modified_time(self):
        self.settle(10)
        self.a.put(replace(self.a.entry("Email"), favorite=True))
        self.a.put(replace(self.a.entry("Bank"), archived=True))
        self.settle(20)
        self.assertTrue(self.b.entry("Email").favorite)
        self.assertTrue(self.b.entry("Bank").archived)

    def test_copying_a_password_does_not_undo_an_edit_elsewhere(self):
        self.settle(10)
        self.b.edit("Email", 20, password="email-two")
        self.b.sync(21)
        self.a.put(replace(self.a.entry("Email"), last_used=_stamp(25)))
        self.a.sync(26)
        self.b.sync(27)
        for device in (self.a, self.b):
            self.assertEqual(device.entry("Email").password, "email-two")
            self.assertEqual(device.entry("Email").last_used, _stamp(25))

    def test_the_first_sync_after_an_update_changes_nothing(self):
        """The copies are from 1.39.0: one time for a whole login, and removals with only a name."""
        self.settle(10)
        self.b.edit("Email", 20, password="email-two")
        gone = self.a.remove("Bank")
        self.settle(30)
        for device in (self.a, self.b):
            path = self.folder / sync.file_name(device.settings.device)
            data = json.loads(password_app.same_key_bytes(path.read_bytes(), self.material))
            for row in data["entries"]:
                del row["others"], row["fields"]
            data["deleted"] = [{"name": row["name"], "deleted": row["deleted"]} for row in data["deleted"]]
            blob = password_app.seal_bytes(self.material, json.dumps(data).encode())
            path.write_bytes(blob)
            device.settings = replace(device.settings, written=sync.hashlib.sha256(blob).hexdigest())
        before = _view(self.a)
        for device in (self.a, self.b):
            outcome = device.sync(100)
            self.assertTrue(outcome.wrote)  # In the new format, from now on.
            self.assertIsNone(outcome.items)
        self.settle(110)
        self.assertEqual([_view(self.a), _view(self.b)], [before, before])
        # A device that was off, with the login that was removed and the old password.
        stale = Device(self.folder, self.material, [_login("Email", "email-one"), gone], "c" * 16)
        stale.sync(120)
        self.assertEqual([(item.name, item.password) for item in stale.items], [("Email", "email-two")])

    def test_nothing_is_written_when_nothing_changed(self):
        self.settle(10)
        own = self.folder / sync.file_name("a" * 16)
        before = own.read_bytes()
        outcome = self.a.sync(100)
        self.assertFalse(outcome.wrote)
        self.assertIsNone(outcome.items)
        self.assertEqual(own.read_bytes(), before)

    def test_first_sync_of_two_copies_prefers_the_more_recent_edit(self):
        self.b.edit("Email", 50, password="edited-before-sync")
        self.b.sync(60)
        self.a.sync(70)
        self.assertEqual(self.a.entry("Email").password, "edited-before-sync")

    def test_a_copy_with_another_passphrase_is_counted_not_read(self):
        other_material = _material("another-passphrase")
        other = Device(self.folder, other_material, [_login("Secret", "x")], "d" * 16)
        other.sync(5)
        outcome = self.a.sync(10)
        self.assertEqual(outcome.other_passphrase, 1)
        self.assertIsNone(self.a.entry("Secret"))
        found = sync.unlock_other_copy(self.folder, self.a.settings, self.material, "another-passphrase")
        self.assertIsNotNone(found)
        self.assertEqual(found.key, other_material.key)
        self.assertIsNone(sync.unlock_other_copy(self.folder, self.a.settings, self.material, "wrong-passphrase"))

    def test_a_half_copied_file_is_skipped_until_it_is_complete(self):
        self.b.put(_login("Shop", "shop-one", 5))
        self.b.sync(6)
        path = self.folder / sync.file_name("b" * 16)
        whole = path.read_bytes()
        path.write_bytes(whole[: len(whole) // 2])
        outcome = self.a.sync(10)
        self.assertEqual(outcome.unreadable, 1)
        self.assertIsNone(self.a.entry("Shop"))
        path.write_bytes(whole)
        self.a.sync(11)
        self.assertEqual(self.a.entry("Shop").password, "shop-one")

    def test_conflict_copies_from_sync_tools_are_read(self):
        self.b.put(_login("Shop", "shop-one", 5))
        self.b.sync(6)
        own = self.folder / sync.file_name("b" * 16)
        own.rename(self.folder / f"local-password-{'b' * 16}.sync-conflict-20261201-120000-ABCDEFG.lpsync")
        self.a.sync(10)
        self.assertEqual(self.a.entry("Shop").password, "shop-one")
        for name in ("local-password-0123.lpsync", "notes.lpsync", "local-password-zzzzzzzzzzzzzzzz.lpsync"):
            self.assertIsNone(sync.FILE_PATTERN.match(name))

    def test_two_computers_with_one_device_name_split_without_losing_logins(self):
        self.settle(10)
        clone = Device(self.folder, self.material, self.a.items + [_login("Only on clone", "c")], "a" * 16)
        clone.settings = replace(self.a.settings)
        clone.sync(20)
        outcome = self.a.sync(30)
        self.assertNotEqual(self.a.settings.device, "a" * 16)
        self.assertEqual(outcome.removed, 0)
        self.assertEqual(self.a.entry("Only on clone").password, "c")
        self.assertNotIn(sync.file_name("a" * 16), self.files())

    def test_a_login_removed_before_a_passphrase_change_stays_removed(self):
        old, changed = _material(), _material("changed-passphrase")
        start = [_login("Email", "email-one"), _login("Bank", "bank-one")]
        a, b = (Device(self.folder, old, start, letter * 16) for letter in "ab")
        for second in range(10, 14):
            (a, b)[second % 2].sync(second)
        a.remove("Bank")
        a.sync(20)
        # b has not synced since. a changes its passphrase, and b takes the new one over.
        a.change_key(changed)
        own = (self.folder / sync.file_name("a" * 16)).read_bytes()
        self.assertIsNone(sync.same_key_bytes(own, old))
        self.assertEqual(a.sync(30).other_passphrase, 1)
        b.change_key(sync.unlock_other_copy(self.folder, b.settings, old, "changed-passphrase"))
        for second in range(40, 46):
            (a, b)[second % 2].sync(second)
        self.assertEqual([a.names(), b.names()], [["Email"], ["Email"]])
        self.assertEqual([a.settings.device, b.settings.device], ["a" * 16, "b" * 16])
        self.assertEqual(a.last.other_passphrase, 0)

    def test_a_copy_that_is_not_this_devices_last_one_is_not_sealed_again(self):
        old, changed = _material(), _material("changed-passphrase")
        a = Device(self.folder, old, [_login("Email", "email-one")], "a" * 16)
        a.sync(1)
        path = self.folder / sync.file_name("a" * 16)
        before = path.read_bytes()
        for settings in (replace(a.settings, written=""), replace(a.settings, written="0" * 64),
                         replace(a.settings, device=""), sync.SyncSettings()):
            self.assertEqual(sync.reseal_own_copy(settings, old, changed), settings)
        self.assertEqual(sync.reseal_own_copy(a.settings, changed, changed), a.settings, "sealed with another key")
        self.assertEqual(path.read_bytes(), before)
        with patch.object(sync, "_write_atomic", side_effect=OSError):
            self.assertEqual(sync.reseal_own_copy(a.settings, old, changed), a.settings)

    def test_a_file_only_the_old_passphrase_opens_is_listed_and_can_be_removed(self):
        old, changed = _material(), _material("changed-passphrase")
        Device(self.folder, old, [_login("Lost", "x")], "d" * 16).sync(1)
        lost = self.folder / sync.file_name("d" * 16)
        shutil.copy(lost, self.folder / f"local-password-{'d' * 16}.sync-conflict-1.lpsync")
        a, b = (Device(self.folder, changed, [_login("Email", "email-one")], letter * 16) for letter in "ab")
        for second in range(10, 14):
            (a, b)[second % 2].sync(second)
        self.assertEqual(a.last.other_passphrase, 2)
        self.assertEqual(a.last.locked, ("d" * 16,))
        self.assertTrue(sync.remove_locked_files(self.folder, "b" * 16, changed), "a file this vault opens stays")
        with patch.object(Path, "unlink", side_effect=PermissionError):
            self.assertFalse(sync.remove_locked_files(self.folder, "d" * 16, changed))
        self.assertTrue(sync.remove_locked_files(self.folder, "d" * 16, changed))
        self.assertEqual({path.name for path in self.folder.glob("*.lpsync")},
                         {sync.file_name(letter * 16) for letter in "ab"})
        self.assertEqual(a.sync(20).locked, ())

    def test_a_replaced_vault_merges_instead_of_deleting(self):
        self.settle(10)
        self.a.items = [self.a.entry("Email")]
        self.a.settings = sync.forget_base(self.a.settings)
        outcome = self.a.sync(20)
        self.assertEqual(outcome.removed, 0)
        self.assertEqual(self.a.names(), ["Bank", "Email"])
        self.b.sync(21)
        self.assertEqual(self.b.names(), ["Bank", "Email"])
        self.assertEqual(len(self.files()), 2)

    def test_old_deletions_are_forgotten(self):
        self.settle(10)
        self.a.remove("Bank")
        self.a.sync(20)
        base = sync.decode_copy(password_app.same_key_bytes((self.folder / sync.file_name("a" * 16)).read_bytes(), self.material))
        self.assertEqual(list(base.deleted), [("Bank", _stamp(0))])
        later = sync.merge(self.a.items, base, [], "a" * 16, "2027-07-01T00:00:00Z")
        self.assertEqual(later.copy.deleted, {})

    def test_a_copy_from_a_newer_version_is_not_read(self):
        raw = sync.encode_copy(sync.DeviceCopy("e" * 16, _stamp(1), {}, {})).replace(b'"version": 1', b'"version": 4')
        (self.folder / sync.file_name("e" * 16)).write_bytes(password_app.seal_bytes(self.material, raw))
        with self.assertRaisesRegex(ValueError, "newer version"):
            sync.decode_copy(raw)
        self.assertEqual(self.a.sync(10).unreadable, 1)

    def test_a_copy_with_malformed_times_is_not_read(self):
        self.a.remove("Bank")
        self.settle(10, self.a)
        copy = sync.merge([_login("Email", "email-one")], None, [], "e" * 16, _stamp(1)).copy
        good = json.loads(sync.encode_copy(copy))
        good["deleted"] = [{"name": "Bank", "deleted": _stamp(1), "created": _stamp(0), "others": _stamp(0)}]
        self.assertEqual(sync.decode_copy(json.dumps(good).encode()).deleted["Bank", _stamp(0)].ids, (f"{_stamp(0)} Bank",))
        for part, key, value in (("entries", "others", 5), ("entries", "fields", []), ("entries", "fields", {"url": 5}),
                                 ("entries", "ids", "x"), ("entries", "ids", [5]), ("deleted", "created", 5),
                                 ("deleted", "others", None), ("deleted", "ids", {})):
            with self.subTest(f"{part} {key} {value}"):
                bad = json.loads(json.dumps(good))
                bad[part][0][key] = value
                with self.assertRaisesRegex(ValueError, "damaged"):
                    sync.decode_copy(json.dumps(bad).encode())

    def test_a_missing_folder_or_locked_vault_is_refused(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            sync.sync_folder(self.folder / "gone", self.a.settings, self.material, self.a.items)
        with self.assertRaisesRegex(ValueError, "Unlock"):
            sync.sync_folder(self.folder, self.a.settings, None, self.a.items)

    def test_settings_round_trip_privately(self):
        path = Path(self.directory.name) / "sync.json"
        settings = sync.SyncSettings(str(self.folder), "0123456789abcdef", "f" * 64)
        sync.store_settings(settings, path)
        self.assertEqual(sync.load_settings(path), settings)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        path.write_text("not json", encoding="utf-8")
        self.assertEqual(sync.load_settings(path), sync.SyncSettings())

    @unittest.skipUnless(os.name == "posix", "needs a file size limit")
    def test_a_full_disk_keeps_the_last_copy_and_settings(self):
        self.settle(10)
        own, settings = self.folder / sync.file_name(self.a.settings.device), Path(self.directory.name) / "sync.json"
        sync.store_settings(self.a.settings, settings)
        before = own.read_bytes()
        self.a.put(replace(_login("Notes", "x", 20), notes="n" * 5000))
        with file_size_limit(len(before) + 100), self.assertRaises(OSError):
            self.a.sync(21)
        with file_size_limit(20), self.assertRaises(OSError):
            sync.store_settings(replace(self.a.settings, written=""), settings)
        self.assertEqual(own.read_bytes(), before)
        self.assertEqual(sync.load_settings(settings), self.a.settings)
        self.assertEqual([path.name for path in [*self.folder.iterdir(), *settings.parent.iterdir()] if path.suffix == ".tmp"], [])
        self.a.sync(22)
        self.b.sync(23)
        self.assertIn("Notes", [item.name for item in self.b.items])

    def test_random_edits_on_three_devices_converge(self):
        rng = random.Random(20261201)
        names = [f"Site {index}" for index in range(6)]
        for trial in range(60):
            folder = Path(self.directory.name) / f"trial-{trial}"
            folder.mkdir()
            start = [_login(name, f"{name}-0") for name in names[:3]]
            devices = [Device(folder, self.material, start, f"{index:x}" * 16) for index in range(3)]
            gone: dict[str, SavedPassword] = {}
            second = 100
            for step in range(30):
                second += rng.choice((0, 1, 2))
                device = rng.choice(devices)
                action = rng.random()
                name = rng.choice(names)
                current = device.entry(name)
                if action < 0.3:
                    if current is None:
                        device.put(_login(name, f"{name}-{step}", second))
                    else:
                        device.edit(name, second, password=f"{name}-{step}")
                elif action < 0.4 and current is not None:
                    gone[device.settings.device] = device.remove(name)
                elif action < 0.45 and current is not None and device.entry(f"{name}!") is None:
                    device.edit(name, second, name=f"{name}!")
                elif action < 0.5 and current is None and gone.get(device.settings.device, current) is not None:
                    back = gone.pop(device.settings.device)
                    if device.entry(back.name) is None:
                        device.items.append(back)
                elif action < 0.55 and current is not None:
                    device.put(replace(current, favorite=not current.favorite))
                elif action < 0.6 and current is not None:
                    device.put(replace(current, last_used=_stamp(second)))
                else:
                    device.sync(second)
            for _round in range(3):
                for device in devices:
                    second += 1
                    device.sync(second)
            views = [_view(device) for device in devices]
            self.assertEqual(views[0], views[1], f"trial {trial}")
            self.assertEqual(views[1], views[2], f"trial {trial}")
            for device in devices:
                self.assertFalse(device.sync(second + 10).wrote, f"trial {trial} keeps rewriting")

    def test_random_edits_end_with_the_newest_password_and_notes(self):
        """The devices sync after every change, as the apps do, but swap their copies only now and then."""
        rng = random.Random(20261227)
        for trial in range(40):
            folders = [Path(self.directory.name) / f"newest-{trial}-{index}" for index in range(3)]
            for folder in folders:
                folder.mkdir()
            devices = [Device(folder, self.material, [_login("Site", "0")], f"{index:x}" * 16)
                       for index, folder in enumerate(folders)]

            def meet(second: int, *indexes: int) -> None:
                for index in indexes:
                    devices[index].sync(second)
                    for other in indexes:
                        if other != index:
                            shutil.copy(folders[index] / sync.file_name(devices[index].settings.device), folders[other])

            meet(10, 0, 1, 2)
            newest = {"password": "0", "notes": ""}
            second = 100
            for step in range(20):
                second += rng.randint(2, 5)
                index, action = rng.randrange(3), rng.random()
                device = devices[index]
                if action < 0.5:
                    field = rng.choice(("password", "notes"))
                    device.edit("Site", second, **{field: f"{field}-{step}"})
                    newest[field] = f"{field}-{step}"
                elif action < 0.75:
                    device.put(replace(device.entry("Site"), favorite=not device.entry("Site").favorite))
                else:
                    meet(second, index, (index + 1) % 3)
                device.sync(second + 1)
            for round_ in range(3):
                meet(second + 10 + round_, 0, 1, 2)
            for device in devices:
                (login,) = device.items
                self.assertEqual((login.password, login.notes), (newest["password"], newest["notes"]), f"trial {trial}")


class ManageDevicesTests(unittest.TestCase):
    """Removing a device another device no longer uses: its file goes, nothing is lost."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.folder = Path(self.directory.name) / "Sync"
        self.folder.mkdir()
        self.material = _material()
        self.computer = Device(self.folder, self.material, [_login("Email", "one")], device="a" * 16)
        self.old_phone = Device(self.folder, self.material, device="c" * 16)
        self.new_phone = Device(self.folder, self.material, device="d" * 16)

    def tearDown(self):
        self.directory.cleanup()

    def test_each_copy_says_what_kind_of_device_wrote_it(self):
        with patch.object(sync.sys, "platform", "win32"):
            self.computer.sync(1)
        outcome = self.old_phone.sync(2)
        self.assertEqual([(peer.device, peer.kind) for peer in outcome.peers], [("a" * 16, "windows")])

    def test_a_removed_device_is_deleted_everywhere_and_its_logins_stay(self):
        self.computer.sync(1)
        self.old_phone.put(_login("Only on the old phone", "x", 2))
        self.old_phone.sync(3)
        self.new_phone.sync(4)
        self.assertEqual(self.computer.sync(5).devices, 2)

        outcome = sync.sync_folder(self.folder, self.computer.settings, self.material, self.computer.items,
                                   now=_stamp(6), forget={"c" * 16: _stamp(6)})
        self.computer.settings = outcome.settings
        self.computer.items = outcome.items or self.computer.items
        self.assertFalse((self.folder / sync.file_name("c" * 16)).exists())
        self.assertEqual([peer.device for peer in outcome.peers], ["d" * 16])
        self.assertEqual(outcome.devices, 1)
        self.assertIn("Only on the old phone", self.computer.names())

        # The new phone learns of the removal from the computer's copy and no longer counts it.
        self.assertEqual(self.new_phone.sync(7).devices, 1)
        self.assertIn("Only on the old phone", self.new_phone.names())

    def test_a_removed_device_that_is_still_used_comes_back_after_its_next_change(self):
        self.computer.sync(1)
        self.old_phone.sync(2)
        outcome = sync.sync_folder(self.folder, self.computer.settings, self.material, self.computer.items,
                                   now=_stamp(3), forget={"c" * 16: _stamp(3)})
        self.computer.settings = outcome.settings
        self.assertEqual(outcome.devices, 0)
        self.old_phone.put(_login("New on the phone", "y", 4))
        self.old_phone.sync(5)
        self.assertEqual(self.computer.sync(6).devices, 1)
        self.assertIn("New on the phone", self.computer.names())

    def test_copies_round_trip_kind_and_removals_and_ignore_unknown_kinds(self):
        copy = sync.DeviceCopy("a" * 16, _stamp(1), {}, {}, "iphone", {"c" * 16: _stamp(1)})
        self.assertEqual(sync.decode_copy(sync.encode_copy(copy)), copy)
        odd = sync.encode_copy(replace(copy, kind="toaster", forgotten={}))
        self.assertEqual(sync.decode_copy(odd).kind, "")
        plain = sync.encode_copy(replace(copy, kind="", forgotten={}))
        self.assertNotIn(b"forgotten", plain)
        self.assertNotIn(b"kind", plain)


class JoinFolderTests(unittest.TestCase):
    """A device with no vault joins the vault its other devices share in a sync folder."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.folder = Path(self.directory.name) / "Sync"
        self.folder.mkdir()
        self.recovery = password_app.new_recovery_key()
        self.material = password_app.new_vault_key("shared-passphrase", self.recovery, n=2**14)
        self.a = Device(self.folder, self.material, [_login("Email", "email-one")], "a" * 16)
        self.b = Device(self.folder, self.material, [_login("Bank", "bank-one")], "b" * 16)
        self.a.sync(1)
        self.b.sync(2)
        self.a.sync(3)

    def tearDown(self):
        self.directory.cleanup()

    def test_joins_with_the_passphrase_and_merges_every_device(self):
        joined = sync.join_folder(self.folder, "shared-passphrase", now=_stamp(10))
        self.assertEqual(sorted(item.name for item in joined.items), ["Bank", "Email"])
        self.assertEqual(joined.devices, 2)
        self.assertEqual(joined.settings.folder, str(self.folder))
        self.assertRegex(joined.settings.device, r"^[0-9a-f]{16}$")
        self.assertNotIn(joined.settings.device, ("a" * 16, "b" * 16))
        self.assertEqual(joined.settings.written, "")
        # Same key as the others: same passphrase and recovery key, and their files open with it.
        self.assertEqual(joined.material.key, self.material.key)
        self.assertEqual(joined.material.passphrase_wrap, self.material.passphrase_wrap)
        self.assertEqual(joined.material.recovery_wrap, self.material.recovery_wrap)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()),
                         [sync.file_name("a" * 16), sync.file_name("b" * 16)])

    def test_the_recovery_key_also_joins(self):
        joined = sync.join_folder(self.folder, "  " + self.recovery.upper() + " ", now=_stamp(10))
        self.assertEqual(joined.material.key, self.material.key)
        self.assertEqual(sorted(item.name for item in joined.items), ["Bank", "Email"])

    def test_the_joined_device_then_syncs_like_the_others(self):
        joined = sync.join_folder(self.folder, "shared-passphrase", now=_stamp(10))
        c = Device(self.folder, joined.material, joined.items, joined.settings.device)
        c.put(_login("Shop", "shop-one", 11))
        c.sync(11)
        self.assertFalse(c.last.removed)
        for device in (self.a, self.b):
            device.sync(12)
            self.assertEqual(device.names(), ["Bank", "Email", "Shop"])

    def test_a_wrong_passphrase_opens_nothing(self):
        with self.assertRaisesRegex(ValueError, "did not open the files in this folder"):
            sync.join_folder(self.folder, "not-the-passphrase")

    def test_an_empty_folder_says_no_device_synced(self):
        empty = Path(self.directory.name) / "Empty"
        empty.mkdir()
        (empty / "notes.txt").write_text("not a device file")
        with self.assertRaisesRegex(ValueError, "No other device has synced"):
            sync.join_folder(empty, "shared-passphrase")

    def test_a_missing_folder_is_refused(self):
        with self.assertRaisesRegex(ValueError, "sync folder is missing"):
            sync.join_folder(Path(self.directory.name) / "Gone", "shared-passphrase")

    def test_copies_under_another_passphrase_are_counted_not_read(self):
        other = Device(self.folder, _material("another-passphrase"), [_login("Secret", "s")], "c" * 16)
        other.sync(4)
        joined = sync.join_folder(self.folder, "shared-passphrase", now=_stamp(10))
        self.assertEqual(sorted(item.name for item in joined.items), ["Bank", "Email"])
        self.assertEqual(joined.other_passphrase, 1)

    def test_a_damaged_copy_is_skipped(self):
        (self.folder / sync.file_name("d" * 16)).write_bytes(b"LPV2" + b"\0" * 40)
        joined = sync.join_folder(self.folder, "shared-passphrase", now=_stamp(10))
        self.assertEqual(sorted(item.name for item in joined.items), ["Bank", "Email"])


class CloudPlaceholderTests(unittest.TestCase):
    """macOS 12 and 13 list iCloud Drive files that are not downloaded as .<name>.icloud."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.folder = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def test_placeholders_name_the_file_they_stand_for(self):
        name = sync.file_name("e" * 16)
        (self.folder / f".{name}.icloud").write_bytes(b"plist")
        (self.folder / ".other.txt.icloud").write_bytes(b"plist")
        (self.folder / sync.file_name("f" * 16)).write_bytes(b"x")
        self.assertEqual(sync.cloud_placeholders(self.folder), [self.folder / name])
        # Once downloaded, the real file is there and nothing is waiting.
        (self.folder / name).write_bytes(b"x")
        self.assertEqual(sync.cloud_placeholders(self.folder), [])

    def test_downloads_are_asked_for_only_on_macos(self):
        (self.folder / f".{sync.file_name('e' * 16)}.icloud").write_bytes(b"plist")
        with patch.object(sync, "_start_cloud_downloads") as start, patch.object(sync.sys, "platform", "linux"):
            self.assertEqual(sync.request_cloud_downloads(self.folder), 1)
        start.assert_not_called()
        with patch.object(sync, "_start_cloud_downloads") as start, patch.object(sync.sys, "platform", "darwin"):
            self.assertEqual(sync.request_cloud_downloads(self.folder), 1)
        start.assert_called_once_with([self.folder / sync.file_name("e" * 16)])

    def test_sync_and_join_report_files_still_downloading(self):
        (self.folder / f".{sync.file_name('e' * 16)}.icloud").write_bytes(b"plist")
        device = Device(self.folder, _material(), [_login("Email", "e")], "a" * 16)
        with patch.object(sync, "_start_cloud_downloads"):
            self.assertEqual(device.sync(1).waiting, 1)
            only = self.folder / "Only"
            only.mkdir()
            (only / f".{sync.file_name('e' * 16)}.icloud").write_bytes(b"plist")
            with self.assertRaisesRegex(ValueError, "still downloading from iCloud Drive"):
                sync.join_folder(only, "shared-passphrase")

class SharedVectorTests(unittest.TestCase):
    """The same cases FolderSyncTest.kt checks on Android and FolderSyncTests.swift on the iPhone."""

    def check(self, name: str, at_least: int) -> None:
        source = Path(__file__).resolve().parents[1] / "android/vault/src/test/resources" / name
        cases = json.loads(source.read_text(encoding="utf-8"))["cases"]
        self.assertGreaterEqual(len(cases), at_least)

        def as_copy(data):
            raw = {"format": sync.SYNC_FORMAT, "version": sync.CODE_SYNC_VERSION, **data}
            return sync.decode_copy(json.dumps(raw).encode())

        for case in cases:
            with self.subTest(case["name"]):
                result = sync.merge(
                    [password_app._entry_from_json(entry) for entry in case["local"]],
                    as_copy(case["base"]) if case["base"] else None,
                    [as_copy(peer) for peer in case["peers"]],
                    case["device"],
                    case["now"],
                    forget=case.get("forget"),
                )
                expect = case["expect"]
                written = json.loads(sync.encode_copy(result.copy))
                self.assertEqual(written["entries"], expect["entries"])
                self.assertEqual(written["deleted"], expect["deleted"])
                self.assertEqual([password_app._entry_to_json(item) for item in result.items],
                                 [row["entry"] for row in expect["entries"]])
                for count in ("added", "updated", "removed", "conflicts", "clamped", "kept"):
                    self.assertEqual(getattr(result, count), expect[count], count)
                self.assertEqual(result.copy.forgotten, expect["forgotten"])

    def test_merge_matches_the_shared_vectors(self):
        self.check("sync_vectors.json", 50)

    def test_merge_matches_the_random_vectors(self):
        self.check("sync_random_vectors.json", 40)


if __name__ == "__main__":
    unittest.main()
