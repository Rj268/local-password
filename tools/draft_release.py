#!/usr/bin/env python3
"""Collect a tag's CI builds, check them, and create a draft GitHub release.

    draft_release.py ready v1.32.0 [--automatic] [--github-output FILE]
    draft_release.py draft v1.32.0 --out DIR [--apk APK --commit COMMIT] [--create]
    draft_release.py add-apk v1.32.0 LocalPassword-1.32.0-android.apk
    draft_release.py check-apk APK
    draft_release.py check-bundle [--upload] AAB
    draft_release.py signing-config [--upload] KEYSTORE PROPERTIES

``ready`` reports whether every build on the tag has passed and no release
exists yet; with ``--automatic`` it says so instead of failing, because the
Draft release workflow runs after each build finishes. A tag that is not on
``main`` always fails: only reviewed code may reach the signing keys. It gives
the workflow the tag's commit, and the APK is built from that commit even if
the tag moves later; ``draft --commit`` then refuses a tag that moved.

``draft`` finds the tag's Tests, Linux, macOS, and Monterey builds, downloads
their files, and checks each one: the build finished, its reports passed, its
attestation names the tag and commit, and both Linux packages unpack to the
same files. It then writes SHA256SUMS.txt and the release notes into DIR.
``--apk`` adds a signed Android APK after checking its certificate. With
``--create`` it creates the release as a draft; nothing is published.

``add-apk`` attaches an APK built elsewhere to that draft and adds its line to
SHA256SUMS.txt.

``signing-config`` writes the release keystore and the ``keystore.properties``
the Android build reads from the ANDROID_KEYSTORE_BASE64,
ANDROID_KEYSTORE_PASSWORD, ANDROID_KEY_ALIAS, and ANDROID_KEY_PASSWORD
environment variables, so CI can sign any tag without changing the build.
With ``--upload`` it reads the ANDROID_UPLOAD_* variables instead, for the
separate key that signs the app bundle sent to Google Play.

``check-bundle`` checks the app bundle is signed with the key Google Play
expects: the upload key with ``--upload``, otherwise the release key.

Needs ``git`` and an authenticated ``gh``; ``draft`` also needs ``dpkg-deb``.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from collections.abc import Callable, Mapping

ROOT = Path(__file__).resolve().parent.parent
REPO = "Rj268/local-password"
APK_CERT_SHA256 = "bb632177825face88f440d8acfa9a32b67f4d046be2e671f85edb28bde4e6ba7"
# The Play upload key, registered with Google Play to replace the release key as upload key.
UPLOAD_CERT_SHA256 = "5842131a068d29be7720e6852c473933a50d294d4d60d98e5826b43418bf73ce"
BUILDS = (
    "Tests", "Build Linux Debian package", "Build Linux AppImage", "Build macOS DMGs", "Build Intel Mac Monterey DMG",
)
PUBLISHED_DEB_BUILD = "LocalPassword-linux-ubuntu-22.04"
OTHER_DEB_BUILD = "LocalPassword-linux-ubuntu-24.04"
SUMS = "SHA256SUMS.txt"
SIGNING_SECRETS = ("ANDROID_KEYSTORE_BASE64", "ANDROID_KEYSTORE_PASSWORD", "ANDROID_KEY_ALIAS", "ANDROID_KEY_PASSWORD")
# The Play upload key. Optional: without it the app bundle is signed with the release key.
UPLOAD_SIGNING_SECRETS = (
    "ANDROID_UPLOAD_KEYSTORE_BASE64",
    "ANDROID_UPLOAD_KEYSTORE_PASSWORD",
    "ANDROID_UPLOAD_KEY_ALIAS",
    "ANDROID_UPLOAD_KEY_PASSWORD",
)

Run = Callable[..., str]


class ReleaseError(Exception):
    pass


class NotReady(ReleaseError):
    """The tag cannot be drafted yet, or is already released."""


def run(*command: str, cwd: Path = ROOT) -> str:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise ReleaseError(f"{' '.join(command[:3])} failed: {(result.stderr or result.stdout).strip()}")
    return result.stdout


def version_of(tag: str) -> str:
    match = re.fullmatch(r"v(\d+\.\d+\.\d+)", tag)
    if not match:
        raise NotReady(f"{tag!r} is not a release tag like v1.32.0.")
    return match.group(1)


def release_files(version: str) -> dict[str, str]:
    """Published name -> artifact folder it comes from."""
    return {
        f"local-password_{version}_all.deb": PUBLISHED_DEB_BUILD,
        f"LocalPassword-{version}-x86_64.AppImage": "LocalPassword-appimage",
        f"LocalPassword-{version}-macos15-arm64.dmg": "LocalPassword-macos15-arm64",
        f"LocalPassword-{version}-macos15-x86_64.dmg": "LocalPassword-macos15-x86_64",
        f"LocalPassword-{version}-macos12-x86_64.dmg": "LocalPassword-macos12-x86_64",
        "LocalPassword-windows.zip": "LocalPassword-windows",
    }


def tag_versions(tag: str, git: Run = run) -> tuple[str, int]:
    app = git("git", "show", f"{tag}:password_app.py")
    gradle = git("git", "show", f"{tag}:android/app/build.gradle.kts")
    desktop = re.search(r'^APP_VERSION = "([^"]+)"$', app, re.M)
    android = re.search(r'versionName = "([^"]+)"', gradle)
    code = re.search(r"versionCode = (\d+)", gradle)
    if not (desktop and android and code):
        raise ReleaseError(f"Could not read the version at {tag}.")
    if not desktop.group(1) == android.group(1) == version_of(tag):
        raise ReleaseError(f"{tag} holds desktop {desktop.group(1)} and Android {android.group(1)}.")
    return desktop.group(1), int(code.group(1))


def notes_section(release_notes: str, version: str) -> str:
    # Accepts "## 1.32.0" and the Keep a Changelog form "## [1.32.0] - 2026-12-02".
    heading = rf"^## (?:{re.escape(version)}|\[{re.escape(version)}\](?: - \d{{4}}-\d{{2}}-\d{{2}})?)\n"
    match = re.search(rf"{heading}(.*?)(?=^## |\Z)", release_notes, re.M | re.S)
    if not match or not match.group(1).strip():
        raise ReleaseError(f"RELEASE_NOTES.md at the tag has no section for {version}.")
    return match.group(1).strip()


def release_notes(version: str, version_code: int, section: str) -> str:
    tag = f"v{version}"
    return f"""# Local Password {version}

