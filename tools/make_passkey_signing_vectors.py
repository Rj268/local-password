#!/usr/bin/env python3
"""Regenerate android/vault/src/test/resources/passkey_signing_vectors.json.

tests/test_passkey_signing.py and PasskeySigningTest.kt both check these cases,
so the computer and Android build the same bytes for a passkey: CBOR, COSE keys,
authenticator data, client data, attestation objects and the JSON responses.
Signatures are random, so they are verified, not compared: the file holds one
made by this script (Python) and one made by Java, and each app checks both.

The keys are test keys made from fixed text, never used anywhere else. Review the
printed summary by hand before committing a change to the expected values.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

import passkey_signing as ps  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/passkey_signing_vectors.json"
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551

# Made once with Java's SHA256withECDSA (the way Android signs) over the "signed"
# case below with test key 1; the apps verify it, so a change in how either side
# encodes signatures fails the tests. It stays valid while key 1 and the case don't change.
JAVA_SIGNATURE = (
    "30460221009acd54b6ca427c164cd660522078d8e5511c2d7b9cce775356b5745eae7983000221009fcf07268eb8c40cca"
    "40ce6b5f703d8a39e3973385e0c5af2d29dd8ded325109"
)


def test_key(name: str, curve: ec.EllipticCurve | None = None) -> ec.EllipticCurvePrivateKey:
    scalar = int.from_bytes(hashlib.sha256(f"Local Password passkey {name}".encode()).digest(), "big")
    return ec.derive_private_key(scalar % (P256_ORDER - 1) + 1, curve or ec.SECP256R1())


def pkcs8(key: ec.EllipticCurvePrivateKey) -> str:
    return ps.b64url(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))


def typed(value: object) -> object:
    """A CBOR value in JSON with its type spelled out, so both apps read it the same."""
    if isinstance(value, int):
        return {"int": value}
    if isinstance(value, bytes):
        return {"bytes": value.hex()}
    if isinstance(value, str):
        return {"text": value}
    if isinstance(value, list):
        return {"list": [typed(item) for item in value]}
    if isinstance(value, dict):
        return {"map": [[typed(key), typed(item)] for key, item in value.items()]}
    raise TypeError(value)


def cbor_cases() -> list[dict]:
    values: list[tuple[object, str]] = [
        (0, "zero"), (23, "largest one-byte integer"), (24, "one extra byte"), (255, "largest one extra byte"),
        (256, "two extra bytes"), (65535, "largest two extra bytes"), (65536, "four extra bytes"),
        (4294967296, "eight extra bytes"), (-1, "minus one"), (-7, "ES256"), (-24, "largest one-byte negative"),
        (-25, "negative with one extra byte"), (-257, "negative with two extra bytes"),
        (b"", "empty bytes"), (bytes(range(24)), "24 bytes"), ("", "empty text"), ("none", "text"),
        ("ü€", "non-ASCII text, by UTF-8 length"), ([1, [2, 3]], "nested lists"), ({}, "empty map"),
        ({"fmt": 1, "attStmt": 2, "authData": 3}, "text keys: shorter first"),
        ({-3: 0, "a": 0, 10: 0, 1: 0, -1: 0, 100: 0}, "mixed keys in canonical order"),
    ]
    return [{"value": typed(value), "hex": ps.cbor(value).hex(), "note": note} for value, note in values]


def main() -> None:
    key1, key2 = test_key("test key 1"), test_key("test key 2")
    keys = []
    for name, key in (("key1", key1), ("key2", key2)):
        public = key.public_key()
        keys.append({
            "name": name,
            "private_key": pkcs8(key),
            "x": public.public_numbers().x.to_bytes(32, "big").hex(),
            "y": public.public_numbers().y.to_bytes(32, "big").hex(),
            "spki": ps.spki(public).hex(),
            "cose": ps.cose_key(public).hex(),
        })
    credential = bytes.fromhex("00112233445566778899aabbccddeeff")
    auth_cases = []
    for rp_id, verified, with_credential in (("example.com", False, False), ("example.com", True, False),
                                             ("forum.example", True, True), ("forum.example", False, True)):
        auth_cases.append({
            "rp_id": rp_id,
            "user_verified": verified,
            "credential_id": ps.b64url(credential) if with_credential else None,
            "key": "key1" if with_credential else None,
            "hex": ps.authenticator_data(rp_id, user_verified=verified,
                                         credential_id=credential if with_credential else None,
                                         public_key=key1.public_key() if with_credential else None).hex(),
        })
    challenge = bytes.fromhex("0f1e2d3c4b5a69788796a5b4c3d2e1f0")
    client_cases = []
    for kind, origin, note in ((ps.CREATE, "https://forum.example", "create"),
                               (ps.GET, "https://login.example.com:8443", "sign-in with a port"),
                               (ps.GET, 'https://a"b\\c\n\u0001é', "escaping")):
        client_cases.append({"kind": kind, "challenge": ps.b64url(challenge), "origin": origin,
                             "json": ps.client_data_json(kind, challenge, origin).decode("utf-8"), "note": note})
    passkey = {
        "credential_id": ps.b64url(credential), "rp_id": "forum.example", "rp_name": "Forum",
        "user_handle": "dXNlci0x", "user_name": "me@example.com", "user_display_name": "Me",
        "algorithm": -7, "private_key": pkcs8(key1), "created": "2026-12-01T10:00:00Z", "last_used": "",
    }
    create_data = ps.client_data_json(ps.CREATE, challenge, "https://forum.example")
    get_data = ps.client_data_json(ps.GET, challenge, "https://forum.example")
    registration = ps.registration_response(passkey, create_data, user_verified=True)
    authentication = ps.authentication_response(passkey, get_data, user_verified=False)
    signed_data = ps.authenticator_data("forum.example", user_verified=True)
    signed_hash = hashlib.sha256(get_data).digest()
    python_signature = ps.sign(key1, signed_data, signed_hash)
    # ECDSA signatures are random: keep the ones already in the file while they
    # still verify, so regenerating changes nothing unless the cases changed.
    if OUT.exists():
        old = json.loads(OUT.read_text(encoding="utf-8"))
        kept = next((bytes.fromhex(row["hex"]) for row in old.get("signed", {}).get("signatures", [])
                     if row["made_by"] == "python"), b"")
        if kept and ps.verify(key1.public_key(), signed_data, signed_hash, kept):
            python_signature = kept
        old_auth = old.get("authentication", {}).get("response")
        if old_auth and old.get("authentication", {}).get("client_data") == get_data.decode("utf-8"):
            old_signature = ps.from_b64url(old_auth["response"]["signature"])
            same = {**authentication, "response": {**authentication["response"],
                                                   "signature": old_auth["response"]["signature"]}}
            auth_bytes = ps.from_b64url(authentication["response"]["authenticatorData"])
            if same == old_auth and ps.verify(key1.public_key(), auth_bytes, hashlib.sha256(get_data).digest(),
                                              old_signature):
                authentication = old_auth
    other_curve = test_key("other curve", ec.SECP384R1())
    vectors = {
        "aaguid": ps.AAGUID.hex(),
        "cbor": cbor_cases(),
        "keys": keys,
        "authenticator_data": auth_cases,
        "client_data": client_cases,
        "attestation_object": {
            "auth_data": auth_cases[2]["hex"],
            "hex": ps.attestation_object(bytes.fromhex(auth_cases[2]["hex"])).hex(),
        },
        "passkey": passkey,
        "registration": {"client_data": create_data.decode("utf-8"), "user_verified": True, "response": registration},
        "authentication": {"client_data": get_data.decode("utf-8"), "user_verified": False,
                           "response": authentication},
        "signed": {
            "key": "key1",
            "auth_data": signed_data.hex(),
            "client_data_hash": signed_hash.hex(),
            "signatures": [{"made_by": "python", "hex": python_signature.hex()},
                           *([{"made_by": "java", "hex": JAVA_SIGNATURE}] if JAVA_SIGNATURE else [])],
            "wrong_key": "key2",
        },
        "cannot_sign": [
            {"passkey": {**passkey, "algorithm": -8}, "note": "not ES256"},
            {"passkey": {**passkey, "private_key": pkcs8(other_curve)}, "note": "a P-384 key"},
            {"passkey": {**passkey, "private_key": "bm90LWEta2V5"}, "note": "not a key"},
            {"passkey": {**passkey, "rp_id": ""}, "note": "not a valid passkey"},
        ],
    }
    OUT.write_text(json.dumps(vectors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(vectors['cbor'])} CBOR cases, {len(auth_cases)} authenticator data, "
          f"{len(client_cases)} client data")
    for case in auth_cases:
        print(f"  {case['rp_id']:<14} uv={case['user_verified']!s:<5} flags={case['hex'][64:66]} "
              f"length={len(case['hex']) // 2}")


if __name__ == "__main__":
    main()
