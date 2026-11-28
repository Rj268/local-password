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

    def write(self, *names: str, **kwargs) -> Path:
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

    def test_own_writes_do_not_trip_the_guard(self) -> None:
        for _ in range(3):
            self.first.on_toggle_favorite(self.entry(self.first, "Mail"))
        self.assertTrue(self.entry(self.first, "Mail").favorite)
        self.assertNotIn("changed by another", self.first.status.get_text())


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