{section}

## Downloads
- **Windows:** extract the entire `LocalPassword-windows.zip` into a fresh folder and run **Install Local Password.cmd**. Python is bundled.
- **Linux:** install `local-password_{version}_all.deb` with APT (`sudo apt install ./local-password_{version}_all.deb`). Package checks and smoke tests passed on Ubuntu 22.04 and 24.04.
- **Any other Linux (64-bit):** download `LocalPassword-{version}-x86_64.AppImage`, make it executable (`chmod +x LocalPassword-{version}-x86_64.AppImage`) and run it. It needs glibc 2.35 or newer (Ubuntu 22.04, Debian 12, Fedora 36 or later; Arch; openSUSE Tumbleweed). It started and passed its self-test on Ubuntu 22.04, Debian 12, Fedora, Arch and openSUSE Tumbleweed.
- **macOS 15+:** choose `arm64` for Apple Silicon or `x86_64` for Intel.
- **Intel macOS 12+:** the `macos12-x86_64` DMG is **experimental**. Its binary compatibility checks passed, but runtime testing used macOS 15.
- **Android:** use the signed APK for direct installation. It needs Android 8.0+, and the version code is {version_code}.

## Checking a download
Every desktop file here was built by GitHub Actions from the `{tag}` tag and has a signed attestation:

