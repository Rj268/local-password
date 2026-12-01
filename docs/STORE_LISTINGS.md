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
- Only Chrome has had manual fill testing so far. Test the package in Firefox
  and Brave before submitting.

## Google Play

`android/fastlane/metadata/android/` uses the fastlane `supply` layout, which
F-Droid also reads. It contains the title, short and full descriptions for
`en-US` and `es-419`, and the 512 × 512 icon. Add
`changelogs/VERSION_CODE.txt` (500 characters at most) for each release.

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

### Still needed before submission

- A feature graphic (1024 × 500) and at least two phone screenshots. The app
  blocks screenshots (`FLAG_SECURE`), so capture them from a build made for that
  purpose, with synthetic entries only.
- Store screenshots for the extension, taken from a real sign-in with the
  desktop app.
- Check Play's current target API level (the app targets 36) and the
  closed-testing rule for new personal developer accounts.
- The content rating questionnaire (no user-generated content, ads or
  purchases).
