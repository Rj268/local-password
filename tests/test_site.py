"""The static project website: self-contained, matching in both languages."""

from __future__ import annotations

import json
import re
import struct
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
PAGES = {"en": SITE / "index.html", "es": SITE / "es/index.html"}
# The address the pages name for themselves; site/README.md lists where else to change it.
SITE_URL = "https://localpassword.org/"
# A Bitcoin address as wallets write it: bech32 (bc1...) or base58 (1... or 3...).
BITCOIN_ADDRESS = r"bc1[02-9ac-hj-np-z]{11,71}|[13][1-9A-HJ-NP-Za-km-z]{25,34}"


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

    def meta(self, key: str) -> str:
        values = [m["content"] for m in self.all("meta") if key in (m.get("property"), m.get("name"))]
        assert len(values) == 1, key
        return values[0]

    def ids(self) -> set[str]:
        return {attrs["id"] for _, attrs in self.tags if "id" in attrs}

    def local_target(self, reference: str) -> Path:
        if reference.startswith(SITE_URL):
            path = (SITE / urlsplit(reference[len(SITE_URL):]).path).resolve()
            return path / "index.html" if reference.endswith("/") or path.is_dir() else path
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
                self.assertEqual(alternates, {**PAGES, "x-default": PAGES["en"]})

    def test_one_small_own_script_and_a_strict_content_security_policy(self) -> None:
        for lang, page in self.pages.items():
            with self.subTest(lang=lang):
                # The JSON-LD data block, which browsers never run, and copy.js for the Copy buttons.
                scripts = page.all("script")
                self.assertEqual(scripts[0], {"type": "application/ld+json"})
                self.assertEqual(len(scripts), 2)
                self.assertEqual(page.local_target(scripts[1]["src"]), SITE / "copy.js")
                self.assertIn("defer", scripts[1])
                self.assertEqual(page.all("iframe"), [])
                policies = [m["content"] for m in page.all("meta") if m.get("http-equiv") == "Content-Security-Policy"]
                self.assertEqual(len(policies), 1)
                self.assertIn("default-src 'none'", policies[0])
                self.assertIn("script-src 'self';", policies[0])
                self.assertNotIn("unsafe", policies[0])
                self.assertNotIn("http", policies[0])

    def test_every_loaded_resource_is_a_file_in_the_site_folder(self) -> None:
        for lang, page in self.pages.items():
            loaded = [a for a in page.all("link") if a.get("rel") not in {"canonical", "alternate"}]
            references = [a["src"] for a in page.all("img")] + [a["href"] for a in loaded]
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
                    if parts.scheme == "mailto":
                        self.assertEqual(href, "mailto:rj268.dev@proton.me")
                    elif parts.scheme:
                        self.assertEqual(parts.scheme, "https")
                    elif href.startswith("#"):
                        self.assertIn(href[1:], page.ids())
                    else:
                        self.assertTrue(page.local_target(href).is_file())

    def test_search_and_link_preview_metadata_point_at_the_published_pages(self) -> None:
        published = re.search(r"Published release: \*\*([\d.]+)\*\*", (ROOT / "README.md").read_text(encoding="utf-8"))[1]
        for lang, page in self.pages.items():
            with self.subTest(lang=lang):
                url = SITE_URL if lang == "en" else SITE_URL + "es/"
                canonical = [a["href"] for a in page.all("link") if a.get("rel") == "canonical"]
                self.assertEqual(canonical, [url])
                self.assertEqual(page.local_target(url), PAGES[lang].resolve())
                self.assertEqual(page.meta("og:url"), url)
                self.assertEqual(page.meta("og:description"), page.meta("description"))
                self.assertEqual(page.meta("twitter:card"), "summary_large_image")
                image = page.local_target(page.meta("og:image"))
                self.assertTrue(image.is_file())
                data = image.read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(struct.unpack(">II", data[16:24]), (1200, 630))
                self.assertLess(len(data), 300_000)
                ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', PAGES[lang].read_text(encoding="utf-8"), re.S)[1])
                self.assertEqual(ld["url"], url)
                self.assertEqual(ld["softwareVersion"], published)
                self.assertEqual(ld["description"], page.meta("description"))
                # Links to the project and its live store listings, and real screenshots.
                self.assertIn("https://github.com/Rj268/local-password", ld["sameAs"])
                source = PAGES[lang].read_text(encoding="utf-8")
                linked = {href.split("?")[0] for href in re.findall(r'href="(https://[^"]+)"', source)}
                for listing in ld["sameAs"][1:]:
                    self.assertIn(listing, linked, "a store in sameAs must also be linked on the page")
                for shot in ld["screenshot"]:
                    self.assertTrue((SITE / shot.removeprefix(SITE_URL)).is_file(), shot)

    def test_sitemap_and_robots_list_both_pages(self) -> None:
        sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"<loc>(.*?)</loc>", sitemap), [SITE_URL, SITE_URL + "es/"])
        self.assertIn(f"Sitemap: {SITE_URL}sitemap.xml", (SITE / "robots.txt").read_text(encoding="utf-8"))

    def test_the_apps_and_the_extension_point_at_the_published_site(self) -> None:
        settings = (ROOT / "page_settings.py").read_text(encoding="utf-8")
        self.assertIn(f'WEBSITE_URL = "{SITE_URL}"', settings)
        self.assertIn(f"'homepage_url': '{SITE_URL}'", (ROOT / "extensions/build.py").read_text(encoding="utf-8"))
        for folder, url in (("values", SITE_URL), ("values-es", SITE_URL + "es/")):
            strings = (ROOT / "android/app/src/main/res" / folder / "strings.xml").read_text(encoding="utf-8")
            with self.subTest(folder=folder):
                self.assertIn(f'<string name="website_address">{url}</string>', strings)

    def test_both_languages_have_the_same_sections_and_table(self) -> None:
        english, spanish = self.pages["en"], self.pages["es"]
        self.assertEqual(english.ids(), spanish.ids())
        self.assertTrue({"features", "compare", "security", "download", "support"} <= english.ids())
        for tag in ("tr", "th", "td", "li", "h3", "img", "meta", "link"):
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

    def test_other_places_that_name_the_newest_release_match_the_readme(self) -> None:
        published = re.search(r"Published release: \*\*([\d.]+)\*\*", (ROOT / "README.md").read_text(encoding="utf-8"))[1]
        security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
        commands = re.findall(r"refs/tags/v([\d.]+)|LocalPassword-([\d.]+)-android\.apk", security)
        self.assertEqual([tag or apk for tag, apk in commands], [published] * 2)
        form = (ROOT / ".github/ISSUE_TEMPLATE/bug.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'placeholder: "([\d.]+)"', form), [published])

    def test_download_buttons_name_files_of_the_published_release(self) -> None:
        published = re.search(r"Published release: \*\*([\d.]+)\*\*", (ROOT / "README.md").read_text(encoding="utf-8"))[1]
        prefix = f"https://github.com/Rj268/local-password/releases/download/v{published}/"
        expected = {
            "LocalPassword-windows.zip", "SHA256SUMS.txt", f"local-password_{published}_all.deb",
            f"LocalPassword-{published}-android.apk", f"LocalPassword-{published}-macos15-arm64.dmg",
            f"LocalPassword-{published}-macos15-x86_64.dmg", f"LocalPassword-{published}-macos12-x86_64.dmg",
            f"LocalPassword-{published}-x86_64.AppImage",
        }
        for lang, page in self.pages.items():
            with self.subTest(lang=lang):
                files = [a["href"] for a in page.all("a") if "/releases/download/" in a["href"]]
                self.assertTrue(all(href.startswith(prefix) for href in files), files)
                self.assertEqual({href[len(prefix):] for href in files}, expected)

    def test_links_that_open_a_new_tab_say_so_and_cannot_reach_back(self) -> None:
        for lang, page in self.pages.items():
            for anchor in page.all("a"):
                if anchor.get("target"):
                    with self.subTest(lang=lang, href=anchor["href"]):
                        self.assertEqual(anchor["target"], "_blank")
                        self.assertIn("noopener", anchor.get("rel", "").split())
            text = " ".join("".join(page.text).split())
            new_tabs = sum(1 for a in page.all("a") if a.get("target"))
            label = "(opens in a new tab)" if lang == "en" else "(se abre en una pestaña nueva)"
            self.assertEqual(text.count(label), new_tabs, lang)

    def test_both_extension_stores_are_linked(self) -> None:
        stores = ("https://chromewebstore.google.com/detail/local-password/dmadlnapjlnlelfkemhlpomgnifffjkl",
                  "https://addons.mozilla.org/firefox/addon/local-password/")
        for lang, page in self.pages.items():
            hrefs = [a["href"] for a in page.all("a")]
            for store in stores:
                with self.subTest(lang=lang, store=store):
                    self.assertTrue([h for h in hrefs if h.startswith(store)])

    def test_links_that_leave_the_site_open_a_new_tab(self) -> None:
        # Only app downloads stay in the same tab: they save a file and the page stays put.
        for lang, page in self.pages.items():
            for anchor in page.all("a"):
                href = anchor["href"]
                if href.startswith("http") and not ("/releases/download/" in href and not href.endswith(".txt")):
                    with self.subTest(lang=lang, href=href):
                        self.assertEqual(anchor.get("target"), "_blank")

    def test_each_screenshot_opens_over_the_page_with_a_way_back(self) -> None:
        for lang, page in self.pages.items():
            ids = {tag.get("id") for tag in page.all("div") + page.all("figure")}
            shots = [a for a in page.all("a") if a.get("class", "").split()[:1] in (["desk"], ["phone"])]
            self.assertEqual([a["href"] for a in shots],
                             ["#view-vault", "#view-login", "#view-create", "#view-fill", "#view-android", "#view-iphone"], lang)
            self.assertTrue({a["href"][1:] for a in shots} <= ids, lang)
            # Closing goes back to the picture it came from.
            closes = [a["href"] for a in page.all("a") if a.get("class") == "lb-close"]
            self.assertEqual(closes, ["#shots", "#shots", "#shot-create", "#shot-fill", "#shot-sync", "#shot-sync"], lang)
            self.assertTrue({href[1:] for href in closes} <= ids, lang)

    def test_donations_go_to_one_real_paypal_page_bitcoin_and_lightning_address(self) -> None:
        found = {}
        for lang, page in self.pages.items():
            with self.subTest(lang=lang):
                hrefs = [a["href"] for a in page.all("a")]
                paypal = [h for h in hrefs if re.match(r"^https://(www\.)?(paypal\.me|paypal\.com)/", h)]
                self.assertEqual(len(paypal), 1, paypal)
                # The addresses are shown to copy; there are no wallet-app links.
                self.assertFalse([h for h in hrefs if h.startswith(("bitcoin:", "lightning:"))])
                text = " ".join("".join(page.text).split())
                shown = [re.sub(r"<wbr>", "", code) for code in
                         re.findall(r'<p class="address"><code [^>]*>(.*?)</code>', PAGES[lang].read_text(encoding="utf-8"))]
                bitcoin = [code for code in shown if re.fullmatch(BITCOIN_ADDRESS, code)]
                lightning = [code for code in shown if re.fullmatch(r"[a-z0-9._-]+@walletofsatoshi\.com", code)]
                self.assertEqual(len(shown), 2, shown)
                # Each address has a Copy button, hidden until copy.js shows it.
                copies = [b for b in page.all("button") if "data-copy" in b]
                self.assertEqual(sorted(b["data-copy"] for b in copies), ["btc-address", "ln-address"])
                self.assertTrue(all("hidden" in b and b.get("type") == "button" and b.get("data-done") for b in copies))
                self.assertTrue({"btc-address", "ln-address"} <= page.ids())
                self.assertEqual(len(bitcoin), 1, bitcoin)
                self.assertEqual(len(lightning), 1, lightning)
                self.assertFalse([h for h in hrefs if "github.com/sponsors" in h])
                self.assertNotIn("PENDING", text)
                found[lang] = (paypal[0], bitcoin[0], lightning[0])
        self.assertEqual(found["en"], found["es"])

    def test_honest_limits_stay_on_the_page(self) -> None:
        required = {
            "en": ["Not yet", "Not available in France", "not code-signed", "There is no backdoor", "more than 180 days",
                   "no paid features", "Donors get the same app as everyone else"],
            "es": ["Todavía no", "No está disponible en Francia", "todavía no está firmada", "No hay puerta trasera", "más de 180 días",
                   "sin funciones de pago", "Quien dona recibe la misma app que todos"],
        }
        for lang, phrases in required.items():
            text = " ".join("".join(self.pages[lang].text).split())
            for phrase in phrases:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, text)



