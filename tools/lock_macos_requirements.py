#!/usr/bin/env python3
"""Refresh the hashes in packaging/macos/build-requirements.txt from PyPI.

Edit a `name==version` line to change a version, then run this. It keeps every
pin and replaces each package's hashes with those of the sdist and the macOS or
pure-Python wheels PyPI lists for that exact version. Dependabot does the same
in its weekly pull requests; this is for changes made by hand.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

LOCK = Path(__file__).resolve().parents[1] / "packaging" / "macos" / "build-requirements.txt"
PIN = re.compile(r"^([A-Za-z0-9_.-]+)==([A-Za-z0-9_.]+)")


def usable(file: dict) -> bool:
    name = file["filename"]
    return file["packagetype"] == "sdist" or "macosx" in name or name.endswith("-none-any.whl")


def hashes(name: str, version: str) -> list[str]:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as response:
        files = json.load(response)["urls"]
    found = sorted({file["digests"]["sha256"] for file in files if usable(file) and not file.get("yanked")})
    if not found:
        raise SystemExit(f"PyPI lists no macOS or source files for {name} {version}.")
    return found


def main() -> None:
    lines = LOCK.read_text(encoding="utf-8").splitlines()
    header = lines[: next(i for i, line in enumerate(lines) if PIN.match(line))]
    pins = [PIN.match(line).groups() for line in lines if PIN.match(line)]
    blocks = []
    for name, version in pins:
        found = hashes(name, version)
        print(f"{name}=={version}: {len(found)} file(s)", file=sys.stderr)
        blocks.append(f"{name}=={version} \\\n" + " \\\n".join(f"    --hash=sha256:{value}" for value in found))
    LOCK.write_text("\n".join(header) + "\n" + "\n".join(blocks) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
