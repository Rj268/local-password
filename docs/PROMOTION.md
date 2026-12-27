# Getting found

Local Password has no advertising budget. People find it through search, app
stores, directories and posts. Everything here is free. Keep every claim true:
the project is young, has not had an independent security audit, and the
Windows ZIP is not code-signed. Say so where it matters; people who care about
password managers check.

"Local Password" is also an everyday phrase: most searches for it are about
Windows local-account passwords. The site will not rank for its own name for a
while. Longer searches ("offline password manager", "password manager without
cloud", "open source password manager no account") and the store listings
bring the first visitors.

## Search engines

### Google Search Console

1. Open <https://search.google.com/search-console> and sign in with the
   project's Google account.
2. **Add property → Domain**, enter `localpassword.org`.
3. Google shows a TXT record (`google-site-verification=...`). Add it where the
   domain's DNS is managed: cPanel → **Zone Editor** → `localpassword.org` →
   **Add Record → TXT**, name `localpassword.org.`, value as shown. If the
   domain's name servers are at the registrar instead, add it there.
4. Back in Search Console, **Verify**. DNS can take up to a day.
5. **Sitemaps** → submit `https://localpassword.org/sitemap.xml`.
6. **URL inspection** → `https://localpassword.org/` → **Request indexing**;
   repeat for `https://localpassword.org/es/`.

If the DNS record is not possible, use a **URL prefix** property for
`https://localpassword.org/` with the **HTML tag** method instead: the tag goes
into both pages' `<head>` (it is public, like everything on the page) and has
to stay there.

### Bing Webmaster Tools

1. Open <https://www.bing.com/webmasters> and sign in.
2. **Import from Google Search Console**. This copies the verified site and its
   sitemap. Bing's index also feeds DuckDuckGo and other engines.

Check both once a week for the first month: **Pages** shows what is indexed,
**Performance** shows the searches that find the site.

## GitHub

GitHub search and topic pages send people to repositories. On the repository
page, click the gear next to **About** and add these topics:

`password-manager` `password-generator` `offline-first` `local-first`
`privacy` `encryption` `open-source` `browser-extension` `android`
`autofill` `gtk` `windows` `macos` `linux`

## Directories

### AlternativeTo

<https://alternativeto.net> lists apps as alternatives to well-known ones, and
ranks well in search. Create an account, then **Add application**:

- **Name:** Local Password
- **Website:** https://localpassword.org
- **Platforms:** Windows, Mac, Linux, Android, iPhone, Chrome, Firefox
- **License:** Free, Open Source (MIT)
- **Categories / tags:** Password Manager, Security, Privacy, Offline
- **Alternative to:** KeePassXC, Bitwarden, 1Password, LastPass
- **Short description:**
  > A free, open-source password manager that keeps your logins in an
  > encrypted vault on your own devices, with no account and no cloud.
- **Description:** the English Microsoft Store description in
  [STORE_LISTINGS.md](STORE_LISTINGS.md#description-english) fits.

### Lists on GitHub

Curated "awesome" lists of privacy and open-source software accept additions
by pull request. Read each list's contributing rules first: many require a
project to be a few months old or to have some users, and they reject
self-additions that ignore their format. Add one line in their format, under
password managers, linking the repository.

### Later, when the project is older

- **Privacy Guides** recommends only tools with a track record and usually an
  audit. Not yet.
- **F-Droid** is where many privacy-minded Android users look. Inclusion needs
  a build from source with no proprietary libraries; check the Android app
  against the F-Droid inclusion policy as a separate task.
- **Product Hunt** works best with a prepared launch day (gallery images, a
  first comment, being around to answer). Plan it for a release.

## Posts

Write as the developer, plainly. Answer every comment, including critical
ones, and do not argue. Never ask people to upvote: Hacker News, Reddit and
Product Hunt all penalize vote requests and vote rings, and it can get the site
banned.

### Hacker News (Show HN)

<https://news.ycombinator.com/submit>. Weekday mornings US time get more
readers. Link the website.

- **Title:** `Show HN: Local Password – open-source password manager with no account or cloud`
- **Text:**

> I built Local Password because I wanted a password manager where the vault
> is a file on my own devices and nothing depends on a company's server.
>
> It runs on Windows, macOS, Linux, Android and iPhone. The vault is encrypted
> with scrypt and AES-256-GCM. Browser fill works in Chrome, Edge, Brave and
> Firefox through an extension, and each fill is approved in the desktop app.
> Devices sync through a folder you choose (any sync tool, or a USB stick), or
> by a direct Wi-Fi transfer protected by a pairing code.
>
> What it is not: it has not had an independent security audit yet, and the
> Windows download is not code-signed, so SmartScreen warns. The security
> model and its limits are on the site.
>
> MIT licensed. I would like feedback, especially on the security model.

### Reddit

Each community has its own rules on self-promotion, and several ban it or
allow it only on set days. Read the sidebar rules before posting, and post in
one or two places, not many at once. Communities that fit the project's topic
include r/opensource and r/PasswordManagers. Reuse the Show HN text, with a
title such as "I made an open-source password manager that never touches the
cloud".
