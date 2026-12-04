"""The Spanish translation is complete, keeps every placeholder and is compiled."""

from __future__ import annotations

import gettext
import re
import string
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import i18n

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import compile_messages  # noqa: E402
import extract_messages  # noqa: E402

SPANISH = ROOT / "po" / "es.po"


def fields(text: str) -> list[str]:
    return sorted(name for _literal, name, _spec, _conversion in string.Formatter().parse(text) if name is not None)


def markup(text: str) -> list[str]:
    return sorted(re.findall(r"</?\w+[^>]*>", text))


class SpanishCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = compile_messages.read_po(SPANISH)

    def test_every_message_is_translated(self) -> None:
        missing = []
        for msgid, plural in extract_messages.messages():
            key = msgid if plural is None else f"{msgid}\0{plural}"
            if not self.catalog.get(key):
                missing.append(msgid)
        self.assertEqual(missing, [], "translate these in po/es.po")

    def test_no_stale_messages(self) -> None:
        current = {msgid if plural is None else f"{msgid}\0{plural}" for msgid, plural in extract_messages.messages()}
        stale = sorted(set(self.catalog) - current - {""})
        self.assertEqual(stale, [], "remove these from po/es.po")

    def test_placeholders_and_markup_match(self) -> None:
        for key, value in self.catalog.items():
            if not key:
                continue
            sources = key.split("\0")
            for form in value.split("\0"):
                with self.subTest(msgid=sources[0], translation=form):
                    # A plural form may drop {count} only when the English singular does.
                    self.assertIn(fields(form), [fields(source) for source in sources])
                    self.assertEqual(markup(form), markup(sources[0]))

    def test_header_declares_two_plural_forms(self) -> None:
        self.assertIn("Plural-Forms: nplurals=2; plural=(n != 1);", self.catalog[""])
        self.assertIn("charset=UTF-8", self.catalog[""])

    def test_compiled_catalog_is_current(self) -> None:
        self.assertEqual(compile_messages.main(["--check"]), 0, "run python3 tools/compile_messages.py")

    def test_app_shows_spanish(self) -> None:
        translation = gettext.translation(i18n.DOMAIN, localedir=str(i18n.LOCALE_DIR), languages=["es_MX", "es"])
        self.assertEqual(translation.gettext("Vault"), "Bóveda")
        self.assertEqual(translation.ngettext("{count} login", "{count} logins", 1), "{count} inicio de sesión")
        self.assertEqual(translation.ngettext("{count} login", "{count} logins", 3), "{count} inicios de sesión")


class CompileMessagesTests(unittest.TestCase):
    def test_round_trip_through_gettext(self) -> None:
        import io

        messages = {
            "": "Content-Type: text/plain; charset=UTF-8\nPlural-Forms: nplurals=2; plural=(n != 1);\n",
            "Lock": "Bloquear",
            "{n} day\0{n} days": "{n} día\0{n} días",
        }
        catalog = gettext.GNUTranslations(io.BytesIO(compile_messages.mo_bytes(messages)))
        self.assertEqual(catalog.gettext("Lock"), "Bloquear")
        self.assertEqual(catalog.ngettext("{n} day", "{n} days", 2), "{n} días")
        self.assertEqual(catalog.gettext("Unlock"), "Unlock")

    def test_fuzzy_and_empty_entries_are_skipped(self) -> None:
        import tempfile

        po = (
            'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
            '#, fuzzy\nmsgid "Lock"\nmsgstr "Bloquear"\n\n'
            'msgid "Unlock"\nmsgstr ""\n\n'
            'msgid "Settings"\nmsgstr ""\n"Ajus"\n"tes"\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "xx.po"
            path.write_text(po, encoding="utf-8")
            catalog = compile_messages.read_po(path)
        self.assertNotIn("Lock", catalog)
        self.assertNotIn("Unlock", catalog)
        self.assertEqual(catalog["Settings"], "Ajustes")


class SystemLanguageTests(unittest.TestCase):
    def test_locale_variable_wins(self) -> None:
        with patch.dict("os.environ", {"LANG": "es_ES.UTF-8"}, clear=True):
            self.assertIsNone(i18n.system_languages())

    def test_macos_setting_is_used_without_variables(self) -> None:
        result = type("Result", (), {"stdout": "es_ES\n"})()
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(i18n.sys, "platform", "darwin"),
            patch.object(i18n.subprocess, "run", return_value=result),
        ):
            self.assertEqual(i18n.system_languages(), ["es_ES", "es"])

    def test_unreadable_setting_falls_back(self) -> None:
        result = type("Result", (), {"stdout": "not a locale!"})()
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(i18n.sys, "platform", "darwin"),
            patch.object(i18n.subprocess, "run", return_value=result),
        ):
            self.assertIsNone(i18n.system_languages())

    def test_other_platforms_leave_it_to_gettext(self) -> None:
        with patch.dict("os.environ", {}, clear=True), patch.object(i18n.sys, "platform", "linux"):
            self.assertIsNone(i18n.system_languages())


if __name__ == "__main__":
    unittest.main()
