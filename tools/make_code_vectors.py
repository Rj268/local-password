#!/usr/bin/env python3
"""Regenerate android/vault/src/test/resources/code_vectors.json from website_codes.py and sign_in.py.

tests/test_website_codes.py, WebsiteCodesTest.kt and WebsiteCodesTests.swift
check these cases, so all three apps read QR codes and choose logins the same
way. Review the printed results by hand before committing a change to the
expected values. The keys are made up.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import sign_in  # noqa: E402
import website_codes as codes  # noqa: E402
from vault_model import SavedPassword  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/code_vectors.json"
KEY = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
OTHER = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
THIRD = "MFRGGZDFMZTWQ2LKNNWG23TPOBYXE43U"


def _setup(setup: codes.CodeSetup) -> dict:
    return {"stored": setup.stored, "issuer": setup.issuer, "account": setup.account}


def _read(text: str) -> dict:
    try:
        found = codes.read_setup(text)
    except ValueError as exc:
        return {"error": str(exc)}
    if isinstance(found, codes.Export):
        return {"export": {"setups": [_setup(s) for s in found.setups], "skipped": found.skipped,
                           "batch_id": found.batch_id, "index": found.index, "size": found.size}}
    return {"setup": _setup(found)}


def _varint(value: int) -> bytes:
    value &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _field(number: int, value: int | bytes | str) -> bytes:
    if isinstance(value, int):
        return _varint(number << 3) + _varint(value)
    raw = value.encode() if isinstance(value, str) else value
    return _varint(number << 3 | 2) + _varint(len(raw)) + raw


def _code(secret: str, name: str = "", issuer: str = "", algorithm: int = 1, digits: int = 1, kind: int = 2) -> bytes:
    row = _field(1, base64.b32decode(secret + "=" * (-len(secret) % 8)))
    if name:
        row += _field(2, name)
    if issuer:
        row += _field(3, issuer)
    return row + _field(4, algorithm) + _field(5, digits) + _field(6, kind)


def export_link(rows: list[bytes], size: int = 1, index: int = 0, batch: int = 1234, extra: bytes = b"") -> str:
    payload = b"".join(_field(1, row) for row in rows) + _field(2, 1) + _field(3, size) + _field(4, index) + _field(5, batch)
    return "otpauth-migration://offline?data=" + quote(base64.b64encode(payload + extra).decode(), safe="")


def read_cases() -> list[dict]:
    github = _code(KEY, "GitHub:alexmorgan-dev", "GitHub")
    many = [github, _code(OTHER, "alex@example.com", "Email"), _code(THIRD, "Bank:alex.morgan")]
    rows = [
        (f"otpauth://totp/GitHub:alexmorgan-dev?secret={KEY}&issuer=GitHub", "a site's usual link"),
        (f"otpauth://totp/GitHub%3Aalexmorgan-dev?secret={KEY}&issuer=GitHub", "the colon may be escaped"),
        (f"otpauth://totp/Example%20Co:%20alex%40example.com?secret={KEY}", "the site's name only in the label, with a space"),
        (f"otpauth://totp/alex@example.com?secret={KEY}&issuer=Example+Co", "a plus sign is a space in the issuer"),
        (f"otpauth://totp/Old:alex@example.com?secret={KEY}&issuer=New%20Name", "the issuer wins over the label"),
        (f"otpauth://totp/alex+two@example.com?secret={KEY}", "a plus sign stays in the account, and there may be no site name"),
        (f"otpauth://totp/?secret={KEY}", "no names at all"),
        (f"otpauth://totp?secret={KEY}", "no label at all"),
        (f"OTPAUTH://TOTP/Bank:alex?SECRET={KEY}&ISSUER=Bank&DIGITS=8&PERIOD=60&ALGORITHM=SHA256", "upper case, and other settings"),
        (f"otpauth://totp/Two%0ALines:alex%00?secret={KEY}", "line breaks and control characters become spaces"),
        (f"otpauth://totp/Caf%C3%A9:mar%C3%ADa?secret={KEY}", "accents"),
        (f"otpauth://totp/{'n' * 90}:{'a' * 10}?secret={KEY}", "a long name is cut"),
        (f"otpauth://totp/50%25%ZZ:alex%?secret={KEY}&issuer=100%", "broken escapes are kept as written"),
        (f"otpauth://totp/A%FFB:alex?secret={KEY}", "bytes that are not text"),
        (f"  {KEY.lower()} ", "a typed key"),
        ("jbsw y3dp-ehpk 3pxp", "a typed key in groups"),
        ("", "nothing"),
        ("https://example.com", "a web address"),
        ("WIFI:S:home;T:WPA;P:secret;;", "a Wi-Fi QR code"),
        ("FIDO:/13086400838107303667332719012595115747821895775708323189557153075146383351399743589971313508078026948312026786722471666005727649643501784024544726574771401798171307406596245", "a passkey QR code"),
        (f"otpauth://hotp/Bank:alex?secret={KEY}&counter=0", "counter-based"),
        ("otpauth://totp/Bank:alex?issuer=Bank", "a link without a key"),
        (f"otpauth://totp/Bank:alex?secret={KEY}&digits=5", "five digits"),
        (f"otpauth://totp/{'x' * 600}?secret={KEY}", "too long to keep"),
        (export_link([github]), "Google Authenticator, one code"),
        (export_link(many, size=2, index=1, batch=-77), "Google Authenticator, the second of two QR codes"),
        (export_link([_code(KEY, "Bank:alex", "Bank", algorithm=2, digits=2)]), "eight digits and SHA256"),
        (export_link([_code(KEY, "alex", "Bank", algorithm=0, digits=0, kind=0)]), "unspecified settings are the usual ones"),
        (export_link([github, _code(KEY, "alex", "Bank", kind=1), _code(KEY, "alex", "Bank", algorithm=4)]),
         "counter-based and MD5 codes are left out and counted"),
        (export_link([_code("JBSWY3DPEHPK3PX", "alex", "Bank")]), "a key too short to be safe is left out"),
        (export_link([_code(KEY, "Work: alex", "Bank")]), "a label that is not the site's name stays in the account"),
        (export_link([github], extra=_field(9, "later")), "unknown fields are ignored"),
        (export_link([github]).replace("%2B", "+").replace("%2F", "/").replace("%3D", "="), "unescaped base64"),
        (export_link([]), "an export with no codes"),
        (export_link([github], size=2, index=2), "an index outside the export"),
        ("otpauth-migration://offline?data=AAAA", "damaged data"),
        ("otpauth-migration://offline?data=CgU%3D", "data cut short"),
        ("otpauth-migration://offline", "no data"),
    ]
    return [{"why": why, "text": text, "expect": _read(text)} for text, why in rows]


def _item(row: dict) -> SavedPassword:
    return SavedPassword(row["name"], row.get("password", "secret"), username=row.get("username", ""), url=row.get("url", ""),
                         archived=row.get("archived", False), extras=row.get("extras", {}))


def match_cases() -> list[dict]:
    github = {"name": "GitHub", "username": "alexmorgan-dev", "url": "https://github.com/login"}
    rows = [
        ([github, {"name": "Bank"}], ("GitHub", "alexmorgan-dev"), "same name and account"),
        ([{"name": "Code", "url": "https://www.github.com"}, {"name": "Bank"}], ("GitHub", "x"), "the web address"),
        ([{"name": "Mail", "url": "accounts.google.com"}], ("Google", "x"), "part of the web address"),
        ([{"name": "github.com"}], ("GitHub", ""), "a login named after the address"),
        ([{"name": "Hub", "url": "https://github.com"}], ("github.com", ""), "the site's name is an address"),
        ([{"name": "GitHub Work", "username": "work"}, {"name": "GitHub Home", "username": "home"}], ("GitHub", "home"),
         "the account decides between two"),
        ([{"name": "GitHub Work"}, {"name": "GitHub Home"}], ("GitHub", "x"), "a toss-up suggests nothing"),
        ([{"name": "GitHub Work"}, {"name": "GitHub"}], ("GitHub", "x"), "the exact name wins"),
        ([{"name": "Amazon"}], ("Amazon Web Services", "x"), "a shorter name is another site"),
        ([{"name": "Bank", "username": "alex@example.com"}], ("Email", "alex@example.com"), "the account alone is not enough"),
        ([{"name": "Bank", "username": "alex@example.com"}], ("", "alex@example.com"), "no site name"),
        ([{**github, "archived": True}], ("GitHub", "alexmorgan-dev"), "archived logins are left out"),
        ([{"name": "GitHub", "extras": {"kind": "recovery_words"}}], ("GitHub", ""), "recovery words are left out"),
        ([{"name": "Router", "url": "http://192.168.1.1"}], ("192", ""), "a numeric address has no name"),
        ([{"name": "Cafe\u0301"}, {"name": "Other"}], ("Café", ""), "accents typed either way"),
    ]
    cases = []
    for items, (issuer, account), why in rows:
        setup = codes.CodeSetup(KEY, issuer, account)
        saved = [_item(row) for row in items]
        best = codes.suggested(saved, setup)
        cases.append({"why": why, "items": items, "issuer": issuer, "account": account,
                      "suggested": best.name if best else None, "order": [item.name for item in codes.logins_for(saved, setup)],
                      "new_name": codes.new_login_name(saved, setup)})
    return cases


def place_cases() -> list[dict]:
    items = [
        {"name": "GitHub", "username": "alexmorgan-dev", "url": "https://github.com"},
        {"name": "Email", "username": "other@example.com"},
        {"name": "Bank", "extras": {"totp": THIRD}},
        {"name": "Shop"},
    ]
    setups = [
        (KEY, "GitHub", "alexmorgan-dev"), (OTHER, "Email", "alex@example.com"), (THIRD, "Bank", "alex"),
        (f"otpauth://totp/Shop:a?secret={KEY[:16]}", "Shop", "a"), (f"otpauth://totp/Shop:b?secret={OTHER[:16]}", "Shop", "b"),
        (KEY, "GitHub", "again"), (OTHER[:24], "", ""),
    ]
    found = codes.place_all([_item(row) for row in items], [codes.CodeSetup(*row) for row in setups])
    return [{
        "why": "one of each", "items": items, "setups": [_setup(codes.CodeSetup(*row)) for row in setups],
        "expect": [{"stored": p.setup.stored, "name": p.name, "is_new": p.is_new, "already": p.already} for p in found],
    }]


def level_cases() -> list[dict]:
    passkey = {"credential_id": "Y3JlZC0x", "rp_id": "forum.example", "algorithm": -7, "private_key": "c3ludGhldGljLWtleQ"}
    rows = [
        ([{"name": "A", "password": "x", "totp": KEY}], "a password and a code"),
        ([{"name": "A", "password": "", "passkeys": [passkey]}], "only a passkey"),
        ([{"name": "A", "password": "", "passkeys": [passkey], "totp": KEY}], "a passkey and a code"),
        ([{"name": "A", "password": "", "totp": KEY}], "only a code"),
        ([{"name": "A", "password": "", "totp": "not readable"}], "only a code this version cannot read"),
        ([{"name": "A", "password": "", "passkeys": [passkey]}, {"name": "B", "password": "", "totp": KEY}], "one of each"),
        ([], "an empty vault"),
    ]
    return [{"why": why, "entries": entries, "level": sign_in.file_level(entries)} for entries, why in rows]


def build() -> dict:
    return {
        "_comment": "Made by tools/make_code_vectors.py. The keys are made up.",
        "read": read_cases(), "match": match_cases(), "place": place_cases(), "level": level_cases(),
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(OUT.relative_to(ROOT))
