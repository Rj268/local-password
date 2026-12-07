# Project website

A static page in English (`index.html`) and Spanish (`es/index.html`), with no
scripts, cookies, analytics, web fonts or third-party content. The only
`<script>` is a JSON-LD data block that browsers never run.

The site is not published from this repository: upload this folder, without
this README, to the web root of https://localpassword.org/. To move to another
address, change `SITE_URL` in `tests/test_site.py`, the canonical, `og:` and
JSON-LD addresses in both pages, `sitemap.xml`, `robots.txt`, `WEBSITE_URL` in
`page_settings.py`, `website_address` in both Android `strings.xml` files,
`homepage_url` in `extensions/build.py`, the README and `docs/STORE_LISTINGS.md`.

`shots/` holds the screenshots in the hero, as WebP with a JPEG fallback. They
come from real screens with sample entries only:
`extensions/store/screenshots/2-choose-login-in-desktop-app.png` and the Android
phone screenshots 1 and 4 under `android/fastlane/metadata/android/` (English
and Spanish), scaled to 540 × 960. Make them again when those screens change.

The logo is the official app artwork, `packaging/branding/app-icon.png`.
`python3 tools/make_site_icons.py` makes every size the site uses from it:
`logo.webp` and `logo.png` (app icons and the old hero), `logo-64.png` (header and footer),
`favicon.ico`, `favicon-32.png`, `apple-touch-icon.png` and `icon-192.png`
(with `logo.png`, the icons in `site.webmanifest` and `es/site.webmanifest`).
`icon.svg` is an older hand-drawn copy that nothing uses any more, and `logo.webp`
was the hero image before the screenshots.

`og.png` and `es/og.png` are the 1200 × 630 link-preview images, rendered from
`tools/feature_graphic.html?size=share` (add `&lang=es` for Spanish).

Preview it with `python3 -m http.server 8000 --bind 127.0.0.1 --directory site`
and open http://127.0.0.1:8000/. `tests/test_site.py` checks that both pages
load only files from this folder and keep the same sections.

Update the release number, the direct download links and the JSON-LD
`softwareVersion` when a release ships; the test checks they agree with the
README.
