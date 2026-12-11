#!/usr/bin/env python3
"""Regenerate android/vault/src/test/resources/passkey_format_vectors.json from passkeys.py.

Both tests/test_passkeys.py and PasskeysTest.kt check these cases, so the
desktop and Android rules for stored passkeys agree. Review the printed
results by hand before committing a change to the expected values.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import passkeys  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/passkey_format_vectors.json"


def key(credential: str, **fields) -> dict:
    """A synthetic passkey: the key bytes are placeholder text, not a real key."""
    return {
        "credential_id": credential,
        "rp_id": "forum.example",
        "rp_name": "Forum",
        "user_handle": "dXNlci0x",
        "user_name": "me@example.com",
        "user_display_name": "Me",
        "algorithm": -7,
        "private_key": "c3ludGhldGljLWtleQ",
        "created": "2026-12-01T10:00:00Z",
        "last_used": "",
        **fields,
    }


def valid_cases() -> list[dict]:
    good = key("Y3JlZC0x")
    rows = [
        (good, "a complete ES256 passkey"),
        ({k: v for k, v in good.items() if k not in ("rp_name", "user_name", "user_display_name", "created", "last_used", "user_handle")},
         "only the required fields"),
        (key("Y3JlZC0x", algorithm=-8), "another algorithm is kept and listed"),
        (key("Y3JlZC0x", extra={"later": True}), "unknown fields are allowed"),
        ({**good, "credential_id": ""}, "empty credential_id"),
        ({**good, "credential_id": "a+b/c="}, "credential_id is not base64url"),
        ({k: v for k, v in good.items() if k != "private_key"}, "no private key"),
        ({**good, "private_key": "a b"}, "private key is not base64url"),
        ({**good, "rp_id": ""}, "empty rp_id"),
        ({**good, "rp_id": "Forum.Example"}, "rp_id in upper case"),
        ({**good, "rp_id": "forum.example:443"}, "rp_id with a port"),
        ({**good, "rp_id": "https://forum.example"}, "rp_id with a scheme"),
        ({**good, "algorithm": "-7"}, "algorithm as text"),
        ({**good, "algorithm": True}, "algorithm as true"),
        ({**good, "algorithm": -7.5}, "algorithm not a whole number"),
        ({**good, "user_handle": "a b"}, "user_handle is not base64url"),
        ({**good, "user_name": "two\nlines"}, "user_name on two lines"),
        ({**good, "user_display_name": "x" * 201}, "user_display_name longer than 200"),
        ({**good, "last_used": 5}, "last_used not text"),
        ("Y3JlZC0x", "not an object"),
    ]
    return [{"why": why, "passkey": value, "valid": passkeys.is_valid(value)} for value, why in rows]


def list_cases() -> list[dict]:
    one, two = key("Y3JlZC0x"), key("Y3JlZC0y")
    rows = [
        ({"passkeys": [one, two]}, "two passkeys"),
        ({"passkeys": [one, {"credential_id": "bad"}, two]}, "a malformed passkey is skipped"),
        ({"passkeys": [one, key("Y3JlZC0x", user_name="other")]}, "a repeated credential_id keeps the first"),
        ({"passkeys": one}, "not a list"),
        ({}, "no passkeys key"),
    ]
    return [
        {"why": why, "extras": extras,
         "credential_ids": [p["credential_id"] for p in passkeys.passkeys_of(extras)]}
        for extras, why in rows
    ]


def passkey_only_cases() -> list[dict]:
    one = key("Y3JlZC0x")
    rows = [
        ({"name": "Forum", "password": "", "passkeys": [one]}, "empty password and a passkey"),
        ({"name": "Forum", "password": "secret", "passkeys": [one]}, "a password and a passkey"),
        ({"name": "Forum", "password": "", "passkeys": [{"credential_id": "Y3JlZC0x"}]}, "only a malformed passkey"),
        ({"name": "Forum", "password": "secret"}, "a password only"),
    ]
    return [{"why": why, "entry": entry, "passkey_only": passkeys.entry_is_passkey_only(entry)} for entry, why in rows]


def merge_cases() -> list[dict]:
    one, two = key("Y3JlZC0x"), key("Y3JlZC0y", created="2026-12-01T09:00:00Z")
    gone = {"credential_id": "Y3JlZC0x", "deleted_at": "2026-12-02T10:00:00Z"}
    rows = [
        ([{"passkeys": [one]}, {"passkeys": [two]}], "the union, ordered by created"),
        ([{"passkeys": [one]}, {"passkeys": [key("Y3JlZC0x", user_name="renamed", last_used="2026-12-03T10:00:00Z")]}],
         "the same passkey comes from the first version, with the latest last_used"),
        ([{"passkeys": [two], "passkeys_deleted": [gone]}, {"passkeys": [one, two]}],
         "a deletion on one device removes the passkey everywhere"),
        ([{"passkeys": [one, two]}, {"passkeys": [two], "passkeys_deleted": [gone]}],
         "a deletion wins even from a version that lost"),
        ([{"passkeys_deleted": [gone]}, {"passkeys_deleted": [{**gone, "deleted_at": "2026-12-04T10:00:00Z"}]}],
         "deletion records keep the latest time"),
        ([{"passkeys": [one], "passkeys_deleted": [gone]}], "a deleted passkey is not brought back"),
        ([{"passkeys": [one]}, {}], "a version without passkeys removes nothing"),
    ]
    return [{"why": why, "versions": versions, "expect": passkeys.merge_extras(versions)} for versions, why in rows]


def delete_cases() -> list[dict]:
    one, two = key("Y3JlZC0x"), key("Y3JlZC0y")
    rows = [
        ({"passkeys": [one, two], "totp": "JBSWY3DPEHPK3PXP"}, "Y3JlZC0x", "deleting one of two keeps the other and other extras"),
        ({"passkeys": [one]}, "Y3JlZC0x", "deleting the last one leaves only the record"),
        ({"passkeys": [two], "passkeys_deleted": [{"credential_id": "Y3JlZC0x", "deleted_at": "2026-12-01T00:00:00Z"}]},
         "Y3JlZC0y", "records add up"),
    ]
    now = "2026-12-05T10:00:00Z"
    return [
        {"why": why, "extras": extras, "credential_id": credential, "now": now,
         "expect": passkeys.without_passkey(extras, credential, now)}
        for extras, credential, why in rows
    ]


def build() -> dict:
    return {
        "valid": valid_cases(),
        "lists": list_cases(),
        "passkey_only": passkey_only_cases(),
        "merge": merge_cases(),
        "delete": delete_cases(),
    }


def main() -> int:
    vectors = build()
    for section, rows in vectors.items():
        for row in rows:
            result = {k: v for k, v in row.items() if k in ("valid", "credential_ids", "passkey_only", "expect")}
            print(section, "|", row["why"], "|", json.dumps(result, ensure_ascii=False)[:200])
    OUT.write_text(json.dumps(vectors, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
