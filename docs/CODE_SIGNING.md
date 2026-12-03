# Code signing policy

Status: **not signed yet.** Desktop downloads are not code-signed today, so
Windows SmartScreen and macOS Gatekeeper warn when you open them. Until that
changes, check a download with its checksum and signed build attestation
([SECURITY.md](../SECURITY.md#checking-a-download)).

This page is the policy the project will follow once signing is in place.
The project plans to apply to the [SignPath Foundation](https://signpath.org)
for free Windows code signing and to sign macOS builds with an Apple
Developer ID. When Windows signing starts, release notes and the download page
will say:

> Free code signing provided by [SignPath.io](https://signpath.io),
> certificate by [SignPath Foundation](https://signpath.org).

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
