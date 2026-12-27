# Website codes

From 1.40.0 Local Password sets up and shows two-factor codes the way Authy
and Google Authenticator do: scan a site's QR code, or choose Local Password
where the phone or computer offers a list of code apps, and find every code in
one place. This page describes the rules all the apps share. Everything here
works offline.

Until 1.40.0 a code could be added only by pasting its key into **Edit**. The
codes themselves (RFC 6238, `totp.py`) and where the key is stored have not
changed: the entry's `totp` field holds a base32 key or the site's
`otpauth://totp/` link, at most 500 characters.

## What the user sees

- **Vault → Codes** lists every login that has a code: the code, and the
  seconds until it changes. Choosing one copies it. Archived logins are left
  out. Below the list is **Scan a QR code** on phones and **Add a code** on
  the computer.
- **Add code** appears after a QR code is scanned or a site's set-up link is
  opened. It shows the site, the account and the current code, and asks which
  login the code belongs to. **Save and copy code** saves it and copies the
  code, which the site asks for next.
- Local Password is offered for `otpauth://` links: in **Set Up Codes In** on
  iPhone and Mac, and in the list of apps on Android, Windows and Linux.
- On Android it is also in the Share menu for text, because some cameras and
  QR scanners show some of these links only as text. The link is looked for in
  the shared text; other text is refused with a message and not kept. Seen on
  a Samsung phone in December 2026: its camera offers the apps for a link
  whose account has no `@` or has it written as `%40`, and sends one with a
  plain `@` to the notes app.
- Google Authenticator's **Transfer accounts → Export accounts** QR codes can
  be scanned to bring in all its codes at once. Authy has no export.
- After a password with a code is filled by Android autofill or the browser
  extension, the code is copied, ready for the next page. It is cleared like
  a copied password. In the browser this needs the desktop app open: without it the
  browser's helper stops as soon as it has answered, so nothing could clear the
  code. The iPhone offers codes above the keyboard already.

## Reading a QR code or link

`website_codes.py`, `WebsiteCodes.kt` and `WebsiteCodes.swift` read the same
things, and `code_vectors.json` (made by `tools/make_code_vectors.py`) holds
the cases all three are tested with:

- `otpauth://totp/Issuer:account?secret=…&issuer=…`. The `issuer` option wins
  over the one in the label. Names are cut to fit and put on one line, because
  a QR code can hold any text.
- `otpauth://hotp/…` (counter-based) is refused with its own message.
- `otpauth-migration://offline?data=…`, Google Authenticator's export.
- A bare base32 key, typed or pasted.
- Anything else, such as a web address or a Wi-Fi or passkey QR code, is
  refused and never opened.

A link from another app is only ever *offered*: nothing is saved until the
user unlocks the vault and chooses **Save and copy code**.

### Google Authenticator's export

Google does not publish this layout. `data` is base64 of a protobuf message:

| Field | Meaning |
| --- | --- |
| 1, repeated | A code: 1 secret (bytes), 2 name, 3 issuer, 4 algorithm (1 SHA1, 2 SHA256, 3 SHA512, 4 MD5), 5 digits (1 six, 2 eight), 6 type (1 counter, 2 time), 7 counter |
| 2 | Version |
| 3, 4, 5 | How many QR codes, which one this is (from 0), and a number shared by all of them |

0 in fields 4 to 6 means the usual setting. Unknown fields are skipped.
Counter-based and MD5 codes, and keys under 80 bits, are left out and counted,
so the app can say how many. A big export is split over several QR codes: the
app asks for the rest before saving anything.

## Which login a code belongs to

The app suggests a login only when it is clearly the right one: the site's
name matches the login's name or a part of its web address, and the account
decides between several. A toss-up suggests nothing. The user can always
choose another login or a new one, and is told when a login already has a
code that would be replaced.

Codes brought in from Google Authenticator are not asked about one by one. One
joins a login only when the site matches, the user name is the same or
missing, and the login has no code yet. A code that is saved already is left
alone. Everything else becomes a new login, so no saved code is ever replaced.

## Logins with only a code

A login made by scanning a QR code needs no password: an authenticator app
does not have one either. So from 1.40.0:

- An entry may have an empty `password` when it has a `totp` that is not blank.
- A vault with such an entry is written with `"version": 4`, and a sync file
  with `"version": 3`. Without one the versions stay as they were, so the
  files still open in earlier releases.
- 1.36.0 to 1.39.0 refuse the higher version with "This vault was saved by a
  newer version of Local Password. Update this app to open it." and leave the
  file unchanged. So the first login with only a code asks the user's other
  devices to update; nothing is lost.
- Such a login is left out of password checks, browser fill and Android
  autofill, like one with only a passkey (`sign_in.py`, `SignIn.kt`,
  `SignIn.swift`).
- When an import meets the same name with a different code and neither has a
  password, both are kept.

## Privacy

The phone's camera is used only while the scanner is open, and only to look
for a QR code. No picture is saved or sent. The QR reader is part of the app
(ZXing on Android and the computer) or of iOS; none of them uses the network.