```
gh attestation verify FILE --repo {REPO} --source-ref refs/tags/{tag} --deny-self-hosted-runners
```

Checksums are in `{SUMS}` (`sha256sum -c {SUMS}`). The Android APK is signed with the same key as earlier releases, certificate SHA-256 `{APK_CERT_SHA256}`.

## Installation
Close the app before updating, and keep an encrypted vault backup. Check for version {version} in Settings after installing.

Windows builds are not code-signed. Mac builds are signed with Developer ID and notarized by Apple. The Mac app carries the Safari extension, which needs Safari 18.4 or later. No independent security audit has been published.
"""


def tag_runs(tag: str, commit: str, gh: Run = run) -> dict[str, int]:
    listed = json.loads(gh(
        "gh", "run", "list", "--repo", REPO, "--commit", commit, "--event", "push", "--limit", "100",
        "--json", "databaseId,name,headBranch,status,conclusion",
    ))
    chosen: dict[str, int] = {}
    problems = []
    for name in BUILDS:
        runs = [r for r in listed if r["name"] == name and r["headBranch"] == tag]
        if not runs:
            problems.append(f"{name}: no run for {tag}")
            continue
        newest = max(runs, key=lambda r: r["databaseId"])
        if newest["status"] != "completed" or newest["conclusion"] != "success":
            problems.append(f"{name}: {newest['status']} {newest['conclusion'] or ''}".strip())
            continue
        chosen[name] = newest["databaseId"]
    if problems:
        raise NotReady("Builds are not ready: " + "; ".join(problems) + ".")
    return chosen


def find_one(downloads: Path, folder: str, name: str) -> Path:
    found = [p for p in downloads.rglob(name) if folder in p.relative_to(downloads).parts]
    if len(found) != 1:
        raise ReleaseError(f"Expected one {name} in {folder}, found {len(found)}.")
    return found[0]


def check_reports(downloads: Path, version: str) -> list[str]:
    checked = []
    for report in sorted(downloads.rglob("*.json")):
        if report.name not in ("smoke-test.json", "bundle-verification.json", "package-verification.json"):
            continue
        data = json.loads(report.read_text(encoding="utf-8"))
        where = "/".join(report.relative_to(downloads).parts[1:])
        if data.get("version") != version:
            raise ReleaseError(f"{where} is for version {data.get('version')}, not {version}.")
        failed = [k for k, v in data.items() if isinstance(v, str) and v.startswith("fail")]
        if data.get("result", "passed") != "passed" or failed:
            raise ReleaseError(f"{where} did not pass: {failed or data.get('result')}.")
        checked.append(where)
    if not checked:
        raise ReleaseError("The builds left no test reports.")
    return checked


def check_debs_match(published: Path, other: Path) -> None:
    for part in ("--fsys-tarfile", "--ctrl-tarfile"):
        left = subprocess.run(["dpkg-deb", part, str(published)], capture_output=True, check=True).stdout
        right = subprocess.run(["dpkg-deb", part, str(other)], capture_output=True, check=True).stdout
        if left != right:
            raise ReleaseError(f"The Ubuntu 22.04 and 24.04 packages differ in {part[2:]}.")


def check_attestation(path: Path, tag: str, commit: str, gh: Run = run) -> None:
    out = gh(
        "gh", "attestation", "verify", str(path), "--repo", REPO, "--source-ref", f"refs/tags/{tag}",
        "--deny-self-hosted-runners", "--format", "json",
    )
    certificates = [a["verificationResult"]["signature"]["certificate"] for a in json.loads(out)]
    if not any(c.get("sourceRepositoryDigest") == commit for c in certificates):
        raise ReleaseError(f"{path.name}'s attestation does not name commit {commit}.")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_sums(folder: Path, names: list[str]) -> Path:
    lines = [f"{sha256(folder / name)}  {name}\n" for name in sorted(names)]
    path = folder / SUMS
    path.write_text("".join(lines), encoding="utf-8", newline="\n")
    return path


def tag_commit(tag: str, git: Run = run) -> str:
    version_of(tag)
    try:
        return git("git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}").strip()
    except ReleaseError:
        raise NotReady(f"There is no tag {tag}.") from None


def require_on_main(tag: str, commit: str, git: Run = run) -> None:
    """Refuse a tag whose commit was never merged to main (docs/CODE_SIGNING.md)."""
    if git("git", "merge-base", commit, "origin/main").strip() != commit:
        raise ReleaseError(
            f"{tag} is at {commit[:7]}, which is not on main. Only code merged to main is signed and released. "
            "If you merged it just now, run git fetch origin first."
        )


def release_exists(tag: str, gh: Run = run) -> bool:
    try:
        gh("gh", "release", "view", tag, "--repo", REPO, "--json", "tagName")
    except ReleaseError as exc:
        if "release not found" in str(exc):
            return False
        raise
    return True


def ready(tag: str, automatic: bool, gh: Run = run) -> str:
    """The tag's commit when it can be released, or "" when an automatic run has to wait."""
    try:
        commit = tag_commit(tag, gh)
        require_on_main(tag, commit, gh)
        tag_runs(tag, commit, gh)
        if release_exists(tag, gh):
            raise NotReady(f"A release for {tag} already exists.")
    except NotReady as exc:
        if not automatic:
            raise
        print(f"Not drafting: {exc}")
        return ""
    print(f"{tag} is on main, every build for it passed and it has no release yet.")
    return commit


