from __future__ import annotations

import ast
import gettext
import json
import os
import re
import string
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import i18n

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import extract_messages  # noqa: E402

UI_KEYWORDS = {"label", "title", "text", "secondary_text", "tooltip_text", "placeholder_text", "message"}
# Method name -> index of the argument that is shown to the user.
UI_METHODS = {
    "set_text": 0,
    "set_label": 0,
    "set_markup": 0,
    "set_title": 0,
    "set_tooltip_text": 0,
    "set_tooltip_markup": 0,
    "set_placeholder_text": 0,
    "add_button": 0,
    "format_secondary_text": 0,
    "format_secondary_markup": 0,
    "set_subtitle": 0,
    "set_job_name": 0,
    "_sync_note": 0,
    "set_note": 0,
    "show_problem": 0,
    "_labeled": 0,
    "_chip": 0,
    "field": 0,
    "set_accessible_name": 1,
    "set_accessible_description": 1,
    "_switch_row": 1,
    "_menu_action": 1,
}
# Example input and file-format names stay as written in every language.
UNTRANSLATED_UI_TEXT = {"https://example.com"}


def fields(text: str) -> set[str]:
    return {name for _literal, name, _spec, _conversion in string.Formatter().parse(text) if name is not None}


def write_mo(path: Path, catalog: dict[str, str], plural_forms: str) -> None:
    """Compile a minimal GNU .mo file, so the test needs no gettext tools."""
    entries = {"": f"Content-Type: text/plain; charset=UTF-8\nPlural-Forms: {plural_forms}\n", **catalog}
    keys = sorted(entries)
    ids = b"".join(key.encode() + b"\0" for key in keys)
    strs = b"".join(entries[key].encode() + b"\0" for key in keys)
    start = 7 * 4 + 16 * len(keys)
    id_table, str_table, offset = [], [], 0
    for key in keys:
        id_table += [len(key.encode()), start + offset]
        offset += len(key.encode()) + 1
    offset = 0
    for key in keys:
        str_table += [len(entries[key].encode()), start + len(ids) + offset]
        offset += len(entries[key].encode()) + 1
    header = struct.pack("Iiiiiii", 0x950412DE, 0, len(keys), 7 * 4, 7 * 4 + 8 * len(keys), 0, 0)
    path.write_bytes(header + struct.pack(f"{len(id_table)}i", *id_table) + struct.pack(f"{len(str_table)}i", *str_table) + ids + strs)


class TemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.messages = extract_messages.messages()

    def test_template_matches_the_source(self) -> None:
        self.assertEqual(extract_messages.main(["--check"]), 0, "run python3 tools/extract_messages.py")

    def test_template_covers_the_app(self) -> None:
        msgids = {msgid for msgid, _plural in self.messages}
        self.assertGreater(len(msgids), 400)
        for expected in ("Cancel", "Import passwords", "Very weak", "Found in {count:,} known breach. Replace it."):
            self.assertIn(expected, msgids)

    def test_non_literal_text_is_rejected(self) -> None:
        with self.assertRaises(extract_messages.ExtractError):
            extract_messages.render(self._extract("label = _(name)\n"))

    def test_plural_forms_use_the_same_fields(self) -> None:
        for msgid, plural in self.messages:
            if plural is not None:
                self.assertEqual(fields(msgid), fields(plural), msgid)

    def test_pseudo_locale_keeps_every_field(self) -> None:
        for msgid, plural in self.messages:
            for text in filter(None, (msgid, plural)):
                values = dict.fromkeys(fields(text), 1)
                self.assertEqual(fields(i18n.pseudo(text)), fields(text), text)
                i18n.pseudo(text).format(**values)

    def _extract(self, source: str):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "probe.py").write_text(source, encoding="utf-8")
            return extract_messages.messages(("probe.py",), Path(directory))


