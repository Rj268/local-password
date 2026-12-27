#!/usr/bin/env python3
"""Refresh the hashes in a build-requirements.txt lock file from PyPI.

Usage: lock_build_requirements.py macos|appimage [--only NAME...]

Edit a `name==version` line to change a version, then run this. It keeps every
pin and replaces each package's hashes with those of the sdist, the pure-Python
wheels and the platform wheels PyPI lists for that exact version: macOS wheels for
packaging/macos, x86_64 manylinux wheels for packaging/appimage. Dependabot does
the same in its weekly pull requests; this is for changes made by hand.

--only prints the pins of the named packages, unchanged. The Intel Mac builds install
PyInstaller that way, because their other packages come from conda-forge.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "macos": lambda name: "macosx" in name,
    "appimage": lambda name: "manylinux" in name and name.endswith("_x86_64.whl"),
}
PIN = re.compile(r"^([A-Za-z0-9_.-]+)==([A-Za-z0-9_.]+)")


def lock_file(target: str) -> Path:
    return ROOT / "packaging" / target / "build-requirements.txt"


def usable(file: dict, target: str = "macos") -> bool:
    name = file["filename"]
    return file["packagetype"] == "sdist" or name.endswith("-none-any.whl") or TARGETS[target](name)


def hashes(name: str, version: str, target: str = "macos") -> list[str]:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as response:
        files = json.load(response)["urls"]
    found = sorted({file["digests"]["sha256"] for file in files if usable(file, target) and not file.get("yanked")})
    if not found:
        raise SystemExit(f"PyPI lists no {target} or source files for {name} {version}.")
    return found


def pinned(target: str, names: list[str]) -> str:
    """The lines of [target]'s lock file for [names]."""
    blocks = re.split(r"\n(?=[A-Za-z])", lock_file(target).read_text(encoding="utf-8").rstrip("\n"))
    found = {match[1].lower(): block for block in blocks if (match := PIN.match(block))}
    return "\n".join(found[name.lower()] for name in names) + "\n"


def main(arguments: list[str]) -> None:
    if len(arguments) > 2 and arguments[0] in TARGETS and arguments[1] == "--only":
        print(pinned(arguments[0], arguments[2:]), end="")
        return
    if len(arguments) != 1 or arguments[0] not in TARGETS:
        raise SystemExit(__doc__)
    target = arguments[0]
    lock = lock_file(target)
    lines = lock.read_text(encoding="utf-8").splitlines()
    header = lines[: next(i for i, line in enumerate(lines) if PIN.match(line))]
    pins = [match.groups() for line in lines if (match := PIN.match(line))]
    blocks = []
    for name, version in pins:
        found = hashes(name, version, target)
        print(f"{name}=={version}: {len(found)} file(s)", file=sys.stderr)
        blocks.append(f"{name}=={version} \\\n" + " \\\n".join(f"    --hash=sha256:{value}" for value in found))
    lock.write_text("\n".join(header) + "\n" + "\n".join(blocks) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
