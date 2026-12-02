"""The static project website: self-contained, matching in both languages."""

from __future__ import annotations

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
PAGES = {"en": SITE / "index.html", "es": SITE / "es/index.html"}


class Page(HTMLParser):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.text: list[str] = []
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, {name: value or "" for name, value in attrs}))

    def handle_data(self, data):
        self.text.append(data)

    def all(self, tag: str) -> list[dict[str, str]]:
        return [attrs for name, attrs in self.tags if name == tag]

    def ids(self) -> set[str]:
        return {attrs["id"] for _, attrs in self.tags if "id" in attrs}

    def local_target(self, reference: str) -> Path:
        path = (self.path.parent / urlsplit(reference).path).resolve()
        return path / "index.html" if reference.endswith("/") or path.is_dir() else path


class SiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pages = {lang: Page(path) for lang, path in PAGES.items()}

    def test_pages_declare_their_language_and_link_each_other(self) -> None:
        for lang, page in self.pages.items():
            with self.subTest(lang=lang):
                self.assertEqual(page.all("html")[0]["lang"], lang)
                alternates = {a["hreflang"]: page.local_target(a["href"]) for a in page.all("link") if a.get("rel") == "alternate"}
                self.assertEqual(alternates, {other: path for other, path in PAGES.items()})

    def test_no_scripts_and_a_strict_content_security_policy(self) -> None:
        for lang, page in self.pages.items():
            with self.subTest(lang=lang):
                self.assertEqual(page.all("script"), [])
                self.assertEqual(page.all("iframe"), [])
                policies = [m["content"] for m in page.all("meta") if m.get("http-equiv") == "Content-Security-Policy"]
                self.assertEqual(len(policies), 1)
                self.assertIn("default-src 'none'", policies[0])
                self.assertNotIn("http", policies[0])

    def test_every_loaded_resource_is_a_file_in_the_site_folder(self) -> None:
        for lang, page in self.pages.items():
            references = [a["src"] for a in page.all("img")] + [a["href"] for a in page.all("link")]
            for reference in references:
                with self.subTest(lang=lang, reference=reference):
                    self.assertFalse(urlsplit(reference).scheme, "must not load from another site")
                    target = page.local_target(reference)
                    self.assertTrue(target.is_file())
                    self.assertTrue(target.is_relative_to(SITE))
        for css in SITE.rglob("*.css"):
            self.assertNotRegex(css.read_text(encoding="utf-8"), r"url\(|@import")

    def test_links_resolve(self) -> None:
        for lang, page in self.pages.items():
            for anchor in page.all("a"):
                href = anchor["href"]
                with self.subTest(lang=lang, href=href):
                    parts = urlsplit(href)
                    if parts.scheme:
                        self.assertEqual(parts.scheme, "https")
                    elif href.startswith("#"):
                        self.assertIn(href[1:], page.ids())
                    else:
                        self.assertTrue(page.local_target(href).is_file())

    def test_both_languages_have_the_same_sections_and_table(self) -> None:
        english, spanish = self.pages["en"], self.pages["es"]
        self.assertEqual(english.ids(), spanish.ids())
        self.assertTrue({"features", "compare", "security", "download", "support"} <= english.ids())
        for tag in ("tr", "th", "td", "li", "h3", "img"):
            self.assertEqual(len(english.all(tag)), len(spanish.all(tag)), tag)

    def test_images_have_alt_text_and_table_headers_have_scope(self) -> None:
        for lang, page in self.pages.items():
            with self.subTest(lang=lang):
                self.assertTrue(all("alt" in image for image in page.all("img")))
                self.assertTrue(all(header.get("scope") in {"col", "row"} for header in page.all("th")))

    def test_release_number_matches_the_readme(self) -> None:
        published = re.search(r"Published release: \*\*([\d.]+)\*\*", (ROOT / "README.md").read_text(encoding="utf-8"))[1]
        for lang, page in self.pages.items():
            with self.subTest(lang=lang):
                self.assertEqual(set(re.findall(r"\b1\.\d+\.\d+\b", "".join(page.text))), {published})

    def test_honest_limits_stay_on_the_page(self) -> None:
        required = {
            "en": ["Not yet", "No iPhone app.", "not code-signed", "There is no backdoor", "more than 180 days",
                   "no paid features", "Sponsors get the same app as everyone else"],
            "es": ["Todavía no", "No hay app para iPhone.", "no están firmadas", "No hay puerta trasera", "más de 180 días",
                   "sin funciones de pago", "Quien patrocina recibe la misma app que todos"],
        }
        for lang, phrases in required.items():
            text = " ".join("".join(self.pages[lang].text).split())
            for phrase in phrases:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
