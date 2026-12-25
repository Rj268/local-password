"""The desktop colour palette, defined once.

Every colour the desktop app and its browser unlock dialog paint with comes
from PALETTE. The stylesheets below name colours as ``$token``.
tests/test_theme.py checks that the shared brand colours match Android
(res/values/colors.xml, LocalPasswordTheme.kt), the browser extension
(extensions/shared/popup.css) and the website.
"""

from __future__ import annotations

import os
import re
import sys
from string import Template

# The brand green every platform shares.
BRAND = "#08775B"

PALETTE: dict[str, str] = {
    # Light
    "background": "#F3F8F3",
    "text": "#202522",
    "muted": "#5F6661",
    "surface": "#FFFFFF",
    "surface_soft": "#F8F8F5",
    "line": "#E2E4DF",
    "brand": BRAND,
    "brand_hover": "#065B46",
    "on_brand": "#FFFFFF",
    "fair": "#8A6A12",
    "warning": "#A15C12",
    "danger": "#9C3B3B",
    "code_background": "#1A1F1D",
    "code_text": "#F5F4EF",
    "card_title": "#123D30",
    "summary_background": "#E3F3EA",
    "summary_text": "#245542",
    "block_line": "#DDE7DF",
    "slab_background": "#D6F2E5",
    "slab_text": "#124535",
    # Dark
    "dark_background": "#141816",
    "dark_window": "#101C17",
    "dark_text": "#E8EBE8",
    "dark_muted": "#9AA39D",
    "dark_surface": "#1E2321",
    "dark_surface_soft": "#191E1C",
    "dark_field": "#141816",
    "dark_line": "#2F3633",
    "dark_control": "#252B28",
    "dark_brand_text": "#5FBF9A",
    "dark_fair": "#D0B15A",
    "dark_warning": "#E0A070",
    "dark_weak_bar": "#C9843A",
    "dark_code_background": "#0C0F0E",
    "dark_scroll_trough": "#1A1F1D",
    "dark_scroll_slider": "#3A433F",
    "dark_card": "#17271F",
    "dark_card_title": "#DCEFE3",
    "dark_block": "#1C3026",
    "dark_block_line": "#40594C",
    "dark_combo": "#253C30",
    "dark_summary_background": "#244234",
    "dark_summary_text": "#CDEBDD",
    "dark_slab_background": "#23513F",
    "dark_slab_text": "#BCF7DB",
    "dark_primary": "#8CE2BD",
    "dark_primary_hover": "#ADF0D3",
    "dark_on_primary": "#003828",
    # The side strip: the one deep-green element; everything else stays quiet.
    "sidebar": "#0E4F3C",
    "sidebar_text": "#E4F4EC",
    "sidebar_muted": "#BFE0D2",
    "sidebar_hover": "#155C47",
    "sidebar_active": "#1D6B53",
    "sidebar_accent": "#A6EFCF",
    "sidebar_line": "#2E6E59",
    "sidebar_warning": "#F8D4A8",
    "dark_sidebar": "#0C241B",
    "dark_sidebar_hover": "#133328",
    "dark_sidebar_active": "#1A4234",
}


def render(template: str) -> str:
    """Fill ``$token`` names in a stylesheet from PALETTE. An unknown name raises KeyError."""
    return Template(template).substitute(PALETTE)


