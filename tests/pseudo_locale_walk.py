"""Print, as JSON, every piece of on-screen text the pseudo-locale did not mark.

Run by test_translations.py in a subprocess with LOCAL_PASSWORD_PSEUDO_LOCALE=1,
because the locale is chosen once when i18n is imported.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

import i18n  # noqa: E402
import password_app  # noqa: E402


def settle() -> None:
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)


def texts(root) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []

    def add(kind: str, widget, value) -> None:
        if value:
            found.append((f"{type(widget).__name__}.{kind}", value))

    def walk(widget) -> None:
        if isinstance(widget, Gtk.Window):
            add("title", widget, widget.get_title())
        if isinstance(widget, Gtk.Label):
            add("label", widget, widget.get_text())
        if isinstance(widget, (Gtk.Button, Gtk.Expander)) and not isinstance(widget, Gtk.ComboBox):
            add("label", widget, widget.get_label())
        if isinstance(widget, Gtk.Entry):
            add("placeholder", widget, widget.get_placeholder_text())
        if isinstance(widget, Gtk.ComboBox):
            model = widget.get_model()
            if model is not None and model.get_n_columns() > 0 and model.get_column_type(0).name == "gchararray":
                column = widget.get_entry_text_column() if widget.get_entry_text_column() >= 0 else 0
                for row in model:
                    add("choice", widget, row[column])
        add("tooltip", widget, widget.get_tooltip_text())
        accessible = widget.get_accessible()
        if accessible is not None:
            add("name", widget, accessible.get_name())
            add("description", widget, accessible.get_description())
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                walk(child)
        if isinstance(widget, Gtk.MenuButton) and widget.get_popup() is not None:
            walk(widget.get_popup())

    walk(root)
    return found


def main() -> int:
    with tempfile.TemporaryDirectory() as data_home:
        os.environ["XDG_DATA_HOME"] = data_home
        password_app.install_styles(Gtk, Gdk)
        app = password_app.PasswordWindow(Gtk, Gdk)
        seen: list[tuple[str, str]] = []
        sections = ("dashboard", "generate", "saved", "settings")
        for section in sections:
            app.show_section(section)
            settle()
            seen += texts(app.window)
        app.on_generate(None)
        settle()
        seen += texts(app.window)
        app.saved = [
            password_app.SavedPassword("Synthetic Bank", "Synthetic-Bank-Value-42!", favorite=True, url="https://bank.example"),
            password_app.SavedPassword("Synthetic Mail", "short", username="someone@example.com"),
            password_app.SavedPassword("Synthetic Old", "Synthetic-Old-Value-42!", archived=True),
        ]
        app.locked = False
        app._refresh_saved_rows()
        for section in sections:
            app.show_section(section)
            settle()
            for expander in [w for w in _all(app.window) if isinstance(w, Gtk.Expander)]:
                expander.set_expanded(True)
            settle()
            seen += texts(app.window)
        app._cancel_pending_search()
        app.window.destroy()
        settle()
    data = {"Synthetic Bank", "Synthetic Mail", "Synthetic Old", "someone@example.com", "https://bank.example"}
    # Each login's letter badge shows the first letter of its name.
    data |= {value[0].upper() for value in data}
    unmarked = sorted(
        {
            f"{kind}: {value}"
            for kind, value in seen
            if re.search(r"[A-Za-z]", value)
            and i18n.PSEUDO_START not in value
            and value.lstrip("★ ") not in data
            # The support info line stays in English so a bug report reads the same everywhere.
            and not re.fullmatch(r"Local Password \d+\.\d+\.\d+ \([^)]*\)", value)
        }
    )
    print(json.dumps(unmarked, ensure_ascii=False, indent=1))
    return 0


def _all(root) -> list:
    found = [root]
    if isinstance(root, Gtk.Container):
        for child in root.get_children():
            found += _all(child)
    return found


if __name__ == "__main__":
    raise SystemExit(main())
