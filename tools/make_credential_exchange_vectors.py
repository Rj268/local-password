"""Write credential_exchange_vectors.json: CXF import and export cases all three apps check.

Run from the repository root:
    python3 tools/make_credential_exchange_vectors.py

The keys are test keys made from fixed text, never used anywhere else. The rules are in
docs/CREDENTIAL_EXCHANGE.md; credential_exchange.py is the reference.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, ed25519  # noqa: E402

import credential_exchange as cx  # noqa: E402
import passkeys  # noqa: E402
from vault_model import SavedPassword  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/credential_exchange_vectors.json"
NOW = "2026-12-21T12:00:00Z"
NOW_SECONDS = 1797854400
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def p256_key(name: str) -> str:
    scalar = int.from_bytes(hashlib.sha256(f"Local Password exchange {name}".encode()).digest(), "big")
    key = ec.derive_private_key(scalar % (P256_ORDER - 1) + 1, ec.SECP256R1())
    return cx.b64url(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))


def ed25519_key(name: str) -> str:
    key = ed25519.Ed25519PrivateKey.from_private_bytes(hashlib.sha256(name.encode()).digest())
    return cx.b64url(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))


def field(value: str, kind: str = "string") -> dict:
    return {"fieldType": kind, "value": value}


def login(user: str, password: str) -> dict:
    return {"type": "basic-auth", "username": field(user), "password": field(password, "concealed-string")}


def passkey(rp_id: str, user: str, key: str, credential: str = "Y3JlZC0x") -> dict:
    return {"type": "passkey", "credentialId": credential, "rpId": rp_id, "username": user,
            "userDisplayName": user.split("@")[0].title(), "userHandle": "dXNlci0x", "key": key}


def header(*items: dict, major: int = 1) -> dict:
    return {"version": {"major": major, "minor": 0}, "exporterRpId": "example.com",
            "exporterDisplayName": "Example Manager", "timestamp": NOW_SECONDS,
            "accounts": [{"id": "YWNjb3VudA", "username": "", "email": "", "collections": [], "items": list(items)}]}


def item(title: str, *credentials: dict, **more: object) -> dict:
    return {"id": cx.b64url(title.encode() or b"none"), "title": title, "credentials": list(credentials), **more}


def entry_json(entry: SavedPassword) -> dict:
    return {
        "name": entry.name, "password": entry.password, "username": entry.username, "url": entry.url,
        "notes": entry.notes, "category": entry.category, "favorite": entry.favorite,
        "created": entry.created, "modified": entry.modified, "extras": entry.extras,
    }


def import_case(name: str, document: dict | str) -> dict:
    text = document if isinstance(document, str) else json.dumps(document)
    case: dict = {"name": name, "input": text}
    try:
        result = cx.read_exchange(text, NOW)
    except ValueError as exc:
        message = str(exc)
        case["error"] = "version" if "newer" in message else "too_many" if "more than" in message else "unreadable"
        return case
    case["items"] = [entry_json(e) for e in result.items]
    case["skipped"] = [[s.title, s.reason] for s in result.skipped]
    case["renamed"] = [list(pair) for pair in result.renamed]
    case["not_kept"] = dict(result.not_kept)
    return case


def import_cases() -> list[dict]:
    key = p256_key("one")
    other = p256_key("two")
    return [
        import_case("a login with its website, notes, tag, favourite and times", header(item(
            "Bank", login("ana@example.com", "s3cret!"), {"type": "note", "content": field("PIN is elsewhere")},
            scope={"urls": ["https://bank.example.com", "https://m.bank.example.com"], "androidApps": []},
            tags=["Money", "Family"], favorite=True, creationAt=1700000000, modifiedAt=1760000000))),
        import_case("a passkey without a password keeps the passkey and names the site", header(item(
            "Example", passkey("example.com", "ana@example.com", key)))),
        import_case("a password, passkey and two-step codes in one item", header(item(
            "Mail", login("ana", "pw-1"), passkey("mail.example.com", "ana@example.com", other, "Y3JlZC0y"),
            {"type": "totp", "secret": "JBSWY3DPEHPK3PXP", "period": 30, "digits": 6, "algorithm": "sha1"},
            {"type": "totp", "secret": "JBSWY3DPEHPK3PXP", "period": 30, "digits": 6, "algorithm": "sha1"}))),
        import_case("a two-step code with other settings is kept as an otpauth link", header(item(
            "Shop", login("ana", "pw-2"),
            {"type": "totp", "secret": "jbswy3dpehpk3pxp", "period": 60, "digits": 8, "algorithm": "sha256"}))),
        import_case("cards, notes alone and unknown types are counted, not kept", header(
            item("Card", {"type": "credit-card", "number": field("4111111111111111")}),
            item("Thoughts", {"type": "note", "content": field("just a note")}),
            item("Odd", login("u", "pw-3"), {"type": "something-new", "x": 1}))),
        import_case("a login without a password is left out", header(item("Empty", login("ana", "")))),
        import_case("a password on several lines is left out", header(item("Lines", login("ana", "a\nb")))),
        import_case("repeated titles are numbered", header(
            item("Same", login("a", "pw-a")), item("same", login("b", "pw-b")), item("Same", login("c", "pw-c")))),
        import_case("only P-256 passkeys are kept", header(item(
            "Keys", login("ana", "pw-4"), passkey("keys.example.com", "ana", ed25519_key("ed")),
            passkey("keys.example.com", "ana", "bm90LWEta2V5", "Y3JlZC0z")))),
        import_case("an item without a title is named after its website, or numbered", header(
            item("", login("a", "pw-5"), scope={"urls": ["https://untitled.example.com"], "androidApps": []}),
            item("  ", login("b", "pw-6")))),
        import_case("times in the future or not numbers become the import time", header(item(
            "Later", login("a", "pw-7"), creationAt=NOW_SECONDS + 3 * 86400, modifiedAt="yesterday"))),
        import_case("the same passkey twice in one item is kept once", header(item(
            "Twice", passkey("twice.example.com", "ana", key), passkey("twice.example.com", "ana", key)))),
        import_case("a newer major version is refused", header(item("X", login("a", "b")), major=2)),
        import_case("text that is not JSON is refused", "not json"),
        import_case("JSON without accounts is refused", {"version": {"major": 1, "minor": 0}}),
        import_case("nesting deeper than 64 levels is refused", '{"version": {"major": 1}, "accounts": [' + "[" * 63 + "]" * 63 + "]}"),
        import_case("brackets inside text do not count as nesting", header(item("[" * 70, login("a", "pw-8")))),
    ]


def export_cases() -> list[dict]:
    key = p256_key("export")
    entries = [
        SavedPassword("Bank", "s3cret!", username="ana@example.com", url="https://bank.example.com",
                      notes="PIN is elsewhere", category="Money", favorite=True,
                      created="2023-11-14T22:13:20Z", modified="2025-10-09T08:53:20Z"),
        SavedPassword("Example", "", username="ana@example.com", url="https://example.com",
                      created="2026-01-01T00:00:00Z", modified="2026-01-01T00:00:00Z",
                      extras={passkeys.PASSKEYS_KEY: [{
                          "credential_id": "Y3JlZC0x", "rp_id": "example.com", "rp_name": "Example",
                          "user_handle": "dXNlci0x", "user_name": "ana@example.com", "user_display_name": "Ana",
                          "algorithm": passkeys.ES256, "private_key": key, "created": "2026-01-01T00:00:00Z",
                          "last_used": ""}]}),
        SavedPassword("Mail", "pw-1", extras={"totp": "otpauth://totp/?secret=JBSWY3DPEHPK3PXP&digits=8"},
                      archived=True),
        # A passkey needs only its ID, website, algorithm and key (passkeys.is_valid).
        SavedPassword("No user handle", "", url="https://bare.example.com",
                      created="2026-01-01T00:00:00Z", modified="2026-01-01T00:00:00Z",
                      extras={passkeys.PASSKEYS_KEY: [{
                          "credential_id": "Y3JlZC00", "rp_id": "bare.example.com",
                          "algorithm": passkeys.ES256, "private_key": key}]}),
    ]
    out = cx.export_header(entries, b"local-account-01", NOW)
    back = cx.read_exchange(json.dumps(out), NOW)
    return [{
        "name": "every entry, archived ones too, with passkeys and two-step codes, also a passkey without a user handle",
        "account_id": cx.b64url(b"local-account-01"),
        "entries": [{**entry_json(e), "archived": e.archived} for e in entries],
        "header": out,
        "read_back": [entry_json(e) for e in back.items],
    }]


def main() -> None:
    vectors = {
        "comment": "Credential Exchange Format cases: see docs/CREDENTIAL_EXCHANGE.md. Made by "
                   "tools/make_credential_exchange_vectors.py; test keys only.",
        "now": NOW,
        "imports": import_cases(),
        "exports": export_cases(),
    }
    OUT.write_text(json.dumps(vectors, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
