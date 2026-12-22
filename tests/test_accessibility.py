from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import password_app
import theme

AA_NORMAL_TEXT = 4.5

LIGHT_SURFACES = ("#FFFFFF", "#F8F8F5", "#F3F8F3")
DARK_SURFACES = ("#101C17", "#17271F", "#1C3026", "#141816", "#252B28", "#253C30")
LIGHT_ACCENT = "#08775B"
DARK_PRIMARY_BUTTON = "#8CE2BD"


def _relative_luminance(color: str) -> float:
    channels = [int(color.lstrip("#")[index : index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(foreground: str, background: str) -> float:
    lighter, darker = sorted((_relative_luminance(foreground), _relative_luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _expand(color: str) -> str:
    color = color.upper()
    if color == "#FFF":
        return "#FFFFFF"
    return color


def style_rules(css: str) -> list[tuple[list[str], dict[str, str]]]:
    rules = []
    for block in css.split("}"):
        if "{" not in block:
            continue
        selectors, declarations = block.split("{", 1)
        values = {}
        for declaration in declarations.split(";"):
            if ":" in declaration:
                name, value = declaration.split(":", 1)
                values[name.strip()] = value.strip()
        rules.append(([s.strip() for s in selectors.split(",") if s.strip()], values))
    return rules


def text_pairs(css: str) -> list[tuple[str, str, str]]:
    """Every (selector, text color, background) pair the stylesheet can draw.

    A rule that sets its own background is checked against it. Labels on
    filled buttons are checked against the button fill. Everything else is
    checked against every surface of its theme.
    """
    pairs = []
    for selectors, values in style_rules(css):
        color = values.get("color")
        if not color or not re.fullmatch(r"#[0-9A-Fa-f]{3}([0-9A-Fa-f]{3})?", color):
            continue
        color = _expand(color)
        for selector in selectors:
            dark = "window.app.dark" in selector
            if ".sidebar" in selector or "side-nav" in selector:
                # The side strip draws its own deep green in both themes.
                names = ("sidebar", "sidebar_hover", "sidebar_active") if not dark else (
                    "dark_sidebar", "dark_sidebar_hover", "dark_sidebar_active")
                backgrounds = tuple(theme.PALETTE[name] for name in names)
            elif "background-color" in values:
                backgrounds = (_expand(values["background-color"]),)
            elif "button.primary" in selector and dark:
                backgrounds = (DARK_PRIMARY_BUTTON,)
            elif re.search(r"button\.(primary|mode\.on|chip\.on|nav\.on)", selector) or "selection" in selector:
                backgrounds = (LIGHT_ACCENT, "#065B46")
            else:
                backgrounds = DARK_SURFACES if dark else LIGHT_SURFACES
            pairs.extend((selector, color, background) for background in backgrounds)
    return pairs


class ContrastTests(unittest.TestCase):
    def test_contrast_helper_matches_known_values(self) -> None:
        self.assertAlmostEqual(contrast("#000000", "#FFFFFF"), 21.0, places=2)
        self.assertAlmostEqual(contrast("#737B75", "#FFFFFF"), 4.36, places=2)

    def test_every_text_color_meets_wcag_aa(self) -> None:
        pairs = text_pairs(password_app.STYLES)
        self.assertGreater(len(pairs), 100)
        failing = [
            f"{selector}: {color} on {background} = {contrast(color, background):.2f}"
            for selector, color, background in pairs
            if contrast(color, background) < AA_NORMAL_TEXT
        ]
        self.assertEqual(failing, [])

    def test_hint_text_is_the_darker_token(self) -> None:
        self.assertNotIn("#737B75", password_app.STYLES.upper())
        self.assertGreaterEqual(contrast("#5F6661", "#F3F8F3"), AA_NORMAL_TEXT)

    def test_font_sizes_follow_system_text_scaling(self) -> None:
        # GTK 3 scales pt and em sizes with the text scaling factor, but not px.
        self.assertEqual(re.findall(r"font-size:\s*[0-9.]+px", password_app.STYLES), [])
        bridge = (Path(__file__).resolve().parents[1] / "browser_native.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"font-size:\s*[0-9.]+px", bridge), [])


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class ScreenReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("Atk", "1.0")
        from gi.repository import Atk, Gdk, Gtk

        self.atk = Atk
        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self) -> None:
        self.window._cancel_pending_search()
        self.window.window.destroy()
        self.settle()
        self.environment.stop()
        self.directory.cleanup()

    def settle(self) -> None:
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)

    def test_strength_meter_describes_its_level_in_words(self) -> None:
        self.window.on_generate(None)
        accessible = self.window.meter.get_accessible()
        self.assertEqual(accessible.get_name(), "Strength meter")
        self.assertIn(self.window.strength.get_text(), accessible.get_description())
        self.assertIn(self.window.bits.get_text(), accessible.get_description())

    def test_every_page_fits_a_small_scaled_laptop_screen(self) -> None:
        # 1366x768 at 150% scaling leaves about 911x512 for the window.
        self.window.window.show_all()
        for section in ("generate", "dashboard", "saved", "settings"):
            self.window.show_section(section)
            self.settle()
            with self.subTest(section=section):
                self.assertLessEqual(self.window.window.get_preferred_width()[0], 911)
                self.assertLessEqual(self.window.window.get_preferred_height()[0], 512)

    def test_create_with_words_does_not_widen_the_window(self) -> None:
        self.window.window.show_all()
        self.window.show_section("generate")
        self.window.set_mode("passphrase")
        self.window.on_generate(None)
        self.settle()
        self.assertLessEqual(self.window.window.get_preferred_width()[0], 911)

    def controls(self, root=None):
        gtk = self.gtk
        interactive = (gtk.Button, gtk.Entry, gtk.Switch, gtk.ComboBox, gtk.Scale, gtk.TextView, gtk.Expander)
        found = []

        def walk(widget):
            if isinstance(widget, interactive):
                found.append(widget)
            if isinstance(widget, (gtk.Button, gtk.ComboBox, gtk.SpinButton)):
                return
            if isinstance(widget, gtk.Container):
                for child in widget.get_children():
                    walk(child)

        walk(root or self.window.window)
        return found

    def spoken(self, widget) -> str:
        return widget.get_accessible().get_name() or ""

    def unlock_with(self, *items) -> None:
        self.window.saved = list(items)
        self.window.locked = False
        self.window.show_section("saved")
        self.window._refresh_saved_rows()
        self.settle()

    def test_every_control_has_a_spoken_name(self) -> None:
        self.unlock_with(
            password_app.SavedPassword("Bank", "Synthetic-Bank-Value-42!", favorite=True),
            password_app.SavedPassword("Mail", "Synthetic-Mail-Value-42!"),
        )
        for row_expander in [w for w in self.controls() if isinstance(w, self.gtk.Expander)]:
            row_expander.set_expanded(True)
        self.settle()
        controls = self.controls()
        self.assertGreater(len(controls), 50)
        unnamed = [
            f"{type(widget).__name__} {self.spoken(widget)!r}"
            for widget in controls
            if not re.search(r"[A-Za-z]", self.spoken(widget))
        ]
        self.assertEqual(unnamed, [])

    def test_buttons_in_each_entry_say_which_entry(self) -> None:
        self.unlock_with(
            password_app.SavedPassword("Bank", "Synthetic-Bank-Value-42!", favorite=True),
            password_app.SavedPassword("Mail", "Synthetic-Mail-Value-42!"),
        )
        names = [self.spoken(widget) for widget in self.controls()]
        # Every row in the list names its login; the details beside it name the chosen one.
        self.assertIn("View details for Bank", names)
        self.assertIn("View details for Mail", names)
        self.assertIn("Remove Bank from favorites", names)
        for entry in ("Bank", "Mail"):
            self.window._choose_saved(next(item for item in self.window.saved if item.name == entry))
            self.settle()
            names = [self.spoken(widget) for widget in self.controls()]
            for action in ("Show password for", "Copy password for", "Edit", "Manage"):
                self.assertIn(f"{action} {entry}", names)
        self.assertIn("Add Mail to favorites", names)
        self.assertIn("Password hidden", [self.spoken(w) for w in self._labels()])

    def _labels(self):
        found = []

        def walk(widget):
            if isinstance(widget, self.gtk.Label):
                found.append(widget)
            if isinstance(widget, self.gtk.Container):
                for child in widget.get_children():
                    walk(child)

        walk(self.window.window)
        return found

    def test_captions_are_linked_to_their_controls(self) -> None:
        for control, caption in (
            (self.window.uppercase, "Uppercase (A–Z)"),
            (self.window.length, "Password length"),
            (self.window.exclude_entry, "Also exclude"),
            (self.window.auto_lock_combo, "Auto-lock"),
        ):
            relations = control.get_accessible().ref_relation_set()
            relation = relations.get_relation_by_type(self.atk.RelationType.LABELLED_BY)
            self.assertIsNotNone(relation, caption)
            self.assertEqual(self.spoken(control), caption)

    def test_selected_choice_is_announced(self) -> None:
        self.window.set_mode("passphrase")
        self.assertEqual(self.window.mode_words.get_accessible().get_description(), "Selected")
        self.assertEqual(self.window.mode_characters.get_accessible().get_description(), "")
        self.window.set_separator("-")
        descriptions = {
            self.spoken(button): button.get_accessible().get_description()
            for button in self.window.separator_buttons.values()
        }
        self.assertEqual(descriptions["Hyphen separator"], "Selected")
        self.assertEqual(descriptions["Space separator"], "")

    def test_text_grows_with_the_system_text_scale(self) -> None:
        settings = self.gtk.Settings.get_default()
        original = settings.get_property("gtk-xft-dpi")

        def title_height(dpi: int) -> int:
            settings.set_property("gtk-xft-dpi", dpi * 1024)
            title = self.gtk.Label(label="Vault")
            title.get_style_context().add_class("section-title")
            holder = self.gtk.OffscreenWindow()
            holder.add(title)
            holder.show_all()
            self.settle()
            height = title.get_preferred_height()[1]
            holder.destroy()
            return height

        try:
            normal = title_height(96)
            doubled = title_height(192)
        finally:
            settings.set_property("gtk-xft-dpi", original)
        self.assertGreater(doubled / normal, 1.6)

    def test_keyboard_focus_draws_an_outline(self) -> None:
        import cairo

        # Draw the outline instead of reading outline-color back: PyGObject 3.42
        # (Ubuntu 22.04) frees the returned Gdk.RGBA before Python sees it.
        style = self.window.copy_button.get_style_context()
        self.assertGreaterEqual(style.get_property("outline-width", self.gtk.StateFlags.FOCUSED), 2)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 50)
        context = cairo.Context(surface)
        style.save()
        try:
            style.set_state(self.gtk.StateFlags.FOCUSED)
            self.gtk.render_focus(style, context, 20, 15, 40, 20)
        finally:
            style.restore()
        surface.flush()
        data = surface.get_data()
        stride = surface.get_stride()
        painted = set()
        for y in range(surface.get_height()):
            for x in range(surface.get_width()):
                blue, green, red, alpha = data[y * stride + x * 4 : y * stride + x * 4 + 4]
                if alpha == 255:
                    painted.add((red, green, blue))
        self.assertIn((0x08, 0x77, 0x5B), painted)


if __name__ == "__main__":
    unittest.main()
