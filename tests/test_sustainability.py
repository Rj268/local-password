"""Funding links: where they appear, where they must not, and the promises that go with them."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import password_app

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/SUSTAINABILITY.md"
PAYPAL_URL = "https://paypal.me/rjsamuelii"
BITCOIN_ADDRESS = "1JfEq76mTfXX1JNNqjntmn74WQFYCfviUD"
LIGHTNING_ADDRESS = "preciseoath789@walletofsatoshi.com"
DONATION = re.compile(r"sponsors|donat|donac|liberapay|ko-fi|patreon|paypal|opencollective|buymeacoffee", re.IGNORECASE)


def text(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


class FundingTests(unittest.TestCase):
    def test_funding_file_names_only_the_website_paypal_and_the_support_page(self) -> None:
        lines = [line for line in (ROOT / ".github/FUNDING.yml").read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(lines, [f'custom: ["https://localpassword.org/#support", "{PAYPAL_URL}", "{password_app.SUPPORT_URL}"]'])

    def test_desktop_link_opens_the_support_page_in_this_repository(self) -> None:
        parts = urlsplit(password_app.SUPPORT_URL)
        self.assertEqual((parts.scheme, parts.netloc), ("https", "github.com"))
        prefix = "/Rj268/local-password/blob/main/"
        self.assertTrue(parts.path.startswith(prefix))
        self.assertEqual(ROOT / parts.path[len(prefix):], DOC)

    def test_support_page_keeps_its_promises_and_links(self) -> None:
        page = text(DOC)
        for promise in (
            "Everyone gets the same app.",
            "No ads, analytics, or tracking",
            "never check whether you donated",
            "Security fixes and features are never held back for payment.",
            "Nothing has been decided.",
            "no licence check in the code",
            "the Android app and its Play listing have no donation link",
        ):
            with self.subTest(promise=promise):
                self.assertIn(promise, page)
        self.assertIn(PAYPAL_URL, page)
        self.assertIn(BITCOIN_ADDRESS, page)
        self.assertNotIn("github.com/sponsors", page)
        self.assertIn("| Paid yet |", page)
        for target in re.findall(r"\]\((?!https://)([^)#]+)\)", DOC.read_text(encoding="utf-8")):
            with self.subTest(link=target):
                self.assertTrue((DOC.parent / target).exists())

    def test_readme_and_website_point_to_the_same_places(self) -> None:
        readme = text(ROOT / "README.md")
        self.assertIn(f"[PayPal]({PAYPAL_URL})", readme)
        self.assertIn(BITCOIN_ADDRESS, text(DOC))
        self.assertIn(LIGHTNING_ADDRESS, text(DOC))
        self.assertIn("(docs/SUSTAINABILITY.md)", readme)
        for page in ("site/index.html", "site/es/index.html"):
            with self.subTest(page=page):
                html = text(ROOT / page)
                self.assertIn(f'href="{PAYPAL_URL}"', html)
                # Shown to copy, with a Copy button; no wallet links.
                self.assertIn('id="btc-address" aria-label="', html)
                self.assertIn(f">{BITCOIN_ADDRESS}</code>", html)
                self.assertIn(LIGHTNING_ADDRESS, html.replace("<wbr>", ""))
                self.assertNotIn('href="bitcoin:', html)
                self.assertNotIn("github.com/sponsors", html)
                self.assertIn(f'href="{password_app.SUPPORT_URL}"', html)

    def test_android_app_and_play_listing_have_no_donation_link(self) -> None:
        sources = [
            path
            for path in (ROOT / "android/app/src").rglob("*")
            if path.suffix in {".kt", ".xml", ".java"}
        ]
        sources += list((ROOT / "android/fastlane/metadata").rglob("*.txt"))
        self.assertGreater(len(sources), 20)
        found = [f"{path.relative_to(ROOT)}: {match}" for path in sources for match in DONATION.findall(path.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])

    def test_android_build_has_no_ads_analytics_or_billing_libraries(self) -> None:
        forbidden = re.compile(
            r"billingclient|play-services-ads|admob|firebase|crashlytics|analytics|io\.sentry|appcenter|com\.facebook",
            re.IGNORECASE,
        )
        android = ROOT / "android"
        scripts = [p for p in android.rglob("*.gradle.kts") if not {"build", ".gradle"} & set(p.relative_to(android).parts)]
        scripts += list(android.glob("gradle/*.toml"))
        self.assertGreaterEqual(len(scripts), 3)
        for script in scripts:
            with self.subTest(script=str(script.relative_to(ROOT))):
                self.assertIsNone(forbidden.search(script.read_text(encoding="utf-8")))


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class SupportButtonTests(unittest.TestCase):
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

    def tearDown(self) -> None:
        self.window._cancel_pending_search()
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.environment.stop()
        self.directory.cleanup()

    def test_support_button_opens_only_the_support_page(self) -> None:
        button = self.window.support_button
        self.assertEqual(button.get_accessible().get_name(), "Support the project")
        with patch.object(password_app.webbrowser, "open", return_value=True) as opened:
            button.clicked()
        opened.assert_called_once_with(password_app.SUPPORT_URL)

    def test_tell_a_friend_copies_the_website_address_and_opens_nothing(self) -> None:
        import page_settings

        button = self.window.tell_friend_button
        self.assertEqual(button.get_label(), "Tell a friend")
        with patch.object(self.window, "on_copy_text") as copied, patch.object(password_app.webbrowser, "open") as opened:
            button.clicked()
        copied.assert_called_once_with(page_settings.WEBSITE_URL)
        opened.assert_not_called()

    def test_the_website_address_follows_the_app_language(self) -> None:
        import page_settings

        spanish = {"website-language:en": "website-language:es"}
        with patch.object(page_settings, "_", lambda text: spanish.get(text, text)):
            self.assertEqual(page_settings.website_address(), page_settings.WEBSITE_URL + "es/")
        self.assertEqual(page_settings.website_address(), page_settings.WEBSITE_URL)