APP_STYLES = """
window.app {
  background-color: $background;
  color: $text;
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
}
.header-bar {
  background-color: transparent;
}
.brand {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 16.5pt;
  font-weight: 700;
  color: $text;
}
.section-title {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 21pt;
  font-weight: 700;
  color: $text;
}
.card {
  background-color: $surface;
  background-image: none;
  border: 1px solid $line;
  border-radius: 20px;
}
.entry-card {
  background-color: $surface_soft;
  border: 1px solid $line;
  border-radius: 10px;
}
.eyebrow {
  color: $text;
  font-size: 12.75pt;
  font-weight: 700;
}
.title {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 21pt;
  font-weight: 700;
}
.lede, .hint, .footer, .caption {
  color: $muted;
}
.vault-status {
  font-size: 9.75pt;
  font-weight: 600;
  color: $muted;
}
.vault-status.unlocked {
  color: $brand;
}
.vault-status.locked {
  color: $warning;
}
.stat-value {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 24pt;
  font-weight: 700;
  color: $text;
}
.stat-label {
  color: $muted;
  font-size: 9.75pt;
}
.saved-name {
  font-weight: 700;
  color: $text;
}
.recovery-key, .pairing-code {
  font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
  font-size: 12pt;
  font-weight: 700;
  color: $text;
}
.pairing-code {
  font-size: 21pt;
}
.secret {
  font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
  color: $text;
}
.strength.strong, .strength.very-strong { color: $brand; font-weight: 700; }
.strength.fair { color: $fair; font-weight: 700; }
.strength.weak, .strength.very-weak { color: $warning; font-weight: 700; }
.bits { font-size: 10.5pt; color: $muted; }
.slab {
  background-color: $code_background;
  border-radius: 10px;
}
.slab text {
  color: $code_text;
  background-color: $code_background;
  font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
  font-size: 12pt;
}
button.mode, button.chip, button.primary, button.secondary, button.destructive, button.nav {
  background-image: none;
  box-shadow: none;
  text-shadow: none;
  border-radius: 10px;
  border: 1px solid $line;
  padding: 8px 14px;
  font-weight: 600;
}
button.nav {
  padding: 10px 12px;
}
combobox button {
  background-image: none;
  background-color: $surface_soft;
  border: 1px solid $line;
  border-radius: 10px;
  box-shadow: none;
  text-shadow: none;
  padding: 8px 12px;
  font-weight: 600;
}
combobox button label {
  color: $muted;
}
button.inline {
  padding: 2px 10px;
}
button.mode.off, button.chip.off, button.secondary, button.nav.off {
  background-color: $surface_soft;
  color: $muted;
  border-color: $line;
}
button.mode.off label, button.chip.off label, button.secondary label, button.nav.off label {
  color: $muted;
}
button.mode.on, button.chip.on, button.primary, button.nav.on {
  background-color: $brand;
  color: $on_brand;
  border-color: $brand;
}
button.mode.on:hover, button.chip.on:hover, button.primary:hover, button.nav.on:hover {
  background-color: $brand_hover;
  border-color: $brand_hover;
}
button.mode.on label, button.chip.on label, button.primary label, button.nav.on label {
  color: $on_brand;
}
button.note-danger {
  color: $danger;
}
button.login-row {
  background-image: none;
  background-color: $surface;
  border: none;
  border-radius: 10px;
  box-shadow: none;
  padding: 7px 10px;
}
button.login-row:hover {
  background-color: $surface_soft;
}
button.login-row.selected {
  background-color: $slab_background;
}
.badge {
  background-color: $summary_background;
  color: $summary_text;
  border-radius: 999px;
  min-width: 32px;
  min-height: 32px;
  font-weight: 700;
}
button.login-row.selected .badge {
  background-color: $surface;
}
.caption {
  font-size: 9.5pt;
}
.code {
  font-size: 15pt;
  font-weight: 600;
  font-feature-settings: "tnum";
}
.code-line {
  font-feature-settings: "tnum";
}
.caption.ending, .hint.ending {
  color: $warning;
}
.pick-list, .pick-list row {
  background-color: $surface;
}
.pick-list row:selected, .pick-list row:selected label {
  background-color: $slab_background;
  color: $summary_text;
}
.code-card {
  padding: 12px 16px;
}
.row-star {
  color: $brand;
}
.detail-title {
  font-family: "Segoe UI", "DejaVu Sans", sans-serif;
  font-size: 18pt;
  font-weight: 700;
  color: $text;
}
.detail-pane {
  background-color: $surface_soft;
  border: 1px solid $line;
  border-radius: 14px;
}
.sidebar {
  background-color: $sidebar;
  border: none;
  padding: 18px 12px 16px 12px;
}
.sidebar .brand {
  color: $sidebar_text;
  font-size: 13pt;
}
button.side-nav {
  background-image: none;
  background-color: $sidebar;
  border: none;
  border-radius: 10px;
  box-shadow: none;
  text-shadow: none;
  padding: 9px 12px;
  font-weight: 600;
}
button.side-nav label {
  color: $sidebar_muted;
}
button.side-nav:hover {
  background-color: $sidebar_hover;
}
button.side-nav:hover label {
  color: $sidebar_text;
}
button.side-nav.on {
  background-color: $sidebar_active;
  box-shadow: inset 3px 0 0 $sidebar_accent;
}
button.side-nav.on label {
  color: $sidebar_text;
}
.sidebar .vault-status {
  color: $sidebar_muted;
}
.sidebar .vault-status.unlocked {
  color: $sidebar_accent;
}
.sidebar .vault-status.locked {
  color: $sidebar_warning;
}
.sidebar button.secondary {
  background-color: $sidebar_hover;
  border-color: $sidebar_line;
}
.sidebar button.secondary label {
  color: $sidebar_text;
}
.sidebar button.secondary:hover {
  background-color: $sidebar_active;
}
.danger { color: $danger; }
button.destructive {
  background-color: $danger;
  border-color: $danger;
  color: $on_brand;
}
button.destructive:disabled { opacity: 0.45; }
progressbar trough {
  min-height: 8px;
  background-color: $line;
  border-radius: 999px;
  border: none;
}
progressbar progress {
  background-image: none;
  background-color: $brand;
  border-radius: 999px;
  border: none;
}
progressbar.weak progress {
  background-color: $warning;
}
entry, spinbutton {
  border-radius: 8px;
  border-color: $line;
  min-height: 34px;
}
window.app.dark {
  background-color: $dark_background;
  color: $dark_text;
}
window.app.dark .card {
  background-color: $dark_surface;
  border-color: $dark_line;
}
window.app.dark .entry-card {
  background-color: $dark_surface_soft;
  border-color: $dark_line;
}
window.app.dark .brand,
window.app.dark .section-title,
window.app.dark .title,
window.app.dark .saved-name,
window.app.dark .secret,
window.app.dark .recovery-key,
window.app.dark .pairing-code,
window.app.dark .stat-value,
window.app.dark .bits {
  color: $dark_text;
}
window.app.dark .lede,
window.app.dark .hint,
window.app.dark .footer,
window.app.dark .caption,
window.app.dark .stat-label,
window.app.dark .vault-status {
  color: $dark_muted;
}
window.app.dark .eyebrow,
window.app.dark .strength.strong,
window.app.dark .strength.very-strong,
window.app.dark .vault-status.unlocked {
  color: $dark_brand_text;
}
window.app.dark .strength.fair {
  color: $dark_fair;
}
window.app.dark .strength.weak,
window.app.dark .strength.very-weak,
window.app.dark .danger,
window.app.dark button.note-danger,
window.app.dark .vault-status.locked {
  color: $dark_warning;
}
window.app.dark button.mode.off,
window.app.dark button.chip.off,
window.app.dark button.secondary,
window.app.dark button.nav.off {
  background-color: $dark_control;
  color: $dark_muted;
  border-color: $dark_line;
}
window.app.dark button.mode.off label,
window.app.dark button.chip.off label,
window.app.dark button.secondary label,
window.app.dark button.nav.off label {
  color: $dark_muted;
}
window.app.dark button.mode.on,
window.app.dark button.chip.on,
window.app.dark button.primary,
window.app.dark button.nav.on {
  background-color: $brand;
  border-color: $brand;
}
window.app.dark .settings-block {
  border-top-color: $dark_line;
}
window.app.dark .code, window.app.dark .code-line {
  color: $dark_text;
}
window.app.dark .pick-list, window.app.dark .pick-list row {
  background-color: $dark_control;
  color: $dark_text;
}
window.app.dark .pick-list row:selected {
  background-color: $dark_surface_soft;
}
window.app.dark .caption.ending,
window.app.dark .hint.ending {
  color: $dark_warning;
}
window.app.dark button.login-row {
  background-color: $dark_card;
}
window.app.dark button.login-row:hover {
  background-color: $dark_surface_soft;
}
window.app.dark button.login-row.selected {
  background-color: $dark_slab_background;
}
window.app.dark .badge {
  background-color: $dark_summary_background;
  color: $dark_summary_text;
}
window.app.dark button.login-row.selected .badge {
  background-color: $dark_surface;
}
window.app.dark .row-star {
  color: $dark_brand_text;
}
window.app.dark .detail-title {
  color: $dark_text;
}
window.app.dark .detail-pane {
  background-color: $dark_surface_soft;
  border-color: $dark_line;
}
window.app.dark .sidebar,
window.app.dark button.side-nav {
  background-color: $dark_sidebar;
}
window.app.dark button.side-nav:hover,
window.app.dark .sidebar button.secondary {
  background-color: $dark_sidebar_hover;
}
window.app.dark .sidebar button.secondary label {
  color: $sidebar_text;
}
window.app.dark button.side-nav.on,
window.app.dark .sidebar button.secondary:hover {
  background-color: $dark_sidebar_active;
}
window.app.dark entry {
  background-color: $dark_field;
  color: $dark_text;
  border-color: $dark_line;
}
window.app.dark entry selection {
  background-color: $brand;
  color: $on_brand;
}
window.app.dark progressbar trough {
  background-color: $dark_line;
}
window.app.dark textview {
  background-color: $dark_field;
  color: $dark_text;
}
window.app.dark textview text {
  background-color: $dark_field;
  color: $dark_text;
}
window.app.dark .slab,
window.app.dark .slab text {
  background-color: $dark_code_background;
  color: $dark_text;
}
window.app.dark spinbutton,
window.app.dark spinbutton entry {
  background-color: $dark_field;
  color: $dark_text;
}
window.app.dark spinbutton button {
  background-image: none;
  background-color: $dark_control;
  color: $dark_text;
  border-color: $dark_line;
}
window.app.dark spinbutton button label {
  color: $dark_text;
}
window.app.dark scrollbar trough {
  background-color: $dark_scroll_trough;
}
window.app.dark scrollbar slider {
  background-color: $dark_scroll_slider;
}
window.app.dark checkbutton label {
  color: $dark_text;
}
window.app.dark progressbar.weak progress {
  background-color: $dark_weak_bar;
}

.card-title { font-size: 15.75pt; font-weight: 600; color: $card_title; }
.health-summary { background-color: $summary_background; color: $summary_text; border-radius: 14px; padding: 14px; }
.settings-block { border-top: 1px solid $block_line; padding-top: 18px; margin-top: 6px; }
.slab, .slab text { background-color: $slab_background; color: $slab_text; }
switch { border-radius: 20px; min-width: 46px; min-height: 26px; }
switch:checked { background-color: $brand; background-image: none; }
scale highlight { background-color: $brand; }
expander title { color: $brand; }
*:link, *:visited { color: $brand; }
window.app.dark { background-color: $dark_window; }
window.app.dark .card { background-color: $dark_card; border-color: $dark_block_line; }
window.app.dark .card-title { color: $dark_card_title; }
window.app.dark .entry-card { background-color: $dark_block; border-color: $dark_block_line; }
window.app.dark .settings-block { border-color: $dark_block_line; }
window.app.dark .health-summary { background-color: $dark_summary_background; color: $dark_summary_text; }
window.app.dark .slab, window.app.dark .slab text { background-color: $dark_slab_background; color: $dark_slab_text; }
window.app.dark button.primary { background-color: $dark_primary; border-color: $dark_primary; }
window.app.dark button.primary label { color: $dark_on_primary; }
window.app.dark button.primary:hover { background-color: $dark_primary_hover; }
window.app.dark expander title { color: $dark_primary; }
window.app.dark *:link, window.app.dark *:visited { color: $dark_primary; }
window.app.dark switch:checked { background-color: $dark_primary; }
window.app.dark scale highlight { background-color: $dark_primary; }
window.app.dark combobox button {
  background-image: none;
  background-color: $dark_combo;
  border-color: $dark_block_line;
  color: $dark_card_title;
}
window.app.dark combobox button label { color: $dark_card_title; }
button:focus, entry:focus, spinbutton:focus, switch:focus, scale:focus, checkbutton:focus,
textview:focus, expander title:focus, combobox button:focus {
  outline-color: $brand;
  outline-style: solid;
  outline-width: 2px;
  outline-offset: 1px;
}
window.app.dark button:focus, window.app.dark entry:focus, window.app.dark spinbutton:focus,
window.app.dark switch:focus, window.app.dark scale:focus, window.app.dark checkbutton:focus,
window.app.dark textview:focus, window.app.dark expander title:focus, window.app.dark combobox button:focus {
  outline-color: $dark_primary;
}
"""

