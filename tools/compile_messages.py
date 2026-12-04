#!/usr/bin/env python3
"""Build locale/<language>/LC_MESSAGES/local-password.mo from each po/<language>.po.

Run from the repository root: python3 tools/compile_messages.py
Pass --check to exit 1 when a committed .mo file is missing or out of date instead
of writing it. Only the standard library is used, so no gettext tools need to be
installed. The .mo files are committed so the app shows its translations when run
from source, and every package copies the locale folder as it is.
"""

from __future__ import annotations

import argparse
import ast
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PO_DIR = ROOT / "po"
LOCALE_DIR = ROOT / "locale"
DOMAIN = "local-password"


def _unquote(line: str) -> str:
    text = ast.literal_eval(line)
    if not isinstance(text, str):
        raise ValueError(f"not a string: {line}")
    return text


def read_po(path: Path) -> dict[str, str]:
    """Message id to translation. Plural ids and forms are joined with NUL, as in a .mo file.

    Entries marked fuzzy or left untranslated are skipped, so English shows for them.
    """
    messages: dict[str, str] = {}
    fields: dict[str, str] = {}
    current = ""
    fuzzy = False

    def finish() -> None:
        nonlocal fuzzy
        if "msgid" in fields and not fuzzy:
            key = fields["msgid"]
            if "msgid_plural" in fields:
                key += "\0" + fields["msgid_plural"]
                forms = [fields[name] for name in sorted(f for f in fields if f.startswith("msgstr["))]
                value = "\0".join(forms)
                if all(forms):
                    messages[key] = value
            elif fields.get("msgstr"):
                messages[key] = fields["msgstr"]
        fields.clear()
        fuzzy = False

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            finish()
            continue
        if line.startswith("#,") and "fuzzy" in line:
            fuzzy = True
            continue
        if line.startswith("#"):
            continue
        if line.startswith('"'):
            fields[current] += _unquote(line)
            continue
        keyword, _space, rest = line.partition(" ")
        if keyword == "msgid" and "msgid" in fields:
            finish()
        current = keyword
        fields[current] = _unquote(rest)
    finish()
    return messages


def mo_bytes(messages: dict[str, str]) -> bytes:
    """A GNU .mo catalog, little-endian, without a hash table (gettext does not need one)."""
    keys = sorted(messages)
    ids = b""
    strs = b""
    offsets = []
    for key in keys:
        source = key.encode("utf-8")
        target = messages[key].encode("utf-8")
        offsets.append((len(ids), len(source), len(strs), len(target)))
        ids += source + b"\0"
        strs += target + b"\0"
    count = len(keys)
    key_table = 7 * 4
    value_table = key_table + count * 8
    ids_start = value_table + count * 8
    strs_start = ids_start + len(ids)
    header = struct.pack("<7I", 0x950412DE, 0, count, key_table, value_table, 0, ids_start)
    key_entries = b"".join(struct.pack("<2I", length, ids_start + offset) for offset, length, _o, _l in offsets)
    value_entries = b"".join(
        struct.pack("<2I", length, strs_start + offset) for _o, _l, offset, length in offsets
    )
    return header + key_entries + value_entries + ids + strs


def target_for(po: Path) -> Path:
    return LOCALE_DIR / po.stem / "LC_MESSAGES" / f"{DOMAIN}.mo"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail when a .mo file is out of date")
    args = parser.parse_args(argv)
    stale = []
    for po in sorted(PO_DIR.glob("*.po")):
        data = mo_bytes(read_po(po))
        target = target_for(po)
        if args.check:
            if not target.is_file() or target.read_bytes() != data:
                stale.append(target.relative_to(ROOT))
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(f"Wrote {target.relative_to(ROOT)}")
    if stale:
        print("Out of date; run python3 tools/compile_messages.py:", *stale, sep="\n  ", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
