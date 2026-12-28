# Code signing policy

Status: **Mac signed from 1.37.0; Windows not signed yet.** Windows
SmartScreen still warns when you open the Windows download. Check any download
with its checksum and signed build attestation
([SECURITY.md](../SECURITY.md#checking-a-download)).

- **macOS:** the release build signs the app with the project's Apple
  Developer ID and has Apple notarize it, from 1.37.0. Releases up to 1.36.0
  were not signed. See [Setting up Mac signing](#setting-up-mac-signing).
- **Windows:** not signed yet. The project applied to the
  [SignPath Foundation](https://signpath.org)'s free program in December 2026
  and was declined for now: the Foundation looks for projects that are already
  widely known (stars, contributors, articles, discussions). The project can
  reapply later. The other options and their costs are in
  [Supporting Local Password](SUSTAINABILITY.md#what-the-money-pays-for).

This page is the policy the project follows for every signed file. It is
linked from the footer of [localpassword.org](https://localpassword.org/).
When Windows signing starts, the release notes and the download page will say
who signs the Windows files.

## What gets signed

- Only files built by this repository's GitHub Actions workflows from a
  release tag on `main`, or from `main` itself when a maintainer starts a build
  by hand. Nothing built on a personal computer is signed. The workflows refuse
  a tag that is not on `main`; since a tag brings its own copy of the Mac
  workflows, [the settings below](#5-protect-the-release-tags) are what stops
  someone else's tag.
- Windows, once signing starts: `LocalPassword.exe` and the browser helper,
  `LocalPasswordBrowser.exe`, inside `LocalPassword-windows.zip`.
- macOS: the app bundle inside each DMG, then the DMG, notarized by Apple.
- Android is already signed with the project's release key; Google Play signs
  the copies it delivers with its own key
  ([SECURITY.md](../SECURITY.md#checking-a-download)).

Third-party programs are never signed with the project's certificate. The
bundled Python runtime and libraries keep their own signatures, where they
have any.

## Setting up Mac signing

Release builds of the Mac app (tags and manual runs of **Build macOS DMGs** and
**Build Intel Mac Monterey DMG**) sign the app with the Developer ID
certificate, then sign the disk image and send it to Apple to be notarized.
Pull requests never sign. Only the account holder of the Apple Developer
account can do the steps below. **Never paste a certificate, password or key
into an issue, a pull request, a chat or a file in the repository.** They go
only into the GitHub environment.

### 1. The Team ID

Find it at [developer.apple.com/account](https://developer.apple.com/account)
under **Membership details**: 10 capital letters and digits. It is public (it
is printed inside every app you sign), so it is kept in the repository, in
`packaging/macos/apple-team-id.txt`. The Safari extension and the app share a
folder named after it.

### 2. The Developer ID Application certificate

1. On your Mac, open **Xcode → Settings → Accounts**, select your Apple
   account, then **Manage Certificates…**. Click **+** and choose
   **Developer ID Application**. (Or create it at
   [Certificates, Identifiers & Profiles](https://developer.apple.com/account/resources/certificates/list)
   with a certificate signing request from **Keychain Access**.)
2. Open **Keychain Access**, find **Developer ID Application: (your name)**
   under **My Certificates**, right-click it and choose **Export**. Save it as
   a `.p12` file and choose a strong password.
3. In Terminal, copy the file as text: `base64 -i DeveloperID.p12 | pbcopy`

### 3. The App Store Connect API key, for notarizing

1. In [App Store Connect](https://appstoreconnect.apple.com/access/integrations/api),
   open **Users and Access → Integrations → App Store Connect API → Team
   Keys** and generate a key with the **Developer** role.
2. Download the `.p8` file. Apple lets you download it only once.
3. Note the **Key ID** next to the key and the **Issuer ID** above the list.

### 4. Put them in a GitHub environment

In the repository, open **Settings → Environments → New environment**, name it
`macos-release`, set **Deployment branches and tags** to **Selected branches
and tags**, and add the branch `main` and the tag pattern `v*`. Tick **Required
reviewers**, add yourself and save: a run then waits for your approval on its
page before it can read the secrets. Approve only a tag you pushed. (Leave
**Prevent self-review** off if you are the only maintainer.) Then add these
environment secrets:

| Secret | Value |
| --- | --- |
| `MACOS_CERTIFICATE` | the text `base64 -i DeveloperID.p12` printed |
| `MACOS_CERTIFICATE_PASSWORD` | the password you chose when exporting |
| `NOTARY_KEY` | the whole text of the `.p8` file, including the `BEGIN` and `END` lines |
| `NOTARY_KEY_ID` | the Key ID |
| `NOTARY_ISSUER_ID` | the Issuer ID |

Then delete the `.p12` and `.p8` files from your Downloads, or keep them only
in an encrypted backup.

### 5. Protect the release tags

Pushing a `v*` tag starts the builds that sign. Make sure only you can do that:
open **Settings → Rules → Rulesets → New ruleset → New tag ruleset**, name it
`Release tags`, set **Enforcement status** to **Active**, add **Repository
admin** to the **Bypass list**, choose **Add target → Include by pattern** with
`v*`, and tick **Restrict creations**, **Restrict updates** and **Restrict
deletions**. Then only you can create or move a release tag. An app or a token
that acts with your own admin rights still can, but the build its tag starts
waits for your approval on the environment, so keep **Required reviewers** on.

### 6. Try it

Run **Actions → Build macOS DMGs → Run workflow** on `main`. The log says
"Signing with the Developer ID certificate of team …", and the build fails if
Apple does not accept the disk image. A downloaded DMG then opens without the
"Apple could not verify" warning. `packaging/macos/sign.sh` holds the signing
steps, and `packaging/macos/load_certificate.sh` puts the certificate in a
throwaway keychain that the job deletes when it ends.

### 7. The AutoFill provisioning profiles

The Mac app's AutoFill extension (passkeys and logins in Safari and other Mac
apps) uses a restricted entitlement, so Apple requires a provisioning profile
for it. System Settings lists the extension only when the app that holds it
has the same entitlement, so the app needs one too (on iPhone, Xcode does the
same for both). Once, for each of these two bundle IDs:

| Bundle ID | Secret |
| --- | --- |
| `app.localpassword.desktop.autofill` (the extension) | `MACOS_AUTOFILL_PROFILE` |
| `app.localpassword.desktop` (the app) | `MACOS_APP_PROFILE` |

1. At [Identifiers](https://developer.apple.com/account/resources/identifiers/list),
   click **+**, choose **App IDs → App**, an explicit Bundle ID from the table,
   and tick **AutoFill Credential Provider** and **App Groups**. Save. (If the
   App ID already exists, open it, tick both and save.) App Groups matters on
   macOS 15 and later: without it in the profile, macOS keeps the app out of the
   `<Team ID>.app.localpassword` group folder (Settings, Browser fill, then says
   `socket: Operation not permitted`) and Safari cannot reach the app.
2. At [Profiles](https://developer.apple.com/account/resources/profiles/list),
   click **+**, choose **Distribution → Developer ID**, pick that App ID and
   your Developer ID Application certificate, name it, and download the
   `.provisionprofile` file. There is no need to install it on your Mac. A
   profile made before App Groups was ticked does not change by itself: edit
   it, save, and download it again.
3. Copy it as text: on a Mac `base64 -i file.provisionprofile | pbcopy`; on
   Windows PowerShell
   `[Convert]::ToBase64String([IO.File]::ReadAllBytes("file.provisionprofile")) | Set-Clipboard`.
4. Add it to the `macos-release` environment under the secret name from the table.

The profiles are not secret, but they go in the environment with the rest so
only release builds use them. `sign.sh` checks that each is for
`<Team ID>.<bundle ID>`, allows AutoFill, and allows the app group (it prints
the profile's app groups in the build log). Without both, release builds from
`main` leave the extension out with a warning, and tag builds fail. The
profiles last until 2044; the Developer ID certificate they name expires
first (January 2028), and then both profiles are made again with the new
certificate.

The README, the website's download cards, the user guide,
`packaging/macos/README.md` and the release text in `tools/draft_release.py`
say the Mac builds are signed. If signing ever stops, change them back.

## Who can approve a signing request

| Role | Who |
| --- | --- |
| Committers and reviewers | Members of the [Rj268/local-password](https://github.com/Rj268/local-password) repository with write access, listed in [CODEOWNERS](../.github/CODEOWNERS) |
| Approvers | The project maintainer, [@Rj268](https://github.com/Rj268) |

Every change reaches `main` through a pull request that passes the required
checks. The maintainer reviews changes to the release workflows, the vault
format, sync, and autofill before merging them. Every account that can approve a signing
request uses two-factor authentication.

## Privacy

This program will not transfer any information to other networked systems
unless specifically requested by the user or the person installing or
operating it. The optional breach check, update check, Wi-Fi transfer, Sync
over Wi-Fi and sync folder run only when you choose them; [PRIVACY.md](../PRIVACY.md)
describes each one.

## Reporting a problem with a signed file

If you find a signed file that this policy does not cover, or a signature you
think is misused, report it privately through the
[security advisory form](https://github.com/Rj268/local-password/security/advisories/new)
or by email to rj268.dev@proton.me.
