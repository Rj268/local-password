#!/usr/bin/env python3
"""Pin the Android build's plugins and libraries to exact files.

Usage: lock_gradle_packages.py [GRADLE OPTION...]

Gradle refuses a plugin or library whose SHA-256 is not in android/gradle/verification-metadata.xml.
This runs every task that the builds and tests use and writes that list again. Run it after changing
a version in android/. Dependabot does not update the list, so the "Gradle package lock" workflow
runs this for its pull requests and offers the new file.

It stops when a file differs from the one listed before under the same version: a published version
never changes, so find out why before trusting such a file.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path

ANDROID = Path(__file__).resolve().parents[1] / "android"
METADATA = ANDROID / "gradle/verification-metadata.xml"
TASKS = (
    ":vault:test", ":app:testDebugUnitTest", ":app:lintDebug", ":app:assembleRelease", ":app:bundleRelease",
    ":app:assemblePreview", ":app:assembleDebug", ":app:assembleDebugAndroidTest", ":vault:koverHtmlReport",
    ":vault:koverLog", ":vault:koverVerify", ":app:koverHtmlReportDebug", ":app:koverLogDebug", "ktlintCheck",
)
COMPONENTS = re.compile(r"<components>.*</components>|<components/>", re.S)
COMPONENT = re.compile(r'<component group="([^"]+)" name="([^"]+)" version="([^"]+)">(.*?)</component>', re.S)
FILE = re.compile(r'<artifact name="([^"]+)">\s*<sha256 value="([0-9a-f]{64})"')
# Each computer loads its own system's copy of this program, and a build only sees that one.
AAPT2 = "https://dl.google.com/dl/android/maven2/com/android/tools/build/aapt2"
AAPT2_JARS = re.compile(r'( *<artifact name="aapt2-([\w.-]+)-(?:linux|osx|windows)\.jar">.*?</artifact>\n)+', re.S)


def files(text: str) -> dict[tuple[str, ...], str]:
    """Every listed file (group, name, version, file) with its SHA-256."""
    return {(*component.groups()[:3], name): digest
            for component in COMPONENT.finditer(text) for name, digest in FILE.findall(component[4])}


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def with_every_system(text: str, fetch: Callable[[str], bytes] = download) -> str:
    """List aapt2 for Linux, macOS and Windows."""
    def jars(found: re.Match[str]) -> str:
        version, listed = found[2], dict(FILE.findall(found[0]))
        entries = []
        for system in ("linux", "osx", "windows"):
            name = f"aapt2-{version}-{system}.jar"
            digest = listed.get(name) or hashlib.sha256(fetch(f"{AAPT2}/{version}/{name}")).hexdigest()
            entries.append(f'         <artifact name="{name}">\n'
                           f'            <sha256 value="{digest}" origin="Google\'s Maven repository"/>\n'
                           "         </artifact>\n")
        return "".join(entries)

    return AAPT2_JARS.sub(jars, text)


def changed_files(before: str, after: str) -> list[str]:
    old, new = files(before), files(after)
    return [":".join(file) for file in sorted(old.keys() & new.keys()) if old[file] != new[file]]


def main(options: list[str]) -> None:
    before = METADATA.read_text(encoding="utf-8")
    after = before
    try:
        METADATA.write_text(COMPONENTS.sub("<components/>", before), encoding="utf-8", newline="\n")
        # Gradle's cache hides some files that a computer without one downloads, such as a release build's.
        subprocess.run(["./gradlew", "--console=plain", "--refresh-dependencies", "--write-verification-metadata", "sha256",
                        "-PallowUnsigned", *options, *TASKS], cwd=ANDROID, check=True)
        written = with_every_system(METADATA.read_text(encoding="utf-8"))
        if changed := changed_files(before, written):
            raise SystemExit("Changed without a new version, so the list was left as it was:\n" + "\n".join(changed))
        after = written
    finally:
        METADATA.write_text(after, encoding="utf-8", newline="\n")
    print(f"{len(files(after))} files are pinned in {METADATA}.")


if __name__ == "__main__":
    main(sys.argv[1:])
