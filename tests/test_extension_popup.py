"""The extension popup reads every message from its locale files and is labelled for screen readers."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "extensions"
HTML = (ROOT / "shared" / "popup.html").read_text(encoding="utf-8")
SCRIPT = (ROOT / "shared" / "popup.js").read_text(encoding="utf-8")


def _messages(language: str) -> dict[str, dict[str, str]]:
    return json.loads((ROOT / "_locales" / language / "messages.json").read_text(encoding="utf-8"))


class PopupTextTests(unittest.TestCase):
    def test_every_message_the_popup_uses_exists_in_each_language(self) -> None:
        used = set(re.findall(r'data-i18n="(\w+)"', HTML))
        used |= set(re.findall(r'\bt\("(\w+)"\)', SCRIPT))
        used |= set(re.findall(r':\s*"((?:error|popup)\w+)"', SCRIPT))
        self.assertGreater(len(used), 10)
        for language in ("en", "es"):
            with self.subTest(language=language):
                self.assertEqual(used - set(_messages(language)), set())

    def test_both_languages_have_the_same_messages(self) -> None:
        self.assertEqual(set(_messages("en")), set(_messages("es")))
        for key, entry in _messages("es").items():
            with self.subTest(key=key):
                self.assertTrue(entry["message"].strip())

    def test_the_script_has_no_english_of_its_own(self) -> None:
        literals = re.findall(r'"([^"\n]*)"', SCRIPT)
        prose = [text for text in literals if re.search(r"[A-Za-z]{2,} [A-Za-z]", text)]
        self.assertEqual(prose, [])

    def test_page_has_a_main_landmark_and_a_labelled_site(self) -> None:
        self.assertRegex(HTML, r"(?s)<main>.*</main>", "the popup content needs a main landmark")
        self.assertRegex(HTML, r'<p><span data-i18n="popupSite">[^<]+</span> <span id="site"></span></p>')
        self.assertIn('role="status"', HTML)


if __name__ == "__main__":
    unittest.main()
