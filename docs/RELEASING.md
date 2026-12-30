# Public release checklist

Use this checklist from the repository root when preparing a public release. See the [privacy policy](../PRIVACY.md), [security notes](../SECURITY.md), and [user guide](../USER_GUIDE.md).

## Release preparation

### 1. Security review

Have an independent review of:

- Vault format (LPV1/LPV2, scrypt, AES-GCM), against [VAULT_FORMAT.md](VAULT_FORMAT.md) and its test vectors
- Send / Receive vault pairing, Join and Sync over Wi-Fi ([WIFI_SYNC.md](WIFI_SYNC.md)), and the sync folder's merge
- The desktop, Android and iPhone apps, and the browser extension with its helper
- Passkeys ([PASSKEYS.md](PASSKEYS.md)) and moving logins between password managers ([CREDENTIAL_EXCHANGE.md](CREDENTIAL_EXCHANGE.md))
- Optional HIBP breach-check path and the optional update check (`update_check.py`)
- What opt-in crash diagnostics record (`crash_log.py`, `CrashDiagnostics.kt`, `Diagnostics.swift`)

Until that lands, say clearly that the project has not had a formal audit. [Supporting Local Password](SUSTAINABILITY.md) lists the programs that fund audits of open-source privacy tools.

### 2. Code signing

