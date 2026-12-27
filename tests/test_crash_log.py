"""Opt-in crash diagnostics keep code locations only, stay local, and vanish when turned off."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import crash_log
import password_app
from tests.test_folder_sync import file_size_limit

SECRET = "hunter2-vault-passphrase"


def fail_with_secret() -> None:
    password = SECRET
    raise ValueError(f"could not save {password}")


def captured() -> tuple[type[BaseException], BaseException, object]:
    try:
        fail_with_secret()
    except ValueError:
        return sys.exc_info()
    raise AssertionError("expected an error")


class RecordTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "local-password" / "diagnostics.jsonl"

    def test_record_holds_locations_not_text(self) -> None:
        exc_type, _exc, tb = captured()
        record = crash_log.describe(exc_type, tb, version="1.2.3")
        self.assertEqual(set(record), {"time", "version", "platform", "python", "error", "frames"})
        self.assertEqual(record["error"], "ValueError")
        self.assertEqual(record["version"], "1.2.3")
        self.assertEqual([frame[2] for frame in record["frames"]], ["captured", "fail_with_secret"])
        for name, line, _function in record["frames"]:
            self.assertEqual(name, "test_crash_log.py")
            self.assertGreater(line, 0)
        crash_log.append_record(self.path, record)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn(SECRET, text)
        self.assertNotIn("could not save", text)
        self.assertNotIn(str(Path(__file__).parent), text)
        self.assertNotIn(os.path.expanduser("~"), text)

    def test_keeps_newest_records_privately(self) -> None:
        exc_type, _exc, tb = captured()
        for number in range(crash_log.MAX_RECORDS + 5):
            crash_log.append_record(self.path, crash_log.describe(exc_type, tb, version=f"0.0.{number}"))
        records = crash_log.read_records(self.path)
        self.assertEqual(len(records), crash_log.MAX_RECORDS)
        self.assertEqual(records[-1]["version"], f"0.0.{crash_log.MAX_RECORDS + 4}")
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs symbolic links")
    def test_refuses_to_follow_a_link(self) -> None:
        self.path.parent.mkdir(parents=True)
        target = self.path.parent / "elsewhere"
        target.write_text("keep\n", encoding="utf-8")
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.symlink_to(target)
        exc_type, _exc, tb = captured()
        with self.assertRaises(OSError):
            crash_log.append_record(self.path, crash_log.describe(exc_type, tb, version="1"))
        self.assertEqual(target.read_text(encoding="utf-8"), "keep\n")

    @unittest.skipUnless(os.name == "posix", "needs a file size limit")
    def test_a_full_disk_keeps_the_older_records(self) -> None:
        exc_type, _exc, tb = captured()
        crash_log.append_record(self.path, crash_log.describe(exc_type, tb, version="1"))
        before = self.path.read_bytes()
        with file_size_limit(len(before) + 10), self.assertRaises(OSError):
            crash_log.append_record(self.path, crash_log.describe(exc_type, tb, version="2"))
        self.assertEqual(self.path.read_bytes(), before)

    def test_clear_and_export(self) -> None:
        exc_type, _exc, tb = captured()
        record = crash_log.describe(exc_type, tb, version="1")
        crash_log.append_record(self.path, record)
        exported = json.loads(crash_log.export_text(crash_log.read_records(self.path)))
        self.assertEqual(exported, {"local_password_diagnostics": [record]})
        crash_log.clear(self.path)
        self.assertFalse(self.path.exists())
        crash_log.clear(self.path)


class HookTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "diagnostics.jsonl"
        self.enabled = False
        self.seen: list[type] = []
        self.addCleanup(setattr, sys, "excepthook", sys.excepthook)
        self.addCleanup(setattr, threading, "excepthook", threading.excepthook)
        sys.excepthook = lambda exc_type, exc, tb: self.seen.append(exc_type)
        threading.excepthook = lambda args: self.seen.append(args.exc_type)
        crash_log.install(lambda: self.enabled, lambda: self.path, "1.2.3")

    def test_off_records_nothing(self) -> None:
        sys.excepthook(*captured())
        self.assertEqual(self.seen, [ValueError])
        self.assertFalse(self.path.exists())

    def test_on_records_and_still_reports(self) -> None:
        self.enabled = True
        sys.excepthook(*captured())
        sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
        self.assertEqual(self.seen, [ValueError, KeyboardInterrupt])
        self.assertEqual([r["error"] for r in crash_log.read_records(self.path)], ["ValueError"])

    def test_thread_errors_are_recorded(self) -> None:
        self.enabled = True
        thread = threading.Thread(target=fail_with_secret)
        thread.start()
        thread.join()
        self.assertEqual(self.seen, [ValueError])
        records = crash_log.read_records(self.path)
        self.assertEqual(records[0]["frames"][-1][2], "fail_with_secret")
        self.assertNotIn(SECRET, self.path.read_text(encoding="utf-8"))

    def test_broken_diagnostics_never_hide_the_error(self) -> None:
        def broken() -> bool:
            raise RuntimeError("settings unreadable")

        sys.excepthook = lambda exc_type, exc, tb: self.seen.append(exc_type)
        crash_log.install(broken, lambda: self.path, "1")
        sys.excepthook(*captured())
        self.assertEqual(self.seen, [ValueError])


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class DiagnosticsSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk, self.gdk = Gtk, Gdk
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        environment = patch.dict(os.environ, {"XDG_DATA_HOME": directory.name, "LOCALAPPDATA": directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        password_app.install_styles(Gtk, Gdk)
        self.window = self.open_window()

    def open_window(self):
        window = password_app.PasswordWindow(self.gtk, self.gdk)
        self.addCleanup(window.window.destroy)
        self.addCleanup(window._cancel_pending_search)
        return window

    def record_error(self) -> None:
        exc_type, _exc, tb = captured()
        crash_log.append_record(password_app.diagnostics_path(), crash_log.describe(exc_type, tb, version="1"))

    def test_off_by_default(self) -> None:
        self.assertFalse(self.window.crash_diagnostics_switch.get_active())
        self.assertFalse(password_app.load_preferences().crash_diagnostics)
        self.assertEqual(self.window.diagnostics_status.get_text(), "Off. Nothing is recorded.")
        self.assertFalse(self.window.export_diagnostics_button.get_sensitive())

    def test_on_export_then_off_deletes(self) -> None:
        window = self.window
        window.crash_diagnostics_switch.set_active(True)
        self.assertTrue(password_app.load_preferences().crash_diagnostics)
        self.assertEqual(window.diagnostics_status.get_text(), "On. No errors recorded.")
        self.record_error()
        window.show_section("settings")
        self.assertEqual(window.diagnostics_status.get_text(), "On. 1 error recorded on this computer.")
        self.assertTrue(window.export_diagnostics_button.get_sensitive())

        target = self.directory / "report.json"

        with patch.object(window, "_choose_path", return_value=target):
            window.export_diagnostics_button.clicked()
        exported = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(exported["local_password_diagnostics"], crash_log.read_records(password_app.diagnostics_path()))
        self.assertIn("report.json", window.diagnostics_status.get_text())

        window.crash_diagnostics_switch.set_active(False)
        self.assertFalse(password_app.diagnostics_path().exists())
        self.assertEqual(window.diagnostics_status.get_text(), "Off. Nothing is recorded.")

    def test_records_left_while_off_are_deleted_at_start(self) -> None:
        self.record_error()
        self.open_window()
        self.assertFalse(password_app.diagnostics_path().exists())


if __name__ == "__main__":
    unittest.main()
