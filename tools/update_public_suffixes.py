#!/usr/bin/env python3
"""Refresh public_suffixes.txt from the Public Suffix List.

The passkey site check (passkey_sites.py, PasskeySites.kt) needs to know which
domain endings are shared by unrelated owners, such as co.uk or github.io, so
that a website can never use a passkey for one of them. This reads Mozilla's
Public Suffix List and writes the rules, one per line, with internationalised
names in their xn-- (punycode) form so both apps compare plain ASCII. The
output keeps the Mozilla Public License 2.0, whose text is in
public_suffixes.LICENSE.txt.

    python3 tools/update_public_suffixes.py                         # download
    python3 tools/update_public_suffixes.py public_suffix_list.dat  # saved copy

Writes the file at the repository root and the copy in the Android assets.
Nothing in the apps downloads the list: it ships with each release.
"""

from __future__ import annotations

import datetime
import sys
import urllib.request
from pathlib import Path

SOURCE = "https://publicsuffix.org/list/public_suffix_list.dat"
ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = (ROOT / "public_suffixes.txt", ROOT / "android/app/src/main/assets/public_suffixes.txt")
MIN_RULES = 5000


def ascii_label(label: str) -> str:
    if label.isascii():
        return label
    return "xn--" + label.encode("punycode").decode("ascii")


def ascii_rule(rule: str) -> str:
    exception = rule.startswith("!")
    labels = [ascii_label(label) for label in rule.lstrip("!").lower().split(".")]
    return ("!" if exception else "") + ".".join(labels)


def rules(text: str) -> list[str]:
    found: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        rule = ascii_rule(line.split()[0])
        if rule not in found:
            found.append(rule)
    return found


def render(found: list[str], retrieved: str) -> str:
    header = [
        "# Public suffix rules for the passkey site check, from the Public Suffix List",
        f"# (https://publicsuffix.org/list/) as of {retrieved}.",
        "# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0;",
        "# see public_suffixes.LICENSE.txt or https://mozilla.org/MPL/2.0/.",
        "# Changed from the original only in form: comments removed and internationalised",
        "# names written as xn-- labels. Made by tools/update_public_suffixes.py.",
    ]
    return "\n".join(header + found) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        text = Path(argv[1]).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(SOURCE, timeout=60) as response:
            text = response.read().decode("utf-8")
    found = rules(text)
    if len(found) < MIN_RULES:
        print(f"Only {len(found)} rules found; refusing to replace the list.", file=sys.stderr)
        return 1
    output = render(found, datetime.date.today().isoformat())
    for path in OUTPUTS:
        path.write_text(output, encoding="utf-8")
    print(f"Wrote {len(found)} rules to {', '.join(str(path.relative_to(ROOT)) for path in OUTPUTS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
