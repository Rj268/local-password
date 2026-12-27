#!/usr/bin/env python3
"""Write THIRD_PARTY_NOTICES.txt for a desktop build.

    third_party_notices.py OUT [--msys2 PREFIX --pacman-info FILE] [--homebrew FORMULA ...] [--conda PREFIX]
                               [--debian-bundle DIR] [--debian PACKAGE ...]

The Windows ZIP and the macOS DMG bundle a Python runtime, Python packages,
and native libraries (GTK, GLib, cairo, OpenSSL, ...). Their licences ask for
their notices to travel with the binaries. This collects, from the build
environment itself:

- the Python runtime's licence;
- every installed Python distribution, with its licence files;
- on Windows, every MSYS2 UCRT64 package listed in ``pacman -Qi`` output
  (``--pacman-info``), with the licence files MSYS2 installs under
  ``PREFIX/share/licenses``;
- on macOS (``--homebrew gtk+3 ...``), the named Homebrew formulae and their
  dependencies, with the licence files in each keg;
- for the Intel macOS 12 build (``--conda PREFIX``), every conda package in
  that environment, from its ``conda-meta`` records;
- for the Linux AppImage, the Debian or Ubuntu package of every shared library
  in a built bundle (``--debian-bundle DIR``) plus any named packages
  (``--debian``), with each package's ``copyright`` file.

Missing licence files are listed as missing rather than failing the build;
the package name, version, and declared licence are always written.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import sysconfig
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

LICENSE_NAMES = ("LICENSE", "LICENCE", "COPYING", "COPYRIGHT", "NOTICE", "AUTHORS")
MAX_FILE_BYTES = 256 * 1024
RULE = "=" * 78

Run = Callable[[list[str]], str]


@dataclass
class Component:
    name: str
    version: str
    license: str
    source: str
    files: list[Path] = field(default_factory=list)


def run(command: list[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def is_license_file(path: Path) -> bool:
    stem = path.name.upper()
    return any(stem.startswith(name) for name in LICENSE_NAMES)


def python_runtime() -> Component:
    stdlib = Path(sysconfig.get_paths()["stdlib"])
    files = [path for path in (stdlib / "LICENSE.txt", stdlib / "LICENSE") if path.is_file()][:1]
    return Component("Python", platform.python_version(), "PSF-2.0", "https://www.python.org/", files)


def first(dist: metadata.Distribution, key: str) -> str:
    values = dist.metadata.get_all(key) or []
    return str(values[0]) if values else ""


def source_url(dist: metadata.Distribution) -> str:
    """The project's source or home page, preferring a labelled source link."""
    labelled = {}
    for entry in dist.metadata.get_all("Project-URL") or []:
        label, _, url = entry.partition(", ")
        labelled[label.strip().lower()] = url.strip()
    for label in ("source", "source code", "repository", "code", "homepage", "home"):
        if labelled.get(label):
            return labelled[label]
    return first(dist, "Home-page") or next(iter(labelled.values()), "")


def python_distributions(distributions: Iterable[metadata.Distribution] | None = None) -> list[Component]:
    found: dict[str, Component] = {}
    for dist in metadata.distributions() if distributions is None else distributions:
        name = first(dist, "Name") or "unknown"
        if name.lower() in found:
            continue
        declared = first(dist, "License-Expression") or first(dist, "License") or ""
        if not declared or len(declared) > 120:  # Some packages paste the whole text here.
            classifiers = [c.split(" :: ")[-1] for c in dist.metadata.get_all("Classifier") or [] if c.startswith("License ::")]
            declared = ", ".join(classifiers) or ("see below" if declared else "not declared")
        files = []
        for entry in dist.files or []:
            path = Path(str(dist.locate_file(entry)))
            if is_license_file(path) and path.is_file():
                files.append(path)
        found[name.lower()] = Component(name, dist.version, declared, source_url(dist), sorted(set(files)))
    return [found[key] for key in sorted(found)]


def msys2_packages(prefix: Path, pacman_info: str) -> list[Component]:
    """Every package of this MSYS2 environment in `pacman -Qi` output, such as mingw-w64-ucrt-x86_64-gtk3."""
    package_prefix = {"ucrt64": "mingw-w64-ucrt-x86_64-", "mingw64": "mingw-w64-x86_64-",
                      "clang64": "mingw-w64-clang-x86_64-"}.get(prefix.name.lower(), "mingw-w64-ucrt-x86_64-")
    components = []
    for block in pacman_info.replace("\r\n", "\n").split("\n\n"):
        fields: dict[str, str] = {}
        key = ""
        for line in block.splitlines():
            if " : " in line and not line.startswith(" "):
                key, value = (part.strip() for part in line.split(" : ", 1))
                fields[key] = value
            elif key:
                fields[key] += " " + line.strip()
        name = fields.get("Name", "")
        if not name.startswith(package_prefix):
            continue
        short = name[len(package_prefix):]
        folder = prefix / "share" / "licenses" / short
        files = sorted(path for path in folder.rglob("*") if path.is_file()) if folder.is_dir() else []
        components.append(Component(name, fields.get("Version", ""), fields.get("Licenses", "not declared"),
                                    fields.get("URL", ""), files))
    return sorted(components, key=lambda component: component.name)


