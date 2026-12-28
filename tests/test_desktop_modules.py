"""Desktop core modules split from password_app: boundaries, re-exports, and the HIBP request."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import breach_check
import folder_sync
import password_app
import preferences
import vault_health
import vault_model
import vault_store

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "password"
DIGEST = "5BAA61E4C9B93F3F0682250B6CF8331B7EE68FD8"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class CapturingOpen:
    def __init__(self, body: str = "", error: BaseException | None = None) -> None:
        self.body = body
        self.error = error
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append((request, timeout))
        if self.error is not None:
            raise self.error
        return FakeResponse(self.body.encode("utf-8"))


class ModuleBoundaryTests(unittest.TestCase):
    def test_core_modules_load_without_gtk_or_the_window_module(self) -> None:
        script = (
            "import sys\n"
            "sys.modules['gi'] = None\n"
            "import vault_model, breach_check, vault_health, vault_store, preferences, folder_sync\n"
            "assert 'password_app' not in sys.modules\n"
            "assert 'gi' not in [name for name, module in sys.modules.items() if module is not None]\n"
            "print('ok')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_password_app_keeps_every_moved_name(self) -> None:
        moved = {
            vault_model: [
                "PasswordRevision", "SavedPassword", "utc_now", "stamp_date", "active_saved_entries",
                "clean_name", "clean_url", "with_changed_password", "MAX_NOTES_LENGTH",
            ],
            breach_check: [
                "HIBP_RANGE_URL", "HIBP_TIMEOUT_SECONDS", "password_sha1_hex", "match_hibp_range",
                "fetch_hibp_range", "check_passwords_pwned", "breach_warning_for",
            ],
            vault_health: [
                "STALE_PASSWORD_DAYS", "reused_password_groups", "reuse_warning_for", "entry_strength_bits",
                "entry_is_weak", "strength_warning_for", "weak_password_names", "entry_changed_day",
                "entry_is_stale", "stale_warning_for", "stale_password_names", "HealthIndex",
                "entry_needs_attention", "password_health_summary",
            ],
            vault_store: [
                "VaultKey", "write_vault", "open_vault", "vault_path", "same_key_bytes", "seal_bytes",
                "open_sealed_bytes", "read_password_csv", "merge_with_report", "InstanceLock", "_entry_to_json",
                "_encode_saved", "backup_vault_file", "fsync_directory", "SCRYPT_N", "LEGACY_READ_ONLY_MESSAGE",
            ],
            preferences: [
                "Preferences", "load_preferences", "store_preferences", "load_appearance_mode", "THEME_DARK",
                "AUTO_LOCK_OPTIONS", "load_onboarding_done",
            ],
        }
        for module, names in moved.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertIs(getattr(password_app, name), getattr(module, name))

    def test_pages_and_helpers_load_without_gtk_or_the_window_module(self) -> None:
        modules = "page_generator, page_dashboard, page_vault, page_settings, page_sync, vault_entries, generation, ui_common"
        script = (
            "import sys\n"
            "sys.modules['gi'] = None\n"
            f"import {modules}\n"
            "assert 'password_app' not in sys.modules\n"
            "print('ok')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_the_window_is_its_pages(self) -> None:
        import page_codes
        import page_dashboard
        import page_generator
        import page_settings
        import page_sync
        import page_vault

        pages = (
            page_generator.GeneratorPage, page_dashboard.DashboardPage, page_vault.VaultPage,
            page_codes.CodesPage,
            page_settings.SettingsPage, page_sync.SyncPage,
        )
        self.assertEqual(password_app.PasswordWindow.__bases__, pages)
        seen: dict[str, str] = {}
        for page in pages:
            for name, value in vars(page).items():
                if callable(value) and not name.startswith("__"):
                    self.assertNotIn(name, seen, f"{name} is on {seen.get(name)} and {page.__name__}")
                    seen[name] = page.__name__
                    self.assertNotIn(name, vars(password_app.PasswordWindow), f"{name} is defined twice")

    def test_folder_sync_uses_the_vault_store_not_the_window(self) -> None:
        source = (ROOT / "folder_sync.py").read_text(encoding="utf-8")
        self.assertNotIn("password_app", source)
        self.assertIs(folder_sync.same_key_bytes, vault_store.same_key_bytes)
        self.assertIs(folder_sync.fsync_directory, vault_store.fsync_directory)

    def test_each_name_is_defined_in_one_place(self) -> None:
        source = (ROOT / "password_app.py").read_text(encoding="utf-8")
        for name in (
            "class SavedPassword", "class HealthIndex", "def fetch_hibp_range", "def utc_now",
            "class VaultKey", "def write_vault", "class Preferences", "def clean_name",
        ):
            with self.subTest(name=name):
                self.assertNotIn(f"\n{name}", source)


def _local_imports(entry: str) -> set[str]:
    """Every repository module ``entry`` reaches through imports, itself included."""
    import ast

    local = {path.stem for path in ROOT.glob("*.py")}
    found: set[str] = set()
    pending = [entry]
    while pending:
        name = pending.pop()
        if name in found:
            continue
        found.add(name)
        tree = ast.parse((ROOT / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            pending.extend(n.split(".")[0] for n in names if n.split(".")[0] in local)
    return found


class PackagingListTests(unittest.TestCase):
    """Each desktop build lists its modules by hand; none may miss one the app imports."""

    def setUp(self) -> None:
        self.app = _local_imports("password_app")
        self.host = _local_imports("browser_native")

    def read(self, path: str) -> str:
        return (ROOT / path).read_text(encoding="utf-8")

    def assert_lists(self, listed: set[str], needed: set[str]) -> None:
        self.assertEqual(sorted(needed - listed), [])

    def test_app_reaches_the_browser_dialog_and_palette(self) -> None:
        self.assertTrue({"browser_native", "theme", "folder_sync", "i18n"} <= self.app)

    def test_debian_package_installs_every_module(self) -> None:
        import re

        self.assert_lists(set(re.findall(r'"\$ROOT/(\w+)\.py"', self.read("packaging/build-deb.sh"))), self.app)
        self.assert_lists(
            set(re.findall(r"'(\w+)\.py'", self.read("packaging/linux/verify-package.py"))), self.app
        )

    def test_windows_build_and_its_check_name_every_module(self) -> None:
        import re

        listed = set(re.findall(r"--hidden-import (\w+)", self.read("packaging/windows/build.sh")))
        self.assert_lists(listed | {"password_app"}, self.app)
        loop = re.search(r"for module in ([\w ]+); do", self.read(".github/workflows/tests.yml"))
        self.assert_lists(set(loop[1].split()), self.app)

    def test_macos_and_appimage_builds_name_every_module(self) -> None:
        import re

        for path in ("packaging/macos/LocalPassword.spec", "packaging/appimage/LocalPassword.spec"):
            with self.subTest(spec=path):
                hidden = re.search(r"hiddenimports=\[(.*?)\]", self.read(path), re.S)[1]
                self.assert_lists(set(re.findall(r"'(\w+)'", hidden)) - {"launcher"}, self.app)

    def test_browser_host_build_names_every_module(self) -> None:
        import re

        listed = set(re.findall(r"'--hidden-import', '(\w+)'", self.read("extensions/build_native_host.py")))
        self.assert_lists(listed | {"browser_native"}, self.host | self.app)

    def test_every_build_carries_the_official_icon(self) -> None:
        icon = "packaging/windows/local-password.png"
        for path in ("packaging/build-deb.sh", "packaging/appimage/build.sh", "packaging/appimage/LocalPassword.spec",
                     "packaging/windows/build.sh", "packaging/macos/LocalPassword.spec", "extensions/build_native_host.py"):
            with self.subTest(build=path):
                self.assertIn(icon, self.read(path))
        self.assertEqual([path for path in password_app._icon_candidates() if path.is_file()], [ROOT / icon])

    def test_every_build_carries_the_translations(self) -> None:
        self.assertIn('locale/*/LC_MESSAGES/local-password.mo', self.read("packaging/build-deb.sh"))
        self.assertIn("locale/*/LC_MESSAGES/local-password.mo", self.read("packaging/linux/verify-package.py"))
        self.assertIn('--add-data "$WINROOT/locale;locale"', self.read("packaging/windows/build.sh"))
        self.assertIn("(str(root / 'locale'), 'locale')", self.read("packaging/macos/LocalPassword.spec"))
        self.assertIn("(str(root / 'locale'), 'locale')", self.read("packaging/appimage/LocalPassword.spec"))
        self.assertIn('locale"}', self.read("extensions/build_native_host.py"))


class CheckBreachesTests(unittest.TestCase):
    @staticmethod
    def passwords(count: int) -> list[str]:
        # Distinct prefixes, so each password needs its own range request.
        found: dict[str, str] = {}
        index = 0
        while len(found) < count:
            value = f"synthetic-{index}"
            found.setdefault(breach_check.password_sha1_hex(value)[:5], value)
            index += 1
        return list(found.values())

    def test_ranges_are_fetched_in_parallel(self) -> None:
        import threading
        import time

        lock = threading.Lock()
        active = peak = 0

        def fetch(prefix: str) -> str:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with lock:
                active -= 1
            return ""

        values = self.passwords(12)
        results = breach_check.check_breaches(values, fetch_range=fetch)
        self.assertEqual(peak, breach_check.BREACH_WORKERS)
        self.assertEqual(list(results.counts), [breach_check.password_sha1_hex(value) for value in values])
        self.assertEqual(results.failed, 0)

    def test_a_failed_range_keeps_the_others(self) -> None:
        values = self.passwords(5)
        broken = breach_check.password_sha1_hex(values[2])[:5]
        hit = breach_check.password_sha1_hex(values[0])

        def fetch(prefix: str) -> str:
            if prefix == broken:
                raise ValueError("The breach list timed out. Try again.")
            return f"{hit[5:]}:7\n" if prefix == hit[:5] else ""

        results = breach_check.check_breaches(values + [values[2]], fetch_range=fetch)
        self.assertEqual(results.failed, 1, "a repeated password counts once")
        self.assertEqual(results.problem, "The breach list timed out. Try again.")
        self.assertEqual(len(results.counts), 4)
        self.assertEqual(results.counts[hit], 7)
        with self.assertRaises(ValueError):
            breach_check.check_passwords_pwned(values, fetch_range=fetch)

    def test_an_unexpected_error_is_a_failure_not_a_crash(self) -> None:
        def fetch(prefix: str) -> str:
            raise RuntimeError("boom")

        results = breach_check.check_breaches(["one-value"], fetch_range=fetch)
        self.assertEqual((results.counts, results.failed), ({}, 1))
        self.assertEqual(results.problem, "Could not finish the breach check.")


class FetchRangeTests(unittest.TestCase):
    def test_only_the_prefix_is_sent_with_padding(self) -> None:
        opener = CapturingOpen("1E4C9B93F3F0682250B6CF8331B7EE68FD8:9\r\n")
        with patch("breach_check.urllib.request.urlopen", opener):
            body = breach_check.fetch_hibp_range("5baa6", timeout=3, user_agent="LocalPassword/test")
        self.assertIn("1E4C9B93F3F0682250B6CF8331B7EE68FD8:9", body)
        (request, timeout), = opener.requests
        self.assertEqual(request.full_url, "https://api.pwnedpasswords.com/range/5BAA6")
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.get_header("User-agent"), "LocalPassword/test")
        self.assertEqual(request.get_header("Add-padding"), "true")
        self.assertIsNone(request.data)
        self.assertEqual(timeout, 3)

    def test_invalid_prefix_never_reaches_the_network(self) -> None:
        opener = CapturingOpen()
        with patch("breach_check.urllib.request.urlopen", opener):
            for prefix in ("", "5BAA", "5BAA61", "ZZZZZ", DIGEST):
                with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                    breach_check.fetch_hibp_range(prefix)
        self.assertEqual(opener.requests, [])

    def test_failures_become_short_messages(self) -> None:
        http_error = urllib.error.HTTPError("u", 503, "busy", {}, io.BytesIO())
        self.addCleanup(http_error.close)
        cases = [
            (http_error, "Breach list request failed (503)."),
            (urllib.error.URLError("offline"), "Could not reach the breach list. Check the network and try again."),
            (TimeoutError(), "The breach list timed out. Try again."),
        ]
        for error, message in cases:
            with self.subTest(message=message):
                with patch("breach_check.urllib.request.urlopen", CapturingOpen(error=error)):
                    with self.assertRaises(ValueError) as caught:
                        breach_check.fetch_hibp_range("5BAA6")
                self.assertEqual(str(caught.exception), message)
                self.assertNotIn(PASSWORD, str(caught.exception))

    def test_an_oversized_answer_is_refused_without_reading_it_all(self) -> None:
        class Endless(FakeResponse):
            asked: list[int | None] = []

            def read(self, size=-1):
                Endless.asked.append(size)
                return b"A" * (size if size and size > 0 else 64 * 1024 * 1024)

        with patch("breach_check.urllib.request.urlopen", lambda request, timeout=None: Endless()):
            with self.assertRaises(ValueError) as caught:
                breach_check.fetch_hibp_range("5BAA6")
        self.assertEqual(str(caught.exception), "The breach list sent an unexpected answer. Try again later.")
        self.assertEqual(Endless.asked, [breach_check.MAX_RANGE_BYTES + 1])

    def test_an_answer_at_the_limit_is_read(self) -> None:
        body = "A" * breach_check.MAX_RANGE_BYTES
        with patch("breach_check.urllib.request.urlopen", CapturingOpen(body)):
            self.assertEqual(len(breach_check.fetch_hibp_range("5BAA6")), breach_check.MAX_RANGE_BYTES)

    def test_an_answer_that_is_not_text_is_refused(self) -> None:
        with patch("breach_check.urllib.request.urlopen", lambda request, timeout=None: FakeResponse(b"\xff\xfe")):
            with self.assertRaisesRegex(ValueError, "unexpected answer"):
                breach_check.fetch_hibp_range("5BAA6")

    def test_app_user_agent_names_the_version(self) -> None:
        self.assertEqual(password_app.HIBP_USER_AGENT, f"LocalPassword/{password_app.APP_VERSION}")


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class WindowBreachCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.window.vault_key = vault_store.VaultKey(b"x" * 32, b"", 0, 0, 0)
        self.window.locked = False
        self.window.saved = [password_app.SavedPassword("Mail", PASSWORD)]

    def tearDown(self) -> None:
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.environment.stop()
        self.directory.cleanup()

    def test_window_check_sends_versioned_agent_and_records_hits(self) -> None:
        opener = CapturingOpen(f"{DIGEST[5:]}:42\r\n")
        with patch("breach_check.urllib.request.urlopen", opener):
            self.window._start_breach_check([PASSWORD], focus_name="Mail")
            deadline = time.monotonic() + 10
            while self.window._breach_check_running and time.monotonic() < deadline:
                self.gtk.main_iteration_do(False)
                time.sleep(0.01)
        self.assertFalse(self.window._breach_check_running)
        (request, _timeout), = opener.requests
        self.assertEqual(request.full_url, f"https://api.pwnedpasswords.com/range/{DIGEST[:5]}")
        self.assertEqual(request.get_header("User-agent"), password_app.HIBP_USER_AGENT)
        self.assertEqual(self.window.breach_counts, {DIGEST: 42})
        self.assertIn("Found in 42 known breaches", self.window.status.get_text())


if __name__ == "__main__":
    unittest.main()
