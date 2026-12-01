# Project website

A static page in English (`index.html`) and Spanish (`es/index.html`), with no
scripts, cookies, analytics, web fonts or third-party content. It has not been
deployed. Any static host works; keep the folder layout so the relative links
hold.

Preview it with `python3 -m http.server 8000 --bind 127.0.0.1 --directory site`
and open http://127.0.0.1:8000/. `tests/test_site.py` checks that both pages
load only files from this folder and keep the same sections.

Update the release number and the "Next release" tags when a release ships.