def check_apk(apk: Path, gh: Run = run) -> None:
    if not apk.is_file():
        raise ReleaseError(f"{apk} does not exist.")
    # Tools run from the repository root, so a path relative to the caller's folder would miss.
    certs = gh(apksigner(), "verify", "--print-certs", str(apk.resolve()))
    if f"certificate SHA-256 digest: {APK_CERT_SHA256}" not in certs:
        raise ReleaseError(f"{apk.name} is not signed with the release key ({APK_CERT_SHA256[:16]}…).")


def bundle_signer(aab: Path, gh: Run = run) -> str:
    """The SHA-256 of the certificate that signed an app bundle, as lowercase hex."""
    if not aab.is_file():
        raise ReleaseError(f"{aab} does not exist.")
    # keytool runs from the repository root; the workflow passes a path relative to tag/android.
    found = re.search(r"SHA256:\s*([0-9A-Fa-f:]{95})", gh("keytool", "-printcert", "-jarfile", str(aab.resolve())))
    if not found:
        raise ReleaseError(f"{aab.name} is not signed.")
    return found.group(1).replace(":", "").lower()


def check_bundle(aab: Path, upload: bool, gh: Run = run) -> str:
    expected, key = (UPLOAD_CERT_SHA256, "upload key") if upload else (APK_CERT_SHA256, "release key")
    signer = bundle_signer(aab, gh)
    if signer != expected:
        raise ReleaseError(f"{aab.name} is signed by {signer[:16]}…, not the {key} Google Play expects ({expected[:16]}…).")
    return key


def properties_value(text: str) -> str:
    """Escape text the way java.util.Properties.store does, for keystore.properties."""
    escaped = []
    for char in text:
        if char in "\\=:#! ":
            escaped.append("\\" + char)
        elif char in "\t\n\r\f":
            escaped.append({"\t": "\\t", "\n": "\\n", "\r": "\\r", "\f": "\\f"}[char])
        elif " " < char <= "~":
            escaped.append(char)
        else:
            units = char.encode("utf-16-be")
            escaped.extend(f"\\u{units[i]:02X}{units[i + 1]:02X}" for i in range(0, len(units), 2))
    return "".join(escaped)


