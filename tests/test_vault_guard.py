"""One running copy per vault, and no silent overwrite when the file changed elsewhere."""

from __future__ import annotations

import errno
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import password_app
from tools.legacy_vault import legacy_key, write_legacy

ROOT = Path(__file__).resolve().parent.parent
FAST_N = 2**14


def run_python(code: str, data_home: str, **kwargs) -> subprocess.Popen:
    environment = dict(os.environ, XDG_DATA_HOME=data_home, PYTHONPATH=str(ROOT))
    return subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(code)],
        env=environment,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **kwargs,
    )


class GuardTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        self.material = password_app.new_vault_key(
            "correct horse battery", password_app.new_recovery_key(), n=FAST_N
        )
        self.path = password_app.vault_path()

    def tearDown(self) -> None:
        self.environment.stop()
        self.directory.cleanup()

    def write(self, *names: str, **kwargs) -> str:
        items = [password_app.SavedPassword(name, f"Synthetic-{name}-Value-42!") for name in names]
        return password_app.write_vault(self.material, items, auto_backup=False, **kwargs)

    def names_on_disk(self) -> list[str]:
        items = password_app.items_from_same_vault(self.path.read_bytes(), self.material)
        return [item.name for item in items]


class FingerprintTests(GuardTestCase):
    def test_fingerprint_follows_the_file(self) -> None:
        self.assertIsNone(password_app.vault_fingerprint())
        self.write("Mail")
        first = password_app.vault_fingerprint()
        self.assertRegex(first, r"^[0-9a-f]{64}$")
        self.write("Mail", "Bank")
        self.assertNotEqual(password_app.vault_fingerprint(), first)

    def test_write_returns_the_fingerprint_of_what_it_wrote(self) -> None:
        written = self.write("Mail")
        self.assertEqual(written, password_app.vault_fingerprint())

    def test_an_lpv1_key_is_refused(self) -> None:
        legacy = legacy_key("correct horse battery", n=FAST_N)
        with self.assertRaises(ValueError) as refused:
            password_app.write_vault(legacy, [password_app.SavedPassword("Mail", "x")], auto_backup=False)
        self.assertIn("can only be read", str(refused.exception))
        self.assertFalse(self.path.exists())

    def test_matching_fingerprint_writes(self) -> None:
        self.write("Mail")
        self.write("Mail", "Bank", expect_fingerprint=password_app.vault_fingerprint())
        self.assertEqual(self.names_on_disk(), ["Mail", "Bank"])

    def test_changed_file_is_not_overwritten(self) -> None:
        self.write("Mail")
        seen = password_app.vault_fingerprint()
        self.write("Mail", "Elsewhere")
        with self.assertRaises(password_app.VaultChangedError):
            self.write("Mail", "Here", expect_fingerprint=seen)
        self.assertEqual(self.names_on_disk(), ["Mail", "Elsewhere"])

    def test_expecting_no_file(self) -> None:
        self.write("First", expect_fingerprint=None)
        with self.assertRaises(password_app.VaultChangedError):
            self.write("Second", expect_fingerprint=None)
        self.assertEqual(self.names_on_disk(), ["First"])

    def test_passphrase_change_refuses_a_changed_file_and_keeps_backups(self) -> None:
        self.write("Mail")
        seen = password_app.vault_fingerprint()
        backup = password_app.backup_vault_file(self.path)
        self.write("Mail", "Elsewhere")
        after_sync = self.path.read_bytes()
        with self.assertRaises(password_app.VaultChangedError):
            password_app.change_vault_credentials(
                [password_app.SavedPassword("Mail", "x")],
                "another horse battery staple",
                path=self.path,
                n=FAST_N,
                expect_fingerprint=seen,
            )
        self.assertEqual(self.path.read_bytes(), after_sync)
        self.assertEqual(password_app.list_vault_backups(self.path), [backup])

    def test_passphrase_change_with_a_matching_fingerprint(self) -> None:
        self.write("Mail")
        password_app.backup_vault_file(self.path)
        items = password_app.items_from_same_vault(self.path.read_bytes(), self.material)
        password_app.change_vault_credentials(
            items,
            "another horse battery staple",
            path=self.path,
            n=FAST_N,
            expect_fingerprint=password_app.vault_fingerprint(),
        )
        self.assertEqual(password_app.open_vault("another horse battery staple")[1], items)
        self.assertEqual(password_app.list_vault_backups(self.path), [])

    def test_received_vault_does_not_replace_one_that_appeared(self) -> None:
        other = password_app.new_vault_key("other horse battery", password_app.new_recovery_key(), n=FAST_N)
        sent = Path(self.directory.name) / "sent.vault"
        password_app.write_vault(other, [], sent)
        received = sent.read_bytes()
        self.write("Mail")
        with self.assertRaises(password_app.VaultChangedError):
            password_app.store_vault_blob(received, expect_fingerprint=None)
        self.assertEqual(self.names_on_disk(), ["Mail"])

    def test_writes_wait_for_another_process_holding_the_write_lock(self) -> None:
        self.write("Mail")
        with password_app._vault_write_lock(self.path):
            writer = run_python(
                """
                import password_app
                material = password_app.new_vault_key("correct horse battery", password_app.new_recovery_key(), n=2**14)
                password_app.write_vault(material, [], auto_backup=False)
                print("written")
                """,
                self.directory.name,
            )
            time.sleep(1.0)
            self.assertIsNone(writer.poll(), "the write should wait for the lock")
        out, err = writer.communicate(timeout=30)
        self.assertEqual(out.strip(), "written", err)

    def test_saves_still_work_where_folders_cannot_lock(self) -> None:
        self.write("Mail")
        seen = password_app.vault_fingerprint()
        unsupported = OSError(errno.ENOLCK, "No locks available")
        with patch("password_app._lock_stream", side_effect=unsupported):
            self.write("Mail", "Bank", expect_fingerprint=seen)
            self.assertEqual(self.names_on_disk(), ["Mail", "Bank"])
            with self.assertRaises(password_app.VaultChangedError):
                self.write("Mail", "Stale", expect_fingerprint=seen)
        self.assertEqual(self.names_on_disk(), ["Mail", "Bank"])

    def test_other_lock_failures_stop_the_save(self) -> None:
        self.write("Mail")
        with patch("password_app._lock_stream", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaises(OSError):
                self.write("Mail", "Bank")
        self.assertEqual(self.names_on_disk(), ["Mail"])


class InstanceLockTests(GuardTestCase):
    HOLD = """
        import sys, time, password_app
        lock = password_app.InstanceLock(password_app.instance_lock_path())
        print(lock.acquire(), flush=True)
        time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 0)
        """

    def try_from_other_process(self) -> str:
        probe = run_python(self.HOLD, self.directory.name)
        out, err = probe.communicate(timeout=30)
        return out.strip() or err

    def test_second_copy_is_refused_until_the_first_releases(self) -> None:
        lock = password_app.InstanceLock(password_app.instance_lock_path())
        self.assertTrue(lock.acquire())
        try:
            self.assertEqual(self.try_from_other_process(), "False")
        finally:
            lock.release()
        self.assertEqual(self.try_from_other_process(), "True")

    def test_lock_is_freed_when_the_holder_dies(self) -> None:
        holder = run_python(self.HOLD.replace("else 0", "else 60"), self.directory.name)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "True")
            lock = password_app.InstanceLock(password_app.instance_lock_path())
            self.assertFalse(lock.acquire())
            holder.kill()
            holder.wait(timeout=30)
            self.assertTrue(lock.acquire())
            lock.release()
        finally:
            if holder.poll() is None:
                holder.kill()
            holder.communicate()

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_lock_creates_a_private_folder(self) -> None:
        lock = password_app.InstanceLock(password_app.instance_lock_path())
        self.assertTrue(lock.acquire())
        lock.release()
        self.assertEqual(password_app.instance_lock_path().parent.stat().st_mode & 0o777, 0o700)

    def test_only_a_held_lock_counts_as_another_copy(self) -> None:
        cases = [
            (errno.EWOULDBLOCK, False),
            (errno.EACCES, False),
            (errno.ENOLCK, True),
            (errno.EOPNOTSUPP, True),
        ]
        for code, opens in cases:
            with self.subTest(errno=errno.errorcode[code]):
                lock = password_app.InstanceLock(password_app.instance_lock_path())
                with patch("password_app._lock_stream", side_effect=OSError(code, "lock")):
                    self.assertIs(lock.acquire(), opens)
                lock.release()

    def test_unusable_lock_location_does_not_block_launch(self) -> None:
        blocker = Path(self.directory.name) / "not-a-folder"
        blocker.write_text("x", encoding="utf-8")
        lock = password_app.InstanceLock(blocker / "child" / ".instance.lock")
        self.assertTrue(lock.acquire())
        lock.release()


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class TwoWindowTests(GuardTestCase):
    def setUp(self) -> None:
        super().setUp()
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        password_app.install_styles(Gtk, Gdk)
        self.write("Mail", "Bank")
        self.first = self.open_window(Gdk)
        self.second = self.open_window(Gdk)

    def tearDown(self) -> None:
        for window in (self.first, self.second):
            window._cancel_pending_search()
            window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        super().tearDown()

    def open_window(self, gdk):
        window = password_app.PasswordWindow(self.gtk, gdk)
        window.saved = password_app.items_from_same_vault(self.path.read_bytes(), self.material)
        window.vault_key = self.material
        window.locked = False
        window.show_section("saved")
        return window

    @staticmethod
    def entry(window, name: str):
        return next(item for item in window.saved if item.name == name)

    def test_stale_window_reloads_instead_of_overwriting(self) -> None:
        self.first.on_toggle_favorite(self.entry(self.first, "Mail"))
        self.assertTrue(self.entry(self.first, "Mail").favorite)

        self.second.on_toggle_archived(self.entry(self.second, "Bank"))
        self.assertIn("changed by another Local Password window", self.second.status.get_text())
        self.assertTrue(self.entry(self.second, "Mail").favorite, "the second window shows the first window's change")
        self.assertFalse(self.entry(self.second, "Bank").archived)

        self.second.on_toggle_archived(self.entry(self.second, "Bank"))
        stored = {item.name: item for item in password_app.items_from_same_vault(self.path.read_bytes(), self.material)}
        self.assertTrue(stored["Mail"].favorite)
        self.assertTrue(stored["Bank"].archived)

    def test_vault_rekeyed_elsewhere_locks_the_stale_window(self) -> None:
        password_app.change_vault_credentials(
            self.first.saved, "another horse battery staple", path=self.path, n=FAST_N
        )
        before = self.path.read_bytes()
        self.second.on_toggle_favorite(self.entry(self.second, "Mail"))
        self.assertIsNone(self.second.vault_key)
        self.assertEqual(self.second.saved, [])
        self.assertIn("so it was locked", self.second.status.get_text())
        self.assertEqual(self.path.read_bytes(), before)

    def test_copying_keeps_last_used_in_memory_until_a_write_or_lock(self) -> None:
        before = self.path.read_bytes()
        mail = self.entry(self.first, "Mail")
        with patch.object(self.first, "on_copy_text"):
            self.first.on_copy_saved_secret(mail, mail.password)
        self.assertTrue(self.entry(self.first, "Mail").last_used)
        self.assertEqual(self.path.read_bytes(), before, "copying does not rewrite the vault")
        self.assertTrue(self.first._last_used_source, "a flush is scheduled")
        self.first.on_toggle_favorite(self.entry(self.first, "Bank"))
        stored = {item.name: item for item in password_app.items_from_same_vault(self.path.read_bytes(), self.material)}
        self.assertTrue(stored["Mail"].last_used, "the next change saves the stamp")
        self.assertFalse(self.first._last_used_pending)

        bank = self.entry(self.first, "Bank")
        with patch.object(self.first, "on_copy_text"):
            self.first.on_copy_saved_secret(bank, bank.password)
        self.first._lock_saved()
        stored = {item.name: item for item in password_app.items_from_same_vault(self.path.read_bytes(), self.material)}
        self.assertTrue(stored["Bank"].last_used, "locking saves the stamp")
        self.assertFalse(self.first._last_used_source)

    def test_a_partial_breach_check_keeps_what_it_found(self) -> None:
        mail = self.entry(self.first, "Mail")
        digest = password_app.password_sha1_hex(mail.password)
        self.first._breach_check_running = True
        found = password_app.BreachResults({digest: 3}, failed=1, problem="The breach list timed out. Try again.")
        self.first._breach_check_finished(found, None, None)
        self.assertEqual(self.first.breach_counts[digest], 3)
        self.assertFalse(self.first._breach_check_running)
        text = self.first.status.get_text()
        self.assertIn("1 found in known breaches (Mail)", text)
        self.assertIn("1 password could not be checked (The breach list timed out. Try again)", text)

        self.first._breach_check_finished(password_app.BreachResults({}, failed=2, problem="Offline."), None, None)
        self.assertEqual(self.first.status.get_text(), "Offline.")

    def test_the_flush_timer_saves_last_used(self) -> None:
        mail = self.entry(self.first, "Mail")
        with patch.object(self.first, "on_copy_text"):
            self.first.on_copy_saved_secret(mail, mail.password)
        self.assertFalse(self.first._last_used_timer())
        stored = {item.name: item for item in password_app.items_from_same_vault(self.path.read_bytes(), self.material)}
        self.assertTrue(stored["Mail"].last_used)

    def test_own_writes_do_not_trip_the_guard(self) -> None:
        for _ in range(3):
            self.first.on_toggle_favorite(self.entry(self.first, "Mail"))
        self.assertTrue(self.entry(self.first, "Mail").favorite)
        self.assertNotIn("changed by another", self.first.status.get_text())


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class DialogWriteTests(GuardTestCase):
    """A sync tool writes the vault while one of the window's dialogs is open."""

    def setUp(self) -> None:
        super().setUp()
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self) -> None:
        self.window._cancel_pending_search()
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        super().tearDown()

    def stored(self) -> dict:
        _material, items = password_app.open_vault("correct horse battery")
        return {item.name: item for item in items}

    def sync_writes(self, material, *names: str, answer: bool = True):
        def confirm(_recovery_key: str) -> bool:
            items = [password_app.SavedPassword(name, f"Synthetic-{name}-Value-42!") for name in names]
            if material.recovery_wrap:
                password_app.write_vault(material, items, auto_backup=False)
            else:
                write_legacy(material, items)
            return answer

        return patch.object(self.window, "_confirm_recovery_key", side_effect=confirm)

    def test_passphrase_change_keeps_a_change_made_during_the_dialogs(self) -> None:
        self.write("Mail")
        backup = password_app.backup_vault_file(self.path, reason="before-import")
        with patch.object(
            self.window,
            "_prompt_passphrase",
            side_effect=["correct horse battery", "another horse battery staple"],
        ), self.sync_writes(self.material, "Mail", "From laptop"):
            self.window.on_change_passphrase()
        self.assertEqual(sorted(self.stored()), ["From laptop", "Mail"])
        self.assertEqual(password_app.list_vault_backups(self.path), [backup])
        self.assertIn("The passphrase was not changed", self.window.sync_status.get_text())

    def test_unlocked_window_shows_the_change_after_a_refused_passphrase_change(self) -> None:
        self.write("Mail")
        self.window.saved = list(self.stored().values())
        self.window.vault_key = self.material
        self.window.locked = False
        with patch.object(
            self.window,
            "_prompt_passphrase",
            side_effect=["correct horse battery", "another horse battery staple"],
        ), self.sync_writes(self.material, "Mail", "From laptop"):
            self.window.on_change_passphrase()
        self.assertEqual(sorted(item.name for item in self.window.saved), ["From laptop", "Mail"])
        self.window.on_toggle_favorite(next(item for item in self.window.saved if item.name == "Mail"))
        self.assertTrue(self.stored()["Mail"].favorite)
        self.assertIn("From laptop", self.stored())

    def test_first_vault_is_not_written_over_one_that_appeared(self) -> None:
        with patch.object(self.window, "_prompt_passphrase", return_value="new horse battery staple"), self.sync_writes(
            self.material, "From laptop"
        ):
            self.assertFalse(self.window._ensure_vault_key())
        self.assertEqual(list(self.stored()), ["From laptop"])
        self.assertIsNone(self.window.vault_key)
        self.assertIn("created a vault here", self.window.status.get_text())

    def legacy_vault(self):
        legacy = legacy_key("correct horse battery", n=FAST_N)
        write_legacy(legacy, [password_app.SavedPassword("Mail", "old")])
        return legacy

    def test_recovery_key_upgrade_keeps_a_change_made_during_the_dialog(self) -> None:
        legacy = self.legacy_vault()
        with patch.object(self.window, "_prompt_passphrase", return_value="correct horse battery"), self.sync_writes(
            legacy, "Mail", "From laptop"
        ):
            self.assertFalse(self.window._ensure_vault_key())
        self.assertEqual(sorted(self.stored()), ["From laptop", "Mail"])
        self.assertFalse(self.path.read_bytes().startswith(password_app.VAULT_MAGIC_V2))
        self.assertIsNone(self.window.vault_key)
        self.assertIn("recovery key was not added", self.window.status.get_text())

    def test_declined_upgrade_does_not_hide_a_change_made_during_the_dialog(self) -> None:
        legacy = self.legacy_vault()
        with patch.object(self.window, "_prompt_passphrase", return_value="correct horse battery"), self.sync_writes(
            legacy, "Mail", "From laptop", answer=False
        ):
            self.assertTrue(self.window._ensure_vault_key())
        self.assertIn("can only be read", self.window.status.get_text())
        before = self.path.read_bytes()
        self.window.on_toggle_favorite(next(item for item in self.window.saved if item.name == "Mail"))
        self.assertEqual(self.path.read_bytes(), before, "an LPV1 vault is never written")
        self.assertEqual(sorted(self.stored()), ["From laptop", "Mail"])


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class MainSingleInstanceTests(unittest.TestCase):
    def test_second_copy_explains_and_exits_without_a_window(self) -> None:
        with patch.object(password_app.InstanceLock, "acquire", return_value=False), patch(
            "password_app.show_already_running"
        ) as shown, patch("password_app.PasswordWindow", side_effect=AssertionError("no window")):
            with self.assertRaises(SystemExit) as stop:
                password_app.main()
        self.assertEqual(stop.exception.code, 0)
        shown.assert_called_once()


if __name__ == "__main__":
    unittest.main()
