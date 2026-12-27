# Project website

A static page in English (`index.html`) and Spanish (`es/index.html`), with no
cookies, analytics, web fonts or third-party content. Its only script is
`copy.js`, which shows the Copy buttons next to the Bitcoin and Lightning
addresses; without it the buttons stay hidden and the addresses can still be
selected. The other `<script>` is a JSON-LD data block that browsers never run.
The pages' policy allows scripts from the site itself only (`script-src 'self'`).

cPanel Git Version Control publishes this folder to https://localpassword.org/:
`.cpanel.yml` copies it into the server's `public_html` with rsync, without this
README and without `--delete`. CLAUDE.md, "Deploy", has the steps.

Netlify is the staging copy (`netlify.toml` at the repository root): each pull
request gets its own preview address, and `main` is published to
https://localpassword268.netlify.app/. Staging sends `X-Robots-Tag: noindex` and
the same security headers as production, so it never appears in search results.

The server's own `.htaccess`, `php.ini`, `.user.ini`, `cgi-bin` and `.well-known`
are never overwritten, so `.htaccess` (HTTPS and www redirects, security headers,
caching, the 404 page) and `.well-known/security.txt` here are not deployed.
Instead, the server's checkout of this repository holds them, and they are
copied in by hand. `.htaccess` is one block, from `# BEGIN Local Password` to
`# END Local Password`, appended below cPanel's own sections. After a change,
merge and `git push cpanel main` first, then replace the block:

    ssh localpassword "cd ~/public_html && cp .htaccess ~/htaccess.backup && sed -i '/^# BEGIN Local Password/,/^# END Local Password/d' .htaccess && echo >> .htaccess && cat ~/repositories/localpassword.org/site/.htaccess >> .htaccess"

If the site then answers 500, put the backup back with
`ssh localpassword "cp ~/htaccess.backup ~/public_html/.htaccess"`.
`security.txt` is copied with
`ssh localpassword "cp ~/repositories/localpassword.org/site/.well-known/security.txt ~/public_html/.well-known/"`. Renew it once a year: set its
`Expires` about a year ahead. On the 1st of each month the **security.txt
reminder** workflow opens an issue assigned to the maintainer, so GitHub emails
them, once 45 days or fewer are left; the website tests fail 30 days before.
It expires a year after it was written, and `tests/test_site.py` fails once it
has, as a reminder to renew it.

To move to another address, change `SITE_URL` in `tests/test_site.py`, the
canonical, `og:` and JSON-LD addresses in both pages, `sitemap.xml`, `robots.txt`,
`.htaccess`, `.well-known/security.txt`, `WEBSITE_URL` in `page_settings.py`,
`website_address` in both Android `strings.xml` files, `homepage_url` in
`extensions/build.py`, the README and `docs/STORE_LISTINGS.md`.

`shots/` holds the pictures on the page, as WebP with a JPEG fallback, all from
real screens with sample entries only. Make them again when those screens change:

- `desktop-vault` (1800 × 1125) and `desktop-create` (1600 × 1000): the desktop
  pictures made for the Microsoft Store, English and Spanish.
- `iphone-login` and `iphone-vault` (640 × 1391): pictures 2 and 1 from the
  **iPhone store screenshots** workflow, English and Spanish.
- `android-vault` (540 × 960): phone screenshot 1 under
  `android/fastlane/metadata/android/`, English and Spanish.
- `browser-fill-approval` (1280 × 800, English only):
  `extensions/store/screenshots/2-choose-login-in-desktop-app.png`.

Each picture opens at full size over the page, and closing it goes back to the
picture (`:target` in `style.css`, no script).

The colors follow the apps: `--strip` is the deep green of the desktop app's side
strip, used for the header, the hero, the Download strip and the footer.

The server lets browsers keep `style.css` for a day, so both pages load it as
`style.css?v=2`. Raise that number in both pages whenever the pages and the styles
change together; otherwise returning visitors see the new page with the old styles.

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