def signing_config(
    keystore: Path, properties: Path, env: Mapping[str, str] | None = None, secrets: tuple[str, ...] = SIGNING_SECRETS
) -> None:
    if env is None:
        env = os.environ
    keystore_name, store_password, key_alias, key_password = secrets
    missing = [name for name in secrets if not env.get(name)]
    if missing:
        raise ReleaseError(f"Add these secrets to the android-release environment: {', '.join(missing)}.")
    try:
        key = base64.b64decode(env[keystore_name])
    except (binascii.Error, ValueError):
        raise ReleaseError(f"{keystore_name} is not base64.") from None
    if not key:
        raise ReleaseError(f"{keystore_name} decodes to nothing.")
    values = {
        "storeFile": str(keystore.resolve()),
        "storePassword": env[store_password],
        "keyAlias": env[key_alias],
        "keyPassword": env[key_password],
    }
    for path, data in ((keystore, key), (properties, "".join(
        f"{name}={properties_value(value)}\n" for name, value in values.items()).encode("ascii"))):
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)


def draft(
    tag: str, out: Path, create: bool, apk: Path | None = None, automatic: bool = False, gh: Run = run,
    built_from: str = "",
) -> Path | None:
    version = version_of(tag)
    commit = tag_commit(tag, gh)
    require_on_main(tag, commit, gh)
    if built_from and built_from != commit:
        raise ReleaseError(f"The Android app was built from {built_from[:7]}, but {tag} is now at {commit[:7]}.")
    _, version_code = tag_versions(tag, gh)
    section = notes_section(gh("git", "show", f"{tag}:RELEASE_NOTES.md"), version)
    if create and release_exists(tag, gh):
        if automatic:
            print(f"Not drafting: a release for {tag} already exists.")
            return None
        raise ReleaseError(f"A release for {tag} already exists.")
    if apk is not None:
        check_apk(apk, gh)
        print(f"{apk.name} is signed with the release key.")
    runs = tag_runs(tag, commit, gh)
    downloads = out / "downloads"
    for name, run_id in runs.items():
        gh("gh", "run", "download", str(run_id), "--repo", REPO, "--dir", str(downloads / str(run_id)))
        print(f"Downloaded {name} (run {run_id}).")
    reports = check_reports(downloads, version)
    print(f"{len(reports)} build reports passed.")
    files = {name: find_one(downloads, folder, name) for name, folder in release_files(version).items()}
    other_deb = find_one(downloads, OTHER_DEB_BUILD, f"local-password_{version}_all.deb")
    check_debs_match(files[f"local-password_{version}_all.deb"], other_deb)
    print("The Ubuntu 22.04 and 24.04 packages unpack to the same files.")
    for path in [*files.values(), other_deb]:
        check_attestation(path, tag, commit, gh)
    print(f"All {len(files) + 1} files are attested for refs/tags/{tag} at {commit[:7]}.")
    staged = out / tag
    staged.mkdir(parents=True, exist_ok=True)
    if apk is not None:
        files[f"LocalPassword-{version}-android.apk"] = apk
    for name, path in files.items():
        shutil.copyfile(path, staged / name)
    sums = write_sums(staged, list(files))
    notes = out / "release-notes.md"
    notes.write_text(release_notes(version, version_code, section), encoding="utf-8")
    print(sums.read_text(encoding="utf-8"), end="")
    if create:
        gh(
            "gh", "release", "create", tag, "--repo", REPO, "--draft", "--verify-tag",
            "--title", f"Local Password {version}", "--notes-file", str(notes),
            *[str(staged / name) for name in sorted(files)], str(sums),
        )
        missing = "" if apk is not None else " Add the Android APK with add-apk, then"
        print(f"Created a draft release for {tag}.{missing} Publish it on GitHub when it looks right.")
    return staged


def apksigner() -> str:
    found = shutil.which("apksigner")
    if found:
        return found
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    tools = sorted(Path(sdk).glob("build-tools/*/apksigner")) if sdk else []
    if not tools:
        raise ReleaseError("apksigner was not found. Put it on PATH or set ANDROID_HOME.")
    return str(tools[-1])