# The small unlock dialog a browser opens through the native host.
NATIVE_DIALOG_STYLES = (
    "dialog { background: $background; color: $text; font-family: Segoe UI, sans-serif; font-size: 11.25pt; } "
    "entry { padding: 10px; border-radius: 8px; background: $surface; color: $text; } "
    "button { padding: 8px 16px; border-radius: 8px; } "
    "button.suggested-action { background: $brand; color: $on_brand; } "
    ".request-title { font-size: 16.5pt; font-weight: bold; } "
    "dialog.dark { background: $dark_background; color: $dark_text; } "
    "dialog.dark entry { background: $dark_field; color: $dark_text; border-color: $dark_line; } "
    "dialog.dark button { background: $dark_control; color: $dark_text; border-color: $dark_line; } "
    "dialog.dark button.suggested-action { background: $dark_primary; color: $dark_on_primary; }"
)


# GTK names a pop-up "dialog" or "messagedialog", never "window", so a rule for window.app
# alone leaves every pop-up in the system's own colours.
WINDOW_KINDS = ("window", "dialog", "messagedialog")


def app_stylesheet() -> str:
    """APP_STYLES, with every window.app rule repeated for the app's pop-up windows."""

    def for_every_window(match: re.Match) -> str:
        selectors = [part.strip() for part in match[1].split(",")]
        repeated = [
            selector.replace("window.app", f"{kind}.app", 1)
            for selector in selectors
            for kind in (WINDOW_KINDS if selector.startswith("window.app") else WINDOW_KINDS[:1])
        ]
        return ",\n".join(repeated) + " {"

    return re.sub(r"([^{}]+)\{", for_every_window, render(APP_STYLES))