class SourceTests(unittest.TestCase):
    def trees(self):
        for name in extract_messages.SOURCES:
            source = (ROOT / name).read_text(encoding="utf-8")
            yield name, source, ast.parse(source)

    @staticmethod
    def _messages_in(node) -> list[str] | None:
        if isinstance(node, ast.IfExp):
            body, orelse = SourceTests._messages_in(node.body), SourceTests._messages_in(node.orelse)
            return body + orelse if body is not None and orelse is not None else None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("_", "ngettext"):
            count = 1 if node.func.id == "_" else 2
            return [arg.value for arg in node.args[:count] if isinstance(arg, ast.Constant)]
        return None

    def test_format_calls_fill_every_field(self) -> None:
        problems, formatted = [], set()
        for name, _source, tree in self.trees():
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"):
                    continue
                messages = self._messages_in(node.func.value)
                if messages is None:
                    continue
                given = {keyword.arg for keyword in node.keywords}
                for message in messages:
                    formatted.add(message)
                    if node.args or given != fields(message):
                        problems.append(f"{name}:{node.lineno} {message!r} gets {sorted(given)}")
        unformatted = sorted(
            msgid
            for msgid, _plural in extract_messages.messages()
            if fields(msgid) and msgid not in formatted
        )
        self.assertEqual(problems, [])
        self.assertEqual(unformatted, [])

    def test_ui_text_is_marked_for_translation(self) -> None:
        unmarked = []

        def shown_literal(node) -> bool:
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return bool(re.search(r"[A-Za-z]", node.value)) and node.value not in UNTRANSLATED_UI_TEXT
            if isinstance(node, ast.JoinedStr):
                return any(isinstance(v, ast.Constant) and re.search(r"[A-Za-z]", v.value) for v in node.values)
            if isinstance(node, ast.IfExp):
                return shown_literal(node.body) or shown_literal(node.orelse)
            if isinstance(node, ast.BinOp):
                return shown_literal(node.left) or shown_literal(node.right)
            return False

        for name, source, tree in self.trees():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                method = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                shown = [keyword.value for keyword in node.keywords if keyword.arg in UI_KEYWORDS]
                if method in UI_METHODS and len(node.args) > UI_METHODS[method]:
                    shown.append(node.args[UI_METHODS[method]])
                elif method == "append" and len(node.args) == 2:
                    shown.append(node.args[1])
                unmarked += [
                    f"{name}:{arg.lineno} {ast.get_source_segment(source, arg)}" for arg in shown if shown_literal(arg)
                ]
        self.assertEqual(unmarked, [])


class LookupTests(unittest.TestCase):
    def test_installed_catalog_is_used_with_plural_rules(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        mo = Path(directory.name) / "probe.mo"
        write_mo(
            mo,
            {
                "Cancel": "Annuler",
                "Exported {saved} entry to {name}.\0Exported {saved} entries to {name}.":
                    "{saved} entrée exportée vers {name}.\0{saved} entrées exportées vers {name}.",
            },
            "nplurals=2; plural=(n > 1);",
        )
        with mo.open("rb") as handle:
            catalog = gettext.GNUTranslations(handle)
        with patch.object(i18n, "_translation", catalog), patch.object(i18n, "_pseudo", False):
            self.assertEqual(i18n._("Cancel"), "Annuler")
            self.assertEqual(i18n._("Not translated yet"), "Not translated yet")
            singular, plural = "Exported {saved} entry to {name}.", "Exported {saved} entries to {name}."
            self.assertEqual(i18n.ngettext(singular, plural, 1).format(saved=1, name="a"), "1 entrée exportée vers a.")
            self.assertEqual(i18n.ngettext(singular, plural, 3).format(saved=3, name="a"), "3 entrées exportées vers a.")

    def test_english_is_the_fallback(self) -> None:
        with patch.object(i18n, "_pseudo", False):
            self.assertEqual(i18n._("Cancel"), "Cancel")
            self.assertEqual(i18n.ngettext("{n} entry", "{n} entries", 1), "{n} entry")
            self.assertEqual(i18n.ngettext("{n} entry", "{n} entries", 2), "{n} entries")


class PseudoLocaleTests(unittest.TestCase):
    def test_pseudo_text_is_marked_longer_and_keeps_fields(self) -> None:
        text = i18n.pseudo("Imported {added} new entries ({splits:,} renamed) {{literal}}.")
        self.assertTrue(text.startswith(i18n.PSEUDO_START))
        self.assertTrue(text.endswith(i18n.PSEUDO_END))
        self.assertIn("{added}", text)
        self.assertIn("{splits:,}", text)
        formatted = text.format(added=2, splits=1000)
        self.assertIn(" 2 ", formatted)
        self.assertIn("1,000", formatted)
        self.assertEqual((formatted.count("{"), formatted.count("}")), (1, 1))
        self.assertNotIn("Imported", text)
        self.assertGreater(len(text), len("Imported {added} new entries ({splits:,} renamed) {{literal}}.") * 1.3)

    @unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
    def test_every_visible_string_goes_through_translation(self) -> None:
        environment = {**os.environ, i18n.PSEUDO_LOCALE_ENV: "1"}
        result = subprocess.run(
            [sys.executable, str(ROOT / "tests" / "pseudo_locale_walk.py")],
            capture_output=True,
            text=True,
            env=environment,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])


if __name__ == "__main__":
    unittest.main()
