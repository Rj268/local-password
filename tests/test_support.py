"""Support tools: the opt-in activity log, the support info line, and the help buttons."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import activity_log
import crash_log
import preferences


class ActivityLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "local-password" / "activity.jsonl"

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_a_line_holds_only_the_event_its_counts_and_the_time(self) -> None:
        moment = datetime(2026, 12, 4, 10, 30, 15, 123, tzinfo=timezone.utc)
        line = activity_log.entry("sync", {"added": 2, "removed": 0, "conflicts": 1}, now=moment)
        self.assertEqual(line, {"time": "2026-12-04T10:30:15Z", "event": "sync", "added": 2, "conflicts": 1})

    def test_unknown_events_and_counts_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            activity_log.entry("opened Mail", {})
        with self.assertRaises(ValueError):
            activity_log.entry("sync", {"name": 1})
        for bad in (-1, True, 1.5, "2"):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                activity_log.entry("sync", {"added": bad})  # type: ignore[dict-item]

    def test_lines_are_kept_in_an_owner_only_file_and_trimmed(self) -> None:
        for _index in range(activity_log.MAX_RECORDS + 5):
            activity_log.note(self.path, "import_csv", added=1)
        records = activity_log.read(self.path)
        self.assertEqual(len(records), activity_log.MAX_RECORDS)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        activity_log.clear(self.path)
        self.assertEqual(activity_log.read(self.path), [])

    def test_a_failed_write_never_interrupts_the_caller(self) -> None:
        with patch.object(crash_log, "append_record", side_effect=OSError("disk full")):
            activity_log.note(self.path, "sync", added=1)

    def test_export_adds_the_activity_log_only_when_given(self) -> None:
        self.assertNotIn("local_password_activity", json.loads(crash_log.export_text([])))
        exported = json.loads(crash_log.export_text([], [{"event": "sync"}]))
        self.assertEqual(exported["local_password_activity"], [{"event": "sync"}])

    def test_the_setting_is_off_by_default_and_remembered(self) -> None:
        path = Path(self.directory.name) / "preferences.txt"
        self.assertFalse(preferences.load_preferences(path).activity_log)
        preferences.store_preferences(preferences.Preferences(activity_log=True), path)
        self.assertTrue(preferences.load_preferences(path).activity_log)


class SupportInfoTests(unittest.TestCase):
    def test_the_line_names_the_version_system_and_toolkit(self) -> None:
        line = crash_log.support_info("1.35.0", "GTK 3.24.41")
        self.assertTrue(line.startswith("Local Password 1.35.0 ("))
        self.assertIn("GTK 3.24.41", line)
        self.assertIn("Python {}.{}".format(*sys.version_info[:2]), line)

    def test_each_system_is_named(self) -> None:
        for platform_name, expected in (("linux", "Linux"), ("win32", "Windows"), ("darwin", "macOS")):
            with self.subTest(platform=platform_name), patch.object(crash_log.sys, "platform", platform_name):
                self.assertIn(f"({expected}", crash_log.support_info("1.0.0"))


class ThirdPartyNoticeTests(unittest.TestCase):
    def test_notices_are_found_beside_a_built_app_only(self) -> None:
        import page_settings

        with patch.object(sys, "frozen", False, create=True):
            self.assertIsNone(page_settings.third_party_notices_path())
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "THIRD_PARTY_NOTICES.txt").write_text("notices", encoding="utf-8")
            with patch.object(sys, "frozen", True, create=True), \
                    patch.object(sys, "executable", str(folder / "LocalPassword.exe")):
                self.assertEqual(page_settings.third_party_notices_path(), (folder / "THIRD_PARTY_NOTICES.txt").resolve())
            with patch.object(sys, "_MEIPASS", directory, create=True):
                self.assertEqual(page_settings.third_party_notices_path(), folder / "THIRD_PARTY_NOTICES.txt")


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class SupportWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        import password_app

        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self) -> None:
        self.window._cancel_pending_search()
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.environment.stop()
        self.directory.cleanup()

    def test_nothing_is_logged_until_the_user_turns_the_log_on(self) -> None:
        path = preferences.activity_path()
        self.assertFalse(self.window.activity_log_switch.get_active())
        self.window._log_activity("sync", added=1)
        self.assertFalse(path.exists())
        self.window.activity_log_switch.set_active(True)
        self.window._log_activity("sync", added=1)
        self.assertEqual([line["event"] for line in activity_log.read(path)], ["sync"])
        self.assertTrue(self.window.export_diagnostics_button.get_sensitive())
        self.window.activity_log_switch.set_active(False)
        self.assertFalse(path.exists())

    def test_help_buttons_only_open_pages(self) -> None:
        import page_settings

        with patch("webbrowser.open") as opened:
            self.window.user_guide_button.clicked()
            self.window.report_problem_button.clicked()
        self.assertEqual(
            [call.args[0] for call in opened.call_args_list],
            [page_settings.USER_GUIDE_URL, page_settings.REPORT_PROBLEM_URL],
        )

    def test_support_info_copies_the_version_line(self) -> None:
        with patch.object(self.window, "on_copy_text") as copied:
            next(
                button for button in _buttons(self.window.window)
                if button.get_accessible().get_name() == "Copy support info"
            ).clicked()
        copied.assert_called_once_with(self.window.support_info)
        self.assertIn(self.window.APP_VERSION, self.window.support_info)
        self.assertIn("GTK 3.", self.window.support_info)


def _buttons(widget):
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    if isinstance(widget, Gtk.Button):
        yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from _buttons(child)


if __name__ == "__main__":
    unittest.main()
