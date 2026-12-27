"""Checks that every text the iPhone app shows has a Spanish translation.

Xcode writes the strings it finds in the Swift code to .stringsdata files during a build
(SWIFT_EMIT_LOC_STRINGS). This reads them from the build folder and compares them with
ios/App/Shared/Localizable.xcstrings.

Usage: python3 tools/check_ios_strings.py BUILD_FOLDER
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

CATALOG = Path(__file__).resolve().parent.parent / "ios/App/Shared/Localizable.xcstrings"
LANGUAGES = ("es",)


def found_keys(build: Path) -> set[str]:
    keys: set[str] = set()
    for path in build.rglob("*.stringsdata"):
        if "LocalPasswordUITests" in str(path) or "LocalPasswordTests" in str(path):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for table, entries in data.get("tables", {}).items():
            if table == "Localizable":
                keys.update(entry["key"] for entry in entries)
    return keys


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    keys = found_keys(Path(argv[1]))
    if not keys:
        print("No .stringsdata files found: build the app first.")
        return 1
    strings = json.loads(CATALOG.read_text(encoding="utf-8"))["strings"]
    missing = []
    for key in sorted(keys):
        for language in LANGUAGES:
            localization = strings.get(key, {}).get("localizations", {}).get(language, {})
            plural = localization.get("variations", {}).get("plural", {})
            units = [form.get("stringUnit", {}) for form in plural.values()] or [localization.get("stringUnit", {})]
            if any(unit.get("state") != "translated" or not unit.get("value") for unit in units):
                missing.append(f"{language}: {key!r}")
    print(f"{len(keys)} strings in the app code.")
    if missing:
        print("Missing translations (add them to Localizable.xcstrings):")
        print("\n".join(missing))
        return 1
    print("Every string has a translation.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
