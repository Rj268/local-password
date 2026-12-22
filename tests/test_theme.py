"""One colour palette: desktop stylesheets come from theme.PALETTE and match the other platforms."""

from __future__ import annotations

import os
import re
import unittest
from pathlib import Path
import unittest.mock
from unittest.mock import patch

import theme
from tests.test_accessibility import AA_NORMAL_TEXT, contrast

ROOT = Path(__file__).resolve().parents[1]
HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")


def _kotlin_colors(scheme: str) -> dict[str, str]:
    """Role → #RRGGBB for one colour scheme in LocalPasswordTheme.kt."""
    source = (ROOT / "android/app/src/main/java/app/localpassword/LocalPasswordTheme.kt").read_text(encoding="utf-8")
    body = source.split(f"val {scheme} =", 1)[1].split(")\n\n", 1)[0]
    return {
        role: "#" + value[2:].upper()
        for role, value in re.findall(r"(\w+) = Color\(0x([0-9A-Fa-f]{8})\)", body)
    }


class PaletteTests(unittest.TestCase):
    def test_every_colour_is_a_six_digit_hex(self) -> None:
        for name, value in theme.PALETTE.items():
            with self.subTest(name=name):
                self.assertRegex(value, r"^#[0-9A-F]{6}$")

    def test_stylesheets_use_only_palette_names(self) -> None:
        for template in (theme.APP_STYLES, theme.NATIVE_DIALOG_STYLES):
            self.assertEqual(HEX.findall(template), [])
            self.assertNotIn("$", theme.render(template))
        self.assertIn(theme.BRAND, theme.native_dialog_stylesheet())
        self.assertIn(theme.PALETTE["text"], theme.native_dialog_stylesheet())
        self.assertIn(theme.PALETTE["background"], theme.native_dialog_stylesheet())

    def test_page_text_has_a_dark_colour(self) -> None:
        light, dark = set(), set()
        for selectors, body in re.findall(r"([^{}]+)\{([^}]*)\}", theme.APP_STYLES):
            colour = re.search(r"(?<![-\w])color:\s*\$(\w+)", body)
            if not colour:
                continue
            for selector in (part.strip() for part in selectors.split(",")):
                if selector.startswith("window.app.dark"):
                    dark.add(selector.removeprefix("window.app.dark").strip())
                elif colour[1] in ("text", "muted") and selector != "window.app":
                    light.add(selector)
        self.assertIn(".secret", light)
        self.assertEqual(light - dark, set())

    def test_pop_up_windows_get_every_window_rule(self) -> None:
        # GTK's CSS name for a pop-up is "dialog" or "messagedialog", so "window.app" misses it.
        sheet = theme.app_stylesheet()
        for kind in ("dialog", "messagedialog"):
            self.assertEqual(sheet.count("window.app"), sheet.count(f"\n{kind}.app"), kind)
            self.assertIn(f"{kind}.app.dark entry", sheet)
        self.assertNotIn("dialog.sidebar", sheet)

    def test_every_palette_colour_is_used(self) -> None:
        templates = theme.APP_STYLES + theme.NATIVE_DIALOG_STYLES
        for name in theme.PALETTE:
            with self.subTest(name=name):
                self.assertRegex(templates, rf"\${name}\b")

    def test_desktop_code_names_no_colours_of_its_own(self) -> None:
        for module in ("password_app.py", "browser_native.py"):
            with self.subTest(module=module):
                self.assertEqual(HEX.findall((ROOT / module).read_text(encoding="utf-8")), [])

    def test_brand_green_is_the_same_everywhere(self) -> None:
        colors = (ROOT / "android/app/src/main/res/values/colors.xml").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'<color name="green">(#[0-9A-Fa-f]{6})</color>', colors)[1].upper(), theme.BRAND)
        popup = (ROOT / "extensions/shared/popup.css").read_text(encoding="utf-8")
        button = re.search(r"\bbutton \{[^}]*background: (#[0-9A-Fa-f]{6})", popup)
        self.assertEqual(button[1].upper(), theme.BRAND)
        site = (ROOT / "site/style.css").read_text(encoding="utf-8")
        self.assertEqual(re.search(r"--brand: (#[0-9A-Fa-f]{6})", site)[1].upper(), theme.BRAND)

    def test_light_background_matches_android(self) -> None:
        light = _kotlin_colors("EmeraldLight")
        self.assertEqual(light["background"], theme.PALETTE["background"])
        dark = _kotlin_colors("EmeraldDark")
        self.assertEqual(dark["onPrimary"], theme.PALETTE["dark_on_primary"])


class DialogThemeTests(unittest.TestCase):
    def test_the_browser_dialog_has_a_readable_dark_theme(self) -> None:
        sheet = theme.native_dialog_stylesheet()
        self.assertIn("dialog.dark", sheet)
        p = theme.PALETTE
        for foreground, background in (
            (p["dark_text"], p["dark_background"]),
            (p["dark_text"], p["dark_field"]),
            (p["dark_text"], p["dark_control"]),
            (p["dark_on_primary"], p["dark_primary"]),
        ):
            with self.subTest(foreground=foreground, background=background):
                self.assertGreaterEqual(contrast(foreground, background), AA_NORMAL_TEXT)

    def test_high_contrast_themes_are_recognised(self) -> None:
        class Settings:
            def __init__(self, name: str) -> None:
                self.name = name

            def get_property(self, _key: str) -> str:
                return self.name

        class Gtk:
            class Settings:
                current = Settings("Adwaita")

                @classmethod
                def get_default(cls):
                    return cls.current

        with patch.dict(os.environ, {"GTK_THEME": ""}), patch.object(theme.sys, "platform", "linux"):
            self.assertFalse(theme.high_contrast_active(Gtk))
            for name in ("HighContrast", "HighContrastInverse", "High Contrast", "adwaita-highcontrast"):
                Gtk.Settings.current = Settings(name)
                with self.subTest(name=name):
                    self.assertTrue(theme.high_contrast_active(Gtk))
        with patch.dict(os.environ, {"GTK_THEME": "HighContrast"}), patch.object(theme.sys, "platform", "linux"):
            self.assertTrue(theme.high_contrast_active(None))

    def test_high_contrast_leaves_the_app_unstyled(self) -> None:
        import password_app

        gtk = unittest.mock.MagicMock()
        with patch.object(password_app, "high_contrast_active", return_value=True):
            password_app.install_styles(gtk, unittest.mock.MagicMock())
        gtk.StyleContext.add_provider_for_screen.assert_not_called()
        with patch.object(password_app, "high_contrast_active", return_value=False):
            password_app.install_styles(gtk, unittest.mock.MagicMock())
        gtk.StyleContext.add_provider_for_screen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