def add_apk(tag: str, apk: Path, gh: Run = run) -> None:
    version = version_of(tag)
    name = f"LocalPassword-{version}-android.apk"
    check_apk(apk, gh)
    if gh("gh", "release", "view", tag, "--repo", REPO, "--json", "isDraft", "--jq", ".isDraft").strip() != "true":
        raise ReleaseError(f"The {tag} release is already published; add-apk only changes a draft.")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        gh("gh", "release", "download", tag, "--repo", REPO, "--pattern", SUMS, "--dir", str(folder))
        shutil.copyfile(apk, folder / name)
        lines = [line for line in (folder / SUMS).read_text(encoding="utf-8").splitlines(keepends=True)
                 if not line.rstrip().endswith(f"  {name}")]
        lines.append(f"{sha256(folder / name)}  {name}\n")
        ordered = sorted(lines, key=lambda line: line.split("  ", 1)[1])
        (folder / SUMS).write_text("".join(ordered), encoding="utf-8", newline="\n")
        gh("gh", "release", "upload", tag, "--repo", REPO, "--clobber", str(folder / name), str(folder / SUMS))
    print(f"Added {name} and its checksum to the {tag} release.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    ready_parser = commands.add_parser("ready", help="check that the tag's builds passed and it has no release")
    ready_parser.add_argument("tag")
    ready_parser.add_argument("--automatic", action="store_true", help="report not-ready instead of failing")
    ready_parser.add_argument("--github-output", type=Path, help="append ready=true|false, tag= and commit= to this file")
    draft_parser = commands.add_parser("draft", help="collect, check, and optionally create the draft release")
    draft_parser.add_argument("tag")
    draft_parser.add_argument("--out", type=Path, required=True)
    draft_parser.add_argument("--apk", type=Path, help="signed Android APK to include")
    draft_parser.add_argument("--commit", default="", help="the commit that APK was built from; the tag must still be there")
    draft_parser.add_argument("--create", action="store_true", help="create the draft release on GitHub")
    draft_parser.add_argument("--automatic", action="store_true", help="skip quietly if the release already exists")
    apk_parser = commands.add_parser("add-apk", help="attach the signed Android APK to the draft release")
    apk_parser.add_argument("tag")
    apk_parser.add_argument("apk", type=Path)
    check_parser = commands.add_parser("check-apk", help="check an APK is signed with the release key")
    check_parser.add_argument("apk", type=Path)
    bundle_parser = commands.add_parser("check-bundle", help="check an app bundle is signed with the key Play expects")
    bundle_parser.add_argument("--upload", action="store_true", help="expect the Play upload key")
    bundle_parser.add_argument("aab", type=Path)
    signing_parser = commands.add_parser("signing-config", help="write the keystore and keystore.properties for CI")
    signing_parser.add_argument("--upload", action="store_true", help="use the ANDROID_UPLOAD_* Play upload key")
    signing_parser.add_argument("keystore", type=Path)
    signing_parser.add_argument("properties", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "ready":
            commit = ready(args.tag, args.automatic)
            if args.github_output:
                with args.github_output.open("a", encoding="utf-8") as output:
                    output.write(f"ready={'true' if commit else 'false'}\n")
                    if commit:
                        output.write(f"tag={args.tag}\ncommit={commit}\n")
        elif args.command == "draft":
            draft(args.tag, args.out, args.create, args.apk, args.automatic, built_from=args.commit)
        elif args.command == "check-apk":
            check_apk(args.apk)
            print(f"{args.apk.name} is signed with the release key.")
        elif args.command == "check-bundle":
            key = check_bundle(args.aab, args.upload)
            print(f"{args.aab.name} is signed with the {key}.")
        elif args.command == "signing-config":
            signing_config(args.keystore, args.properties, secrets=UPLOAD_SIGNING_SECRETS if args.upload else SIGNING_SECRETS)
        else:
            add_apk(args.tag, args.apk)
    except ReleaseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
