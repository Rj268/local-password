from __future__ import annotations

import re
import unittest

import password_app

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
            if "background-color" in values:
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


if __name__ == "__main__":
    unittest.main()