- **Windows:** not signed yet ([why, and what it costs](SUSTAINABILITY.md#what-the-money-pays-for)). Until it is, keep the “More info → Run anyway” note in `SHARE.txt`. Signing goes in the build workflow, after the build and before the attestation step, so the attestation covers the signed file.
- **macOS:** release builds sign with Developer ID and notarize, with the secrets of the `macos-release` environment that [CODE_SIGNING.md](CODE_SIGNING.md#setting-up-mac-signing) lists. Tag builds fail without them, and without `MACOS_AUTOFILL_PROFILE` and `MACOS_APP_PROFILE` for the AutoFill extension (Safari passkeys).
- **iPhone:** the TestFlight workflow signs with Apple's key in the `ios-release` environment ([IOS.md](IOS.md#testflight)).

Keep certificates and keys in those environments, never in the repository. Update the **Paid yet** column of [Supporting Local Password](SUSTAINABILITY.md) when a cost is paid.

**Android, once:** the Draft release workflow signs the APK and app bundle with the release key, which it reads from secrets in the `android-release` environment. In **Settings → Environments → New environment**, name it `android-release`, set **Deployment branches and tags** to **Selected branches and tags** with only `main`, tick **Required reviewers** and add yourself, and add four environment secrets. A release then waits for your approval before it can read the key. Protect the release tags too: [CODE_SIGNING.md](CODE_SIGNING.md#5-protect-the-release-tags) has the steps. On a Mac, use `base64 -i` instead of `base64 -w0`:

| Secret | Value |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | the output of `base64 -w0 android/release.keystore` |
| `ANDROID_KEYSTORE_PASSWORD` | `storePassword` from `android/keystore.properties` |
| `ANDROID_KEY_ALIAS` | `keyAlias` from the same file |
| `ANDROID_KEY_PASSWORD` | `keyPassword` from the same file |

Only the workflow's `android` job can read them. It writes the keystore to the runner's temporary folder and deletes it when the build finishes. Anyone who can change workflows on `main` could make a workflow read these secrets, so keep `main` protected. Keep the offline backup of `release.keystore` either way: GitHub cannot give the secret back, and losing the key means no more updates for installed copies.

#### Separate Play upload key (once)

The APK for GitHub and Zapstore must stay signed with the release key. The app bundle sent to Google Play can use its own upload key, so the release key is not the one that talks to Play. Google can reset a lost or leaked upload key; nobody can replace the release key.

1. On your computer, create the upload key with a different password from the release key, and export its certificate:

   ```bash
   keytool -genkeypair -v -keystore upload.keystore -alias upload -keyalg RSA -keysize 4096 -validity 10000
   keytool -export -rfc -keystore upload.keystore -alias upload -file upload_certificate.pem
   ```

2. In Play Console, open the **App signing** page (from **Protected with Play** in the left menu), then **Upload key → Request reset**, and upload `upload_certificate.pem`. Wait for Google to confirm the new upload key.
3. Only then add four more secrets to `android-release`:

   | Secret | Value |
   | --- | --- |
   | `ANDROID_UPLOAD_KEYSTORE_BASE64` | the output of `base64 -w0 upload.keystore` |
   | `ANDROID_UPLOAD_KEYSTORE_PASSWORD` | the upload keystore password |
   | `ANDROID_UPLOAD_KEY_ALIAS` | `upload` |
   | `ANDROID_UPLOAD_KEY_PASSWORD` | the upload key password |

The upload key's certificate is SHA-256 `5842131a068d29be7720e6852c473933a50d294d4d60d98e5826b43418bf73ce` (`UPLOAD_CERT_SHA256` in `tools/draft_release.py`). Until those secrets exist, the workflow signs the app bundle with the release key. Add them only once Play Console shows the new key under **Upload key certificate** and the date it takes effect has passed; before that, Play refuses the bundle. The workflow checks which key signed the bundle and fails if it is not the one it expects. Keep an offline backup of `upload.keystore` as well.

#### Google Play uploads (once)

The `play` job signs in to Google Play as a service account that may only release to testing tracks:

1. In [Google Cloud Console](https://console.cloud.google.com/), create or pick a project, open **APIs & Services → Library**, and enable **Google Play Android Developer API**.
2. **IAM & Admin → Service accounts → Create service account**. It needs no Cloud roles. Open it, then **Keys → Add key → Create new key → JSON**. Your browser downloads the key file.
3. In Play Console, **Users and permissions → Invite new users**: enter the service account's email address, and under **App permissions** add Local Password with only **View app information** and **Release apps to testing tracks**. To let it update the store pictures too ([Google Play pictures](#google-play-pictures)), also add **Manage store presence**, which covers the listing text and pricing as well. Do not give it production releases or account-wide permissions.
4. In the `android-release` environment, add the secret `PLAY_SERVICE_ACCOUNT_JSON` with the whole contents of the key file, then delete the downloaded file. If the closed test is not Play's standard **Closed testing** (`alpha`) track, add an environment variable `PLAY_TRACK` with its track name; a wrong name makes the job list the real ones.

What every release already has: SHA-256 checksums and a signed GitHub artifact attestation for each desktop download, and the Android release-key signature on the APK ([Checking a download](../SECURITY.md#checking-a-download)).

### 3. Prepare the release

1. `main` is green, the week's Dependabot pull requests are merged or deliberately left for later, and the newest runs of **MSYS2 package lock** and **Conda package lock** passed, so the release carries the current GTK, Python and OpenSSL ([Keeping dependencies current](#keeping-dependencies-current)).
2. Rollback check against the release now on GitHub. Unpack it without installing it, and run the check with this checkout:

   ```bash
   PREVIOUS=1.40.0   # the release now on GitHub
   gh release download "v$PREVIOUS" --repo Rj268/local-password --pattern 'local-password_*_all.deb' --dir /tmp/previous
   dpkg -x "/tmp/previous/local-password_${PREVIOUS}_all.deb" /tmp/previous/deb
   python3 tools/upgrade_check.py rollback /tmp/previous/deb/usr/share/local-password
   ```

   It must report that the previous release opened the vault this checkout saved, with both secrets, and kept every setting. If it fails, the release would strand anyone who goes back a version; see [Rolling back](#rolling-back).
3. Bump the version in one commit:
   - `APP_VERSION` in `password_app.py`.
   - `versionName` and `versionCode` in `android/app/build.gradle.kts`. The version code must be higher than the last published one, and `PUBLISHED_VERSION` and `PUBLISHED_VERSION_CODE` in `tests/test_release_pipeline.py` must hold the last published release.
   - `MARKETING_VERSION` in `ios/App/LocalPassword.xcodeproj/project.pbxproj`, everywhere it appears. The build number is the TestFlight workflow's run number.
   - Rename `## [Unreleased]` in `RELEASE_NOTES.md` to `## [VERSION] - DATE`, using the date you will tag, and start a new empty `## [Unreleased]` above it. Keep the release's groups (**Highlights**, then **New**, **Security**, **Fixes**, **For developers**) as `###` headings under it; the section becomes the GitHub release description.
   - If the release adds an Android permission, a network request, or a new kind of stored data, update `PRIVACY.md`, `android/app/src/main/assets/privacy-android.txt`, the Play **Data safety** answers, the iPhone app's [privacy manifests](IOS.md#privacy-manifest) and the extension's store privacy answers ([STORE_LISTINGS.md](STORE_LISTINGS.md)) before tagging.
   - Write the Play **What's new** text in `android/fastlane/metadata/android/en-US/changelogs/VERSION_CODE.txt` and `es-419/changelogs/VERSION_CODE.txt` (500 characters at most), and the App Store's **What's New** in both languages in [STORE_LISTINGS.md](STORE_LISTINGS.md#app-store-iphone).
   - The version mentioned in `README.md`, the two `gh attestation` commands in `SECURITY.md`, `.github/ISSUE_TEMPLATE/bug.yml`, `docs/BUILDING.md`, and both `site/` pages: the text, the direct download links and `softwareVersion` in the JSON-LD block. `tests/test_site.py` checks all but `docs/BUILDING.md` against the README. Merging that commit updates only the staging copy on Netlify; publish the website itself once the release is out ([site/README.md](../site/README.md)).
   - When a screen changed, take its pictures again: for the website ([site/README.md](../site/README.md)) and for the stores ([STORE_LISTINGS.md](STORE_LISTINGS.md)).
   - Run `python3 tools/extract_messages.py`, translate any new messages in `po/es.po`, `android/app/src/main/res/values-es/strings.xml` and `ios/App/Shared/Localizable.xcstrings`, then run `python3 tools/compile_messages.py`.
4. Wait for that commit to pass on `main`.

### 4. Tag, and let CI build the files

```bash
VERSION=1.40.1   # the version from step 3
git tag "v$VERSION"
git push origin "v$VERSION"
```

The tag push runs **Tests** (Windows ZIP), **Build Linux .deb** (one package each on Ubuntu 22.04 and 24.04, with the same files inside), **Build Linux AppImage** (built on Ubuntu 22.04, then started on Debian, Fedora, Arch and openSUSE), **Build macOS DMGs** (Apple Silicon and Intel), and **Build Intel Mac Monterey DMG**. Each build signs an attestation of what it built. If one did not start, run it on the tag with **Actions → (workflow) → Run workflow**, choosing the tag. Tag only a commit on `main`: the Mac builds and the draft refuse any other. The Mac builds, and later the Android build and its Play upload, wait on their run page until you approve them. Never move or reuse a published tag: attestations name the tag and the commit.

Release only files built this way. Files built on a personal computer have no attestation, and `gh attestation verify` rejects them.

### 5. Draft the release

Nothing to do: **Draft release** starts by itself whenever one of the five builds finishes on a tag, and drafts once all five have passed. To start it by hand, for example after rerunning a build, use **Actions → Draft release → Run workflow** on `main` with the tag, such as `v1.40.1`. It runs `tools/draft_release.py`, which stops without drafting if anything below fails:

- The tag's commit is on `main`. The Android app is built from that commit, and a tag that moves meanwhile is refused.
- The tag holds the same version in `password_app.py` and `android/app/build.gradle.kts`, and `RELEASE_NOTES.md` has a section for it.
- The newest push run of each build on the tag finished successfully. It downloads those runs.
- Every `smoke-test.json`, `bundle-verification.json`, and `package-verification.json` names this version, and every check in them passed.
- The two `.deb` files unpack to identical files. Their SHA-256 sums differ because each Ubuntu compresses with its own zstd. The Ubuntu 22.04 build is the one published.
- Each desktop file has an attestation from the tag build and names the tag's commit:

  ```bash
  gh attestation verify FILE --repo Rj268/local-password --source-ref "refs/tags/$TAG" --deny-self-hosted-runners
  ```

  `--source-ref` matters: pull-request builds carry valid attestations too, and only this flag tells them apart from the tag build.
- The Android APK, built and signed from the tag by the workflow's `android` job, carries the release key's certificate, SHA-256 `bb632177825face88f440d8acfa9a32b67f4d046be2e671f85edb28bde4e6ba7`. Every earlier APK used that key, and a different key cannot update installed copies.
- That same APK fits Android (`tools/check_android_app.py`) and does what a new user does on an emulator: it makes a vault, saves, edits, locks and opens it again (`tools/android_release_walk.py`). Nothing checked this before 1.40.1, and the apps published from 1.36.0 to 1.40.0 closed at the first save.

It then writes `SHA256SUMS.txt` and creates a **draft** release with the notes for this version, the `.deb`, the AppImage, the three DMGs, the Windows ZIP, the APK as `LocalPassword-VERSION-android.apk`, and the checksums. It never publishes, and it leaves an existing release for the tag alone. If the Android secrets are missing, the `android` job fails and names them, and nothing is drafted.

To check the desktop files without creating a draft, run it on your computer instead:

```bash
python3 tools/draft_release.py draft "v$VERSION" --out release
```

This leaves the files, `SHA256SUMS.txt`, and `release-notes.md` in a folder named after the tag in `release/`.

### 6. Android

The signed app bundle for Google Play is in the same workflow run, in the `LocalPassword-android` artifact (`bundle/release/app-release.aab`), for 30 days. The APK and the app bundle also carry a signed attestation from the Draft release workflow; the APK's certificate is still the main check.

With the `PLAY_SERVICE_ACCOUNT_JSON` secret set (see [Google Play uploads](#google-play-uploads-once)), the workflow's `play` job puts that bundle on the Play testing track with the notes in `android/fastlane/metadata/android/*/changelogs/VERSION_CODE.txt`, which must exist for the new version code. Play reviews it before testers get it. It never touches production; promote the release in Play Console. Without the secret, the job skips and you upload the bundle in Play Console yourself, with this repo’s `PRIVACY.md` as the listing privacy policy URL.

Without the CI secrets, build on your computer and attach the APK to the draft yourself (you can draft without CI by running `draft --create` locally):

```bash
cd android
bash scripts/create-release-keystore.sh   # once; keep offline backup
./gradlew :vault:test :app:assembleRelease :app:bundleRelease
cd ..
python3 tools/draft_release.py add-apk "v$VERSION" android/app/build/outputs/apk/release/app-release.apk
```

`add-apk` makes the same certificate check, attaches the APK to the draft, and adds it to `SHA256SUMS.txt`. It never changes a release that is already published. It needs `apksigner` on `PATH` or under `$ANDROID_HOME/build-tools`.

#### Google Play pictures

When `android/fastlane/metadata/android/*/images/` changed, update the listing after the release is published on GitHub and no Play review is under way: **Actions → Google Play pictures → Run workflow**, on `main`. It sends the screenshots and feature graphics that differ from Play's, in both languages, and leaves the text, icon and releases alone. When a `full_description.txt` or `short_description.txt` changed, paste it in Play Console yourself. It refuses while the newest GitHub release is another version than `main`, and it stops rather than cancel a review that is under way. Google reviews the pictures before they show. It needs the service account's **Manage store presence** permission; without it, upload the pictures in Play Console yourself.

### 7. Publish

Open the draft under **Releases**, read the notes, and download a file or two to check again with `sha256sum -c SHA256SUMS.txt` and `gh attestation verify`. Then press **Publish release**.

After publishing:

- On the previous version, **Settings → Check for updates** should now offer the new release.
- Commit the upgrade fixture made by the new release, so the next release is tested against it: unpack its `.deb` as in step 3, run `python3 tools/upgrade_check.py make /tmp/new/deb/usr/share/local-password`, and set `PUBLISHED_VERSION` and `PUBLISHED_VERSION_CODE` to the new release.
- Publish the APK to Zapstore and the packages of the other stores, below.

#### Zapstore

Zapstore does not pick up new GitHub releases of this app by itself, although zsp's setup says it will. Publish each release with [zsp](https://github.com/zapstore/zsp) from Linux, macOS or WSL on Windows, from a checkout of this repository. zsp reads `zapstore.yaml`, takes the `-android.apk` from the latest `vX.Y.Z` release, checks it and sends it to the relay.

```bash
cd ~/local-password && git pull
read -rs -p "nsec: " SIGN_WITH; echo
SIGN_WITH="$SIGN_WITH" GODEBUG=netdns=cgo ~/zsp publish --skip-preview
unset SIGN_WITH
```

- `read -rs` keeps the Nostr secret key (`nsec`) off the screen and out of the shell history. Never put it in a file in this repository, a screenshot or a chat.
- `GODEBUG=netdns=cgo` is needed in WSL, where zsp's own address lookup fails with `no such host`.
- "Release pending" means the relay accepted it and is reading the APK; it is usually listed within a minute at <https://zapstore.dev/apps/app.localpassword>.
- The C1 proof that ties the Android release key to the project's Nostr key is valid until 10 November 2028. Renew it before then by running `zsp` (its setup) from the checkout.

#### The other stores

Upload these by hand; [STORE_LISTINGS.md](STORE_LISTINGS.md) has the texts and answers for each:

- **iPhone:** run **Actions → iPhone TestFlight → Run workflow** on `main` and approve it, try the build with TestFlight, then submit it for review in App Store Connect ([IOS.md](IOS.md#testflight)).
- **Microsoft Store:** make a new submission with the `LocalPassword-microsoft-store` package from the tag's **Tests** run ([steps](../packaging/windows/msix/README.md#publishing)).
- **Chrome Web Store and Firefox Add-ons:** build the packages from the tag with `python3 extensions/build.py`, and upload the two ZIPs in `dist/extensions/store/`.

### 8. Public page copy

When you post a download link, include:

- Local-first: no account, no analytics
- Link or quote `PRIVACY.md`
- Link or quote `SECURITY.md` limits
- “Not yet independently audited” until a review exists
- Windows SmartScreen note until the build is signed

## Keys and continuity

The project depends on a few secrets that only the maintainer holds. Losing one stops updates; leaking one lets someone else ship updates.

| Secret | What it does | If lost |
| --- | --- | --- |
| Android release keystore (`BB:63…6B:A7`) | Signs the GitHub and Zapstore APK | No more updates for GitHub and Zapstore installs |
| Play upload keystore (`58:42…73:CE`) | Signs the app bundle sent to Google Play (its secrets are in `android-release`) | Ask Google to reset it on the **App signing** page |
| Play app signing key | Held by Google | Google keeps it |
| Nostr key (`npub1g7033…hhrz5n`) | Publishes the Zapstore listing; its C1 proof (valid until 10 November 2028) ties it to the Android release key | Zapstore updates stop until a new key is proven with the release keystore |
| `rj268.dev@proton.me` | Project contact for security reports and the stores | Store listings and reports lose their contact |
| Apple Developer account, its Developer ID certificate (expires January 2028) and its two App Store Connect keys | Sign and notarize the Mac app (`macos-release`), and sign and upload the iPhone app (`ios-release`) | A lost certificate or key can be made again in the account; without the account, no Mac or iPhone updates |
| Microsoft, Google Play, Chrome Web Store and Firefox Add-ons accounts | Own the store listings | No updates in that store |
| GitHub account | Owns the repository, the rulesets and the environment secrets | The project cannot release |

Keep an offline copy of each keystore and its passwords in two places, plus the recovery codes for the GitHub and email accounts. Write down, somewhere a trusted person can find it, who may act for the project if the maintainer cannot (for example, a co-maintainer who would publish a final release saying the app is no longer maintained). Update this table when a key or account changes.

## Rolling back

Prefer a fixed release with a higher version over a rollback. When people need the previous version now:

- **Mark the bad release as a pre-release** on GitHub instead of deleting it, so its files and attestations stay checkable. GitHub's latest release then points to the previous one, and **Check for updates** stops offering the bad version. People who installed it see "newest release", because their version is higher. Tell them in the release notes.
- **Desktop:** install the previous package over the new one. On Debian or Ubuntu that is `sudo apt install --allow-downgrades ./local-password_VERSION_all.deb`; on Windows and macOS, replace the app with the previous ZIP or DMG. Vault, preferences, and backups stay where they are. Settings the older version does not know are ignored, and are lost the next time it saves its preferences, because it writes only the settings it knows.
- **Android:** Android never installs a lower version code over a higher one, and uninstalling deletes the vault. A rollback is a new release, built from the old code with a higher version code. Before anyone uninstalls, they must **Export vault** first.
- **Vault format:** the rollback check in step 3 proves the previous release reads what this one writes. A release that writes a new vault format (a new magic such as `LPV3`; see [VAULT_FORMAT.md](VAULT_FORMAT.md)) breaks that, and older versions report the vault as damaged. Such a change must ship in two releases: first one that reads the new format, then, once that one is widely installed, one that writes it.
- **Sync folder:** devices on different versions keep syncing; fields only the newer version knows are kept from the winning copy.

## Keeping dependencies current

- Every workflow action is pinned to a full commit SHA with its version in a comment; `tests/test_release_pipeline.py` fails on an unpinned action. Dependabot opens one grouped pull request a week for actions, one each for the macOS and the AppImage build's Python packages, one for the browser extension test, and one for the Android Gradle build ([.github/dependabot.yml](../.github/dependabot.yml)). Read the upstream release notes before merging, and check a new action SHA belongs to its tag: `gh api repos/OWNER/ACTION/git/ref/tags/vX.Y.Z`.
- The macOS build installs `packaging/macos/build-requirements.txt` with `pip install --require-hashes`, so any file whose hash is not listed is refused. To change a version by hand, edit its `name==version` line and run `python3 tools/lock_build_requirements.py macos` (or `appimage`), which rewrites the hashes from PyPI.
- Three more lists name every file a build may use, with its SHA-256. When one is out of date, a workflow fails and has the new list as an artifact; commit it as that file, after a look at what changed.

  | Build | List | Workflow | By hand |
  | --- | --- | --- | --- |
  | Windows (MSYS2) | `packaging/windows/msys2-packages.lock` | **MSYS2 package lock**, every Monday | `bash packaging/windows/msys2-packages.sh refresh` in MSYS2 |
  | Both Intel Mac builds (conda-forge) | `packaging/macos/intel-monterey.lock` | **Conda package lock**, every Monday | `python3 tools/lock_conda_packages.py` |
  | Android (Gradle) | `android/gradle/verification-metadata.xml` | **Gradle package lock**, on pull requests that change the Android build | `python3 tools/lock_gradle_packages.py` |

  Dependabot changes Android versions but not that list, so its Android pull requests fail until the new list is committed to their branch.
- Homebrew packages on Apple Silicon and Ubuntu packages are not pinned; `brew` installs only the newest version of each. They come from their distribution's signed repository, and `toolchain-versions.txt` beside each DMG names the versions it has. The Monterey build lists its packages in `conda-packages.txt`.
- GitHub gives up on a job that waits 15 minutes for a free Mac, and the run then counts as failed. **Retry jobs that got no machine** starts such jobs again by itself, on `main` and for pull requests. On a release tag, open the run and choose **Re-run failed jobs**; the signed Mac builds then wait for your approval again.