class HostingTests(unittest.TestCase):
    """The files that publish the site on cPanel: .cpanel.yml, .htaccess, 404.html, security.txt."""

    def test_cpanel_copies_only_the_site_folder_and_keeps_the_servers_files(self) -> None:
        deploy = (ROOT / ".cpanel.yml").read_text(encoding="utf-8")
        tasks = [line.strip()[2:] for line in deploy.splitlines() if line.strip().startswith("- ")]
        self.assertEqual(tasks[:2], ["export DEPLOYPATH=/home/rjsamuel/public_html/", "export SRC=site"])
        self.assertEqual(len(tasks), 5)
        # public_html keeps its own mode (the host's 750); rsync -a would copy site/'s onto it.
        self.assertEqual(tasks[2], "export ROOTMODE=$(/usr/bin/stat -c %a $DEPLOYPATH)")
        self.assertEqual(tasks[4], "/bin/chmod $ROOTMODE $DEPLOYPATH")
        rsync = tasks[3].split()
        # The server's checkout is group-writable; the published copies must not be.
        self.assertEqual(rsync[:3], ["/usr/bin/rsync", "-a", "--chmod=D755,F644"])
        self.assertEqual(rsync[-2:], ["$SRC/", "$DEPLOYPATH"])
        # Never --delete, and never the files cPanel and AutoSSL keep in the web root.
        self.assertFalse([flag for flag in rsync if flag.startswith("--delete")])
        for name in (".git", ".cpanel.yml", "README.md", ".htaccess", "php.ini", ".user.ini", "cgi-bin", ".well-known"):
            self.assertIn(f"--exclude={name}", rsync)

    def test_netlify_staging_publishes_the_site_unindexed_with_productions_headers(self) -> None:
        staging = (ROOT / "netlify.toml").read_text(encoding="utf-8")
        self.assertIn('publish = "site"', staging)
        self.assertIn('X-Robots-Tag = "noindex, nofollow"', staging)
        # Production leaves the folder's README out (see .cpanel.yml); staging hides it too.
        self.assertIn('from = "/README.md"\n  to = "/404.html"\n  status = 404\n  force = true', staging)
        htaccess = (SITE / ".htaccess").read_text(encoding="utf-8")
        for name in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options",
                     "Referrer-Policy", "Permissions-Policy"):
            with self.subTest(header=name):
                production = re.search(rf'Header always set {name} "(.*)"$', htaccess, re.M)
                self.assertIsNotNone(production)
                self.assertIn(f'{name} = "{production.group(1)}"', staging)

    def test_the_server_sends_the_pages_policy_and_framing_protection(self) -> None:
        htaccess = (SITE / ".htaccess").read_text(encoding="utf-8")
        page_policy = Page(SITE / "index.html")
        meta = [m["content"] for m in page_policy.all("meta") if m.get("http-equiv") == "Content-Security-Policy"]
        self.assertEqual(len(meta), 1)
        self.assertIn(f'Content-Security-Policy "{meta[0]}; frame-ancestors \'none\'"', htaccess)
        for line in ('X-Frame-Options "DENY"', 'X-Content-Type-Options "nosniff"', 'Referrer-Policy "no-referrer"',
                     "ErrorDocument 404 /404.html", "Options -Indexes", "RedirectMatch 404 /\\.git"):
            self.assertIn(line, htaccess)
        host = urlsplit(SITE_URL).netloc
        self.assertIn(f"RewriteRule ^ https://{host}%{{REQUEST_URI}} [L,R=301]", htaccess)
        self.assertIn(f"RewriteCond %{{HTTP_HOST}} !^{re.escape(host)}$ [NC]", htaccess)
        self.assertIn("RewriteCond %{REQUEST_URI} !^/\\.well-known/", htaccess)
        self.assertIn("RewriteCond %{ENV:REDIRECT_STATUS} ^$", htaccess)
        # HSTS for this host only: a subdomain without HTTPS must not break.
        self.assertIn('Header always set Strict-Transport-Security "max-age=31536000" "expr=%{HTTPS} == \'on\'"', htaccess)

    def test_the_404_page_works_at_any_depth(self) -> None:
        page = Page(SITE / "404.html")
        references = [a["href"] for a in page.all("link")] + [a["href"] for a in page.all("a")] + [a["src"] for a in page.all("img")]
        for reference in references:
            with self.subTest(reference=reference):
                self.assertTrue(reference.startswith("/"), reference)
                self.assertTrue((SITE / reference.lstrip("/").split("#")[0]).resolve().is_relative_to(SITE))
                target = SITE / reference.lstrip("/").split("#")[0]
                self.assertTrue((target / "index.html" if reference.split("#")[0].endswith("/") else target).is_file(), reference)
        self.assertIn("noindex", page.meta("robots"))

    def test_security_txt_is_valid_and_current(self) -> None:
        from datetime import datetime, timezone

        fields: dict[str, list[str]] = {}
        for line in (SITE / ".well-known/security.txt").read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition(": ")
            fields.setdefault(name, []).append(value)
        self.assertIn("mailto:rj268.dev@proton.me", fields["Contact"])
        self.assertEqual(fields["Canonical"], [f"{SITE_URL}.well-known/security.txt"])
        expires = datetime.fromisoformat(fields["Expires"][0].replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        # RFC 9116: always in the future, and less than a year ahead is recommended.
        # Fails 30 days early, so it is renewed before it lapses; the monthly
        # security-txt-reminder workflow opens an issue 45 days early.
        self.assertGreater(
            (expires - now).days, 30,
            f"security.txt expires on {expires:%Y-%m-%d}: set Expires about a year ahead",
        )
        self.assertLess((expires - now).days, 400)
        reminder = (ROOT / ".github/workflows/security-txt-reminder.yml").read_text(encoding="utf-8")
        self.assertIn("site/.well-known/security.txt", reminder)
        self.assertIn('-gt 45 ]', reminder)

if __name__ == "__main__":
    unittest.main()
