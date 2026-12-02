# Store packages and listings

Nothing here has been submitted. The packages and texts are ready for the
project owner to upload from their own developer accounts; each store then
runs its own review.

| Store | Package | Listing text |
| --- | --- | --- |
| Chrome Web Store (also Brave, Edge) | `dist/extensions/store/local-password-chromium-VERSION.zip` | `extensions/store/listing/` |
| Firefox Add-ons (AMO) | `dist/extensions/store/local-password-firefox-VERSION.zip` | `extensions/store/listing/` |
| Google Play | the signed release AAB from `docs/BUILDING.md` | `android/fastlane/metadata/android/` |

Build the extension packages with `python3 extensions/build.py`. The same
sources always produce byte-identical ZIPs. `tests/test_store_packages.py`
checks their contents and the store length limits for every listing text.

Listings are in English and Spanish. The apps and the extension are English
only for now, and the Spanish texts say so.

## Browser extension

The name and summary come from `extensions/_locales/` (`extName`,
`extDescription`), so each store shows them in the browser's language. Use
`listing/<language>/description.txt` as the long description.

The store assigns a new extension ID. Register that ID for the native host
with `extensions/register_host.py`, as in `extensions/README.md`; the Firefox
ID stays `browser@localpassword.app`.

### Chrome Web Store privacy tab

- **Single purpose:** fill a login that the user approves in the Local Password
  desktop app into the current page.
- **activeTab:** reads the address of the current tab only when the user clicks
  the toolbar button, to match logins saved for that exact HTTPS origin.
- **scripting:** writes the approved username and password into the current
  page after the user approves them. It does not submit the form.
- **nativeMessaging:** talks to the Local Password desktop app on the same
  computer, which holds the encrypted vault and asks the user to approve.
- **Remote code:** No. All code ships in the package; there is no `eval`,
  remote script or network request.
- **Data usage:** collects none of the listed data types. The approved login
  is written into the page the user chose and is not stored or sent anywhere
  else.
- **Privacy policy:** https://github.com/Rj268/local-password/blob/main/PRIVACY.md
- **Category:** Tools. **Support:** https://github.com/Rj268/local-password/issues

### Firefox Add-ons

- The manifest declares `data_collection_permissions: none`.
- **Source code:** the ZIP is the source. Nothing is bundled, minified or
  generated except `manifest.json`, which `extensions/build.py` writes.
- **Categories:** Privacy & Security.
- **Contributions URL:** https://github.com/sponsors/Rj268, once GitHub has
  approved the Sponsors profile. AMO accepts GitHub Sponsors there.
- **Platforms:** desktop Firefox only. The extension needs the desktop app,
  which does not run on Android. The package needs Firefox 140 or later
  because of `data_collection_permissions`.
- `npx addons-linter dist/extensions/store/local-password-firefox-VERSION.zip`
  reports no errors and one warning, which is about Firefox for Android
  (`KEY_FIREFOX_ANDROID_UNSUPPORTED_BY_MIN_VERSION`). Leaving Android unticked
  on upload is the answer to it.

### Screenshots

`extensions/store/screenshots/` holds three 1280 × 800 screenshots for both
stores: the popup on a sign-in page, the desktop app asking which login to
fill, and the filled form, not submitted. They come from a real fill in
Chrome 157 on Linux with the desktop app, on a demo page served from this
computer (`accounts.example.test`) and a vault with synthetic entries only.
The same fill was run in Firefox 161 with the store package loaded as a
temporary add-on. Brave has not been tried.

## Google Play

`android/fastlane/metadata/android/` uses the fastlane `supply` layout, which
F-Droid also reads. It contains the title, short and full descriptions for
`en-US` and `es-419`, the 512 × 512 icon, a 1024 × 500 feature graphic for
each language, and four 1080 × 1920 phone screenshots in `en-US` (Play shows
them for Spanish too). Add `changelogs/VERSION_CODE.txt` (500 characters at
most) for each release.

The app blocks screenshots (`FLAG_SECURE`). The phone screenshots come from a
local debug build with that line commented out, never committed, run with a
vault of synthetic entries and the screen set to 1080 × 1920 so it stays
within Play's 2:1 limit. To redo the feature graphic after a text change:

```bash
google-chrome --headless=new --hide-scrollbars --window-size=1024,500 \
  --screenshot=featureGraphic.png "file://$PWD/tools/feature_graphic.html?lang=en"
```

Use `?lang=es` for `es-419`. Save the result as a 24-bit PNG without alpha;
`tests/test_store_packages.py` checks the sizes and format of every store
image.

### Data safety answers

- **Data collected:** none. **Data shared:** none. Vault contents stay on the
  device unless the user moves the encrypted file: by backup, Wi-Fi transfer
  to their own device, or a sync folder they choose. None of these go to the
  developer.
- **Internet permission:** used only for Wi-Fi transfer between the user's
  own devices.
- **Autofill:** Android passes form details to the app on the device; the chosen
  login goes only to that form.
- **Ads:** none. **Account required:** no, so reviewers need no login details.
- **In-app purchases:** none. The app and this listing have no donation
  link, because Play's payments policy allows outside payment links only in
  narrow cases. Donations are asked for on the website and in the README; see
  `docs/SUSTAINABILITY.md`.

### Still needed before submission

- A support email address that someone reads. Play and the Chrome Web Store
  both show one on the listing; the GitHub no-reply address used for the
  Debian package cannot receive mail.
- Check Play's current target API level (the app targets 36) and the
  closed-testing rule for new personal developer accounts.
- The content rating questionnaire (no user-generated content, ads or
  purchases).