def homebrew_formulae(formulae: list[str], runner: Run = run) -> list[Component]:
    """The named formulae and everything they depend on, as installed."""
    names = set(formulae) | set(runner(["brew", "deps", "--installed", "--union", *formulae]).split())
    info = json.loads(runner(["brew", "info", "--json=v2", *sorted(names)]))
    components = []
    for formula in info.get("formulae", []):
        installed = formula.get("installed") or [{}]
        version = installed[-1].get("version", "")
        keg = Path(runner(["brew", "--prefix", formula["full_name"]]).strip()).resolve()
        files = sorted(path for path in keg.iterdir() if path.is_file() and is_license_file(path)) if keg.is_dir() else []
        components.append(Component(formula["full_name"], version, formula.get("license") or "not declared",
                                    formula.get("homepage") or "", files))
    return sorted(components, key=lambda component: component.name)


def conda_packages(prefix: Path) -> list[Component]:
    """Every package installed in a conda environment."""
    components = []
    for record in sorted((prefix / "conda-meta").glob("*.json")):
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        components.append(Component(data.get("name", record.stem), data.get("version", ""),
                                    data.get("license") or "not declared", data.get("url") or ""))
    return sorted(components, key=lambda component: component.name)


LIBRARY_FOLDERS = ("/usr/lib/x86_64-linux-gnu", "/lib/x86_64-linux-gnu", "/usr/lib", "/lib")


def debian_packages(bundle: Path | None, names: list[str], runner: Run = run) -> list[Component]:
    """The dpkg packages that installed the bundle's shared libraries, and the named packages."""
    packages = set(names)
    if bundle is not None:
        libraries = sorted({path.name for path in bundle.rglob("*.so*") if path.is_file()})
        sources = [str(Path(folder) / name) for name in libraries for folder in LIBRARY_FOLDERS if (Path(folder) / name).exists()]
        for start in range(0, len(sources), 200):
            try:
                found = runner(["dpkg", "-S", *sources[start:start + 200]])
            except subprocess.CalledProcessError as error:
                found = error.output or ""
            for line in found.splitlines():
                if ": " in line:
                    packages.update(part.strip().split(":")[0] for part in line.split(": ", 1)[0].split(","))
    components = []
    for package in sorted(packages):
        fields = runner(["dpkg-query", "-W", "-f", "${Version}\\t${Homepage}", package]).split("\t")
        copyright_file = Path("/usr/share/doc") / package / "copyright"
        components.append(Component(package, fields[0], "see the copyright file below",
                                    fields[1] if len(fields) > 1 else "",
                                    [copyright_file] if copyright_file.is_file() else []))
    return components


def render(sections: list[tuple[str, list[Component]]]) -> str:
    lines = [
        "Third-party notices for Local Password",
        "",
        "Local Password itself is released under the MIT License (LICENSE). This",
        "build also contains the software listed below, each under its own licence.",
        "The EFF large wordlist is used under CC BY 3.0 US (eff_large_wordlist.LICENSE.txt).",
        "The words for the strength estimate (common_words.txt) come from zxcvbn (MIT) and zxcvbn-ts",
        "(MIT, with OpenSubtitles data under ODC-BY 1.0); see common_words.LICENSE.txt.",
        "The Public Suffix List (public_suffixes.txt) is used under the Mozilla Public License 2.0",
        "(public_suffixes.LICENSE.txt); its source is https://publicsuffix.org/list/.",
        "Source code for every component is available from the address listed with it.",
        "",
    ]
    for title, components in sections:
        lines += [RULE, title, RULE, ""]
        for component in components:
            lines.append(f"{component.name} {component.version}".rstrip())
            lines.append(f"  Licence: {component.license}")
            if component.source:
                lines.append(f"  Source: {component.source}")
            if not component.files:
                lines.append("  (No licence file was installed with this package.)")
            lines.append("")
        lines.append("")
    lines += [RULE, "Licence texts", RULE, ""]
    for _title, components in sections:
        for component in components:
            for path in component.files:
                try:
                    data = path.read_bytes()[:MAX_FILE_BYTES]
                except OSError:
                    continue
                lines += [f"----- {component.name}: {path.name} -----", data.decode("utf-8", "replace").rstrip(), ""]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--msys2", type=Path, metavar="PREFIX", help="MSYS2 environment prefix, such as C:/msys64/ucrt64")
    parser.add_argument("--pacman-info", type=Path, metavar="FILE", help="saved output of pacman -Qi")
    parser.add_argument("--homebrew", nargs="+", metavar="FORMULA", help="Homebrew formulae the build bundles")
    parser.add_argument("--conda", type=Path, metavar="PREFIX", help="conda environment the build bundles")
    parser.add_argument("--debian-bundle", type=Path, metavar="DIR", help="built bundle whose shared libraries came from dpkg packages")
    parser.add_argument("--debian", nargs="+", default=[], metavar="PACKAGE", help="dpkg packages the build bundles")
    args = parser.parse_args(argv)
    sections = [("Python runtime", [python_runtime()]), ("Python packages", python_distributions())]
    if args.msys2:
        if not args.pacman_info:
            parser.error("--msys2 needs --pacman-info")
        info = args.pacman_info.read_text(encoding="utf-8", errors="replace")
        sections.append(("MSYS2 packages (GTK and native libraries)", msys2_packages(args.msys2, info)))
    if args.homebrew:
        sections.append(("Homebrew packages (GTK and native libraries)", homebrew_formulae(args.homebrew)))
    if args.conda:
        sections.append(("conda packages (GTK and native libraries)", conda_packages(args.conda)))
    if args.debian_bundle or args.debian:
        sections.append(("Ubuntu packages (GTK and native libraries)", debian_packages(args.debian_bundle, args.debian)))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(sections), encoding="utf-8")
    count = sum(len(components) for _title, components in sections)
    print(f"Wrote notices for {count} components to {args.out}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
