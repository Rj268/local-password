"""The optional update check asks only for the latest tag, only when asked, and never downloads."""

from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from unittest.mock import patch

import page_settings
import password_app
import update_check
from update_check import UpdateResult, automatic_check_due, check_for_update, fetch_latest_tag, parse_version

ROOT = Path(__file__).resolve().parents[1]


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def reply(payload) -> FakeResponse:
    return FakeResponse(payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8"))


class VersionTests(unittest.TestCase):
    def test_parse_version(self) -> None:
        self.assertEqual(parse_version("v1.32.0"), (1, 32, 0))
        self.assertEqual(parse_version(" 1.31.10\n"), (1, 31, 10))
        for bad in ("1.32", "v1.32.0-beta", "v1.2.3<b>", "latest", "", None, 132):
            with self.subTest(bad=bad):
                self.assertIsNone(parse_version(bad))

    def test_compares_numbers_not_text(self) -> None:
        self.assertTrue(check_for_update("1.31.10", fetch=lambda: "v1.32.0").newer)
        self.assertTrue(check_for_update("1.9.0", fetch=lambda: "v1.10.0").newer)
        self.assertFalse(check_for_update("1.31.10", fetch=lambda: "v1.31.10").newer)
        self.assertFalse(check_for_update("1.32.0", fetch=lambda: "v1.31.10").newer)

    def test_unreadable_tags_are_reported(self) -> None:
        for tag in ("nightly", "v2", "v1.2.3.4"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                check_for_update("1.31.10", fetch=lambda tag=tag: tag)

    def test_release_link_is_built_here(self) -> None:
        self.assertEqual(
            UpdateResult(latest="1.32.0", newer=True).page_url,
            "https://github.com/Rj268/local-password/releases/tag/v1.32.0",
        )


class RequestTests(unittest.TestCase):
    def test_asks_only_for_the_latest_tag(self) -> None:
        payload = {"tag_name": "v1.40.0", "html_url": "https://evil.example/download", "assets": [{"browser_download_url": "https://evil.example/x.exe"}]}
        with patch.object(update_check.urllib.request, "urlopen", return_value=reply(payload)) as urlopen:
            result = check_for_update("1.31.10")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/Rj268/local-password/releases/latest")
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertEqual({k.lower() for k in request.headers}, {"user-agent", "accept"})
        self.assertEqual(request.headers["User-agent"], "LocalPassword")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], update_check.UPDATE_TIMEOUT_SECONDS)
        self.assertEqual(result, UpdateResult(latest="1.40.0", newer=True))
        self.assertTrue(result.page_url.startswith("https://github.com/Rj268/local-password/releases/tag/"))

    def test_failures_become_messages(self) -> None:
        cases = {
            "http error": urllib.error.HTTPError(update_check.LATEST_RELEASE_URL, 404, "Not Found", {}, None),
            "offline": urllib.error.URLError("no route"),
            "timeout": TimeoutError(),
        }
        for label, error in cases.items():
            with self.subTest(label), patch.object(update_check.urllib.request, "urlopen", side_effect=error):
                with self.assertRaises(ValueError) as caught:
                    fetch_latest_tag()
                self.assertTrue(str(caught.exception))

    def test_odd_replies_are_rejected(self) -> None:
        for label, body in {
            "not json": b"<html>",
            "a list": b"[]",
            "tag is a number": json.dumps({"tag_name": 5}).encode(),
            "too large": b" " * (update_check.MAX_REPLY_BYTES + 1),
        }.items():
            with self.subTest(label), patch.object(update_check.urllib.request, "urlopen", return_value=reply(body)):
                with self.assertRaises(ValueError):
                    fetch_latest_tag()

    def test_only_this_module_names_the_github_api(self) -> None:
        for path in ROOT.glob("*.py"):
            with self.subTest(module=path.name):
                found = "api.github.com" in path.read_text(encoding="utf-8")
                self.assertEqual(found, path.name == "update_check.py")


class ScheduleTests(unittest.TestCase):
    def test_weekly_check_only_when_turned_on(self) -> None:
        today = date(2026, 12, 1)
        self.assertFalse(automatic_check_due(False, "", today))
        self.assertFalse(automatic_check_due(False, "2020-01-01", today))
        self.assertTrue(automatic_check_due(True, "", today))
        self.assertTrue(automatic_check_due(True, "garbage", today))
        self.assertFalse(automatic_check_due(True, "2026-11-25", today))
        self.assertTrue(automatic_check_due(True, "2026-11-24", today))
        self.assertTrue(automatic_check_due(True, "2027-01-01", today))


class PreferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "preferences"

    def test_new_choices_default_off_and_round_trip(self) -> None:
        defaults = password_app.Preferences()
        self.assertFalse(defaults.check_updates_weekly)
        self.assertFalse(defaults.crash_diagnostics)
        chosen = password_app.Preferences(check_updates_weekly=True, last_update_check="2026-12-01", crash_diagnostics=True)
        password_app.store_preferences(chosen, self.path)
        self.assertEqual(password_app.load_preferences(self.path), chosen)

    def test_bad_last_check_is_dropped(self) -> None:
        self.path.write_text("check_updates_weekly=1\nlast_update_check=yesterday\n", encoding="utf-8")
        loaded = password_app.load_preferences(self.path)
        self.assertTrue(loaded.check_updates_weekly)
        self.assertEqual(loaded.last_update_check, "")

    def test_previous_release_preferences_leave_new_choices_off(self) -> None:
        old = ROOT / "tests" / "fixtures" / "upgrade" / "local-password" / "preferences"
        loaded = password_app.load_preferences(old)
        self.assertTrue(loaded.lock_on_open)
        self.assertFalse(loaded.check_updates_weekly)
        self.assertFalse(loaded.crash_diagnostics)
        # The Mac's list of logins in Safari is on unless someone turned it off.
        self.assertTrue(loaded.list_in_system)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class UpdateSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {"XDG_DATA_HOME": directory.name, "LOCALAPPDATA": directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.window.window.show_all()
        self.window.show_section("settings")

    def tearDown(self) -> None:
        self.window._cancel_pending_search()
        self.window.window.destroy()
        self.pump()

    def pump(self, until=lambda: True) -> None:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            while self.gtk.events_pending():
                self.gtk.main_iteration_do(False)
            if until():
                return
            time.sleep(0.01)
        self.fail("timed out waiting for the update check")

    def run_check(self, **mocked) -> None:
        with patch.object(page_settings, "check_for_update", **mocked) as check:
            self.window.check_updates_button.clicked()
            self.pump(lambda: not self.window._update_check_running)
        check.assert_called_once_with(password_app.APP_VERSION)

    def test_controls_start_off_and_quiet(self) -> None:
        window = self.window
        self.assertEqual(window.check_updates_button.get_accessible().get_name(), "Check for updates")
        self.assertFalse(window.weekly_updates_switch.get_active())
        self.assertFalse(window.release_page_button.get_visible())
        self.assertFalse(window.update_available_button.get_visible())
        self.assertEqual(window.update_status.get_text(), "")

    def test_newer_release_offers_its_page(self) -> None:
        self.run_check(return_value=UpdateResult(latest="9.0.0", newer=True))
        window = self.window
        self.assertIn("9.0.0", window.update_status.get_text())
        self.assertTrue(window.release_page_button.get_visible())
        self.assertTrue(window.update_available_button.get_visible())
        self.assertEqual(password_app.load_preferences().last_update_check, date.today().isoformat())
        with patch.object(password_app.webbrowser, "open", return_value=True) as opened:
            window.release_page_button.clicked()
        opened.assert_called_once_with("https://github.com/Rj268/local-password/releases/tag/v9.0.0")

    def test_up_to_date(self) -> None:
        self.run_check(return_value=UpdateResult(latest=password_app.APP_VERSION, newer=False))
        self.assertIn("newest release", self.window.update_status.get_text())
        self.assertFalse(self.window.release_page_button.get_visible())

    def test_failure_is_shown_and_not_counted_as_a_check(self) -> None:
        self.run_check(side_effect=ValueError("Could not reach GitHub. Check the network and try again."))
        self.assertEqual(self.window.update_status.get_text(), "Could not reach GitHub. Check the network and try again.")
        self.assertEqual(password_app.load_preferences().last_update_check, "")
        self.assertTrue(self.window.check_updates_button.get_sensitive())

    def test_weekly_check_runs_only_when_turned_on_and_due(self) -> None:
        window = self.window
        with patch.object(page_settings, "check_for_update") as check:
            window.maybe_check_for_updates()
            self.pump()
            check.assert_not_called()
            window.weekly_updates_switch.set_active(True)
            self.assertTrue(password_app.load_preferences().check_updates_weekly)
            window.preferences = password_app.replace(window.preferences, last_update_check=date.today().isoformat())
            window.maybe_check_for_updates()
            self.pump()
            check.assert_not_called()
            check.return_value = UpdateResult(latest="9.0.0", newer=True)
            window.preferences = password_app.replace(window.preferences, last_update_check="2000-01-01")
            window.maybe_check_for_updates()
            self.pump(lambda: not window._update_check_running)
            check.assert_called_once()
        self.assertTrue(window.update_available_button.get_visible())
        window.update_available_button.clicked()
        self.assertEqual(window.section, "settings")


if __name__ == "__main__":
    unittest.main()
