# Code signing policy

Status: **not signed yet.** The published desktop downloads (1.36.0) are not
code-signed, so Windows SmartScreen and macOS Gatekeeper warn when you open
them. Until that changes, check a download with its checksum and signed build
attestation ([SECURITY.md](../SECURITY.md#checking-a-download)).

- **macOS:** the release build signs the app with the project's Apple
  Developer ID and has Apple notarize it. The first release built this way is
  1.37.0. See [Setting up Mac signing](#setting-up-mac-signing).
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
  release tag on `main`. Nothing built on a personal computer is signed.
- Windows: `LocalPassword.exe` inside `LocalPassword-windows.zip`, and the
  browser native host once it ships in a release.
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
and tags**, and add the branch `main` and the tag pattern `v*`. Then add these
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

### 5. Try it

Run **Actions → Build macOS DMGs → Run workflow** on `main`. The log says
"Signing with the Developer ID certificate of team …", and the build fails if
Apple does not accept the disk image. A downloaded DMG then opens without the
"Apple could not verify" warning. `packaging/macos/sign.sh` holds the signing
steps, and `packaging/macos/load_certificate.sh` puts the certificate in a
throwaway keychain that the job deletes when it ends.

Once the first signed release is out, update the texts that say the Mac builds
are not signed: the README, the website's download note, the user guide,
`packaging/macos/README.md`, and the release text in `tools/draft_release.py`.

## Who can approve a signing request

| Role | Who |
| --- | --- |
| Committers and reviewers | Members of the [Rj268/local-password](https://github.com/Rj268/local-password) repository with write access, listed in [CODEOWNERS](../.github/CODEOWNERS) |
| Approvers | The project maintainer, [@Rj268](https://github.com/Rj268) |

Every change reaches `main` through a pull request that passes the required
checks. Changes to the release workflows, the vault format, sync, and autofill
need the code owners' review. Every account that can approve a signing
request uses two-factor authentication.

## Privacy

This program will not transfer any information to other networked systems
unless specifically requested by the user or the person installing or
operating it. The optional breach check, update check, Wi-Fi transfer and
sync folder run only when you choose them; [PRIVACY.md](../PRIVACY.md)
describes each one.

## Reporting a problem with a signed file

If you find a signed file that this policy does not cover, or a signature you
think is misused, report it privately through the
[security advisory form](https://github.com/Rj268/local-password/security/advisories/new)
or by email to rj268.dev@proton.me.
