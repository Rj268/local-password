# Project website

A static page in English (`index.html`) and Spanish (`es/index.html`), with no
scripts, cookies, analytics, web fonts or third-party content. The only
`<script>` is a JSON-LD data block that browsers never run.

`.github/workflows/site.yml` publishes this folder to GitHub Pages at
https://rj268.github.io/local-password/ whenever it changes on `main`. It needs
**Settings → Pages → Source: GitHub Actions** in the repository. To move to a
custom domain later, change `SITE_URL` in `tests/test_site.py`, the canonical,
`og:` and JSON-LD addresses in both pages, `sitemap.xml`, `robots.txt`,
`WEBSITE_URL` in `page_settings.py`, `website_address` in both Android
`strings.xml` files and `homepage_url` in `extensions/build.py`.

`og.png` and `es/og.png` are the 1200 × 630 link-preview images, rendered from
`tools/feature_graphic.html?size=share` (add `&lang=es` for Spanish).

Preview it with `python3 -m http.server 8000 --bind 127.0.0.1 --directory site`
and open http://127.0.0.1:8000/. `tests/test_site.py` checks that both pages
load only files from this folder and keep the same sections.

Update the release number, the direct download links and the JSON-LD
`softwareVersion` when a release ships; the test checks they agree with the
README.