def native_dialog_stylesheet() -> str:
    return render(NATIVE_DIALOG_STYLES)


def high_contrast_active(gtk=None) -> bool:
    """True when the desktop uses a High Contrast theme.

    The app then adds none of its own colours, so the system theme the user chose shows through.
    """
    if sys.platform == "win32" and _windows_high_contrast():
        return True
    names = [os.environ.get("GTK_THEME", "")]
    if gtk is not None:
        settings = gtk.Settings.get_default()
        if settings is not None:
            names.append(settings.get_property("gtk-theme-name") or "")
    return any("highcontrast" in name.casefold().replace(" ", "").replace("-", "") for name in names)


def _windows_high_contrast() -> bool:
    import ctypes
    from ctypes import wintypes

    class HighContrast(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD), ("lpszDefaultScheme", wintypes.LPWSTR)]

    spi_get_high_contrast = 0x0042
    high_contrast_on = 0x00000001
    value = HighContrast()
    value.cbSize = ctypes.sizeof(HighContrast)
    try:
        windll = ctypes.windll  # type: ignore[attr-defined]
        if not windll.user32.SystemParametersInfoW(spi_get_high_contrast, value.cbSize, ctypes.byref(value), 0):
            return False
    except (AttributeError, OSError):
        return False
    return bool(value.dwFlags & high_contrast_on)
