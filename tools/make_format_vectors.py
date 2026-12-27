#!/usr/bin/env python3
"""Regenerate android/vault/src/test/resources/format_vectors.json from the desktop vault code.

Both tests/test_vault_format.py and VaultFormatTest.kt check these vectors, so
the desktop and Android readers agree on docs/VAULT_FORMAT.md. Salts, nonces
and the data key come from a fixed seed instead of os.urandom, which makes the
output reproducible; real vaults always use fresh random bytes.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unicodedata
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import vault_store as app  # noqa: E402
from legacy_vault import legacy_key, seal_legacy  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/format_vectors.json"
N = 2**14
# The largest N readers accept, for a vault a later release may write.
NEXT_N = 2**18
PASSPHRASE = "vector café passphrase"
RECOVERY = "alpha bravo charlie delta echo foxtrot golf hotel"
ENTRIES = [
    app.SavedPassword(
        "Email",
        "Synthetic-Mail-Value-42!",
        username="person@example.com",
        url="https://mail.example.com",
        notes="Line one\nLine two",
        category="Personal",
        favorite=True,
        created="2026-11-01T09:00:00Z",
        modified="2026-11-20T10:30:00Z",
        last_used="2026-11-30T18:45:00Z",
        history=(app.PasswordRevision("Synthetic-Old-Value-1!", "2026-11-20T10:30:00Z"),),
        extras={"totp": "JBSWY3DPEHPK3PXP", "future_field": "kept as written"},
    ),
    app.SavedPassword("Router", "Synthetic-Router-Value-7#", archived=True, category="Home"),
]


class Seeded:
    """Deterministic stand-in for os.urandom."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.counter = 0

    def __call__(self, size: int) -> bytes:
        out = b""
        while len(out) < size:
            out += hashlib.sha256(f"{self.label}:{self.counter}".encode()).digest()
            self.counter += 1
        return out[:size]


def bare_plaintext(items: list[app.SavedPassword]) -> bytes:
    """The bare list of entries, which every release up to 1.36.0 wrote."""
    return json.dumps([app._entry_to_json(item) for item in items], ensure_ascii=False).encode("utf-8")


def seal(label: str, recovery: str | None, n: int = N, encode=app._encode_saved) -> tuple[bytes, app.VaultKey]:
    with (
        tempfile.TemporaryDirectory() as directory,
        patch.object(app.os, "urandom", Seeded(label)),
        patch.object(app, "_encode_saved", encode),
    ):
        if recovery is None:
            material = legacy_key(PASSPHRASE, n=n)
            return seal_legacy(material, ENTRIES), material
        material = app.new_vault_key(PASSPHRASE, recovery, n=n)
        path = Path(directory) / "saved.vault"
        app.write_vault(material, ENTRIES, path, auto_backup=False)
        return path.read_bytes(), material


def entry_json(item: app.SavedPassword) -> dict:
    return {
        "name": item.name,
        "password": item.password,
        "username": item.username,
        "url": item.url,
        "notes": item.notes,
        "category": item.category,
        "favorite": item.favorite,
        "archived": item.archived,
        "created": item.created,
        "modified": item.modified,
        "last_used": item.last_used,
        "history": [{"password": r.password, "replaced_at": r.replaced_at} for r in item.history],
        "extras": dict(item.extras),
    }


def vault_vector(name: str, blob: bytes, material: app.VaultKey, encode=app._encode_saved) -> dict:
    v2 = blob.startswith(app.VAULT_MAGIC_V2)
    header = {
        "magic": blob[:4].decode("ascii"),
        "n": material.n,
        "r": material.r,
        "p": material.p,
        "passphrase_salt": material.salt.hex(),
    }
    if v2:
        header["recovery_salt"] = material.recovery_salt.hex()
    return {
        "name": name,
        "file": blob.hex(),
        "header": header,
        "data_key": material.key.hex(),
        "plaintext": encode(ENTRIES).decode("utf-8"),
        "entries": [entry_json(item) for item in ENTRIES],
    }


def build() -> dict:
    v2, v2_key = seal("lpv2", RECOVERY, encode=bare_plaintext)
    v1, v1_key = seal("lpv1", None, encode=bare_plaintext)
    # What this release writes: the versioned plaintext. N is kept small here so the
    # vectors stay quick; both test suites check separately that new keys use 2^17.
    current, current_key = seal("lpv2-versioned", RECOVERY)
    following, following_key = seal("lpv2-next", RECOVERY, n=NEXT_N)
    wraps = 48
    ciphertext_start = 48 + 2 * app.WRAP_LEN + 12
    return {
        "about": "Synthetic vaults for docs/VAULT_FORMAT.md. Regenerate with python3 tools/make_format_vectors.py.",
        "vaults": [
            vault_vector("lpv2", v2, v2_key, bare_plaintext),
            vault_vector("lpv1", v1, v1_key, bare_plaintext),
            vault_vector("lpv2-versioned", current, current_key),
            vault_vector("lpv2-next", following, following_key),
        ],
        "unlock": [
            {"vault": "lpv2", "secret": PASSPHRASE, "outcome": "opens", "why": "passphrase"},
            {"vault": "lpv2", "secret": unicodedata.normalize("NFD", PASSPHRASE), "outcome": "opens",
             "why": "the same passphrase typed decomposed (NFD)"},
            {"vault": "lpv2", "secret": "  ALPHA bravo  Charlie delta echo foxtrot golf hotel ", "outcome": "opens",
             "why": "recovery key, any case and spacing"},
            {"vault": "lpv2", "secret": "vector cafe passphrase", "outcome": "wrong_secret", "why": "missing accent"},
            {"vault": "lpv2", "secret": "short", "outcome": "wrong_secret", "why": "shorter than any passphrase"},
            {"vault": "lpv1", "secret": PASSPHRASE, "outcome": "opens", "why": "passphrase"},
            {"vault": "lpv1", "secret": RECOVERY, "outcome": "wrong_secret", "why": "LPV1 has no recovery key"},
            {"vault": "lpv2-versioned", "secret": PASSPHRASE, "outcome": "opens",
             "why": "the versioned plaintext, written from 1.37.0"},
            {"vault": "lpv2-versioned", "secret": RECOVERY, "outcome": "opens",
             "why": "the versioned plaintext, written from 1.37.0, by the recovery key"},
            {"vault": "lpv2-next", "secret": RECOVERY, "outcome": "opens",
             "why": "scrypt N = 2^18, the most readers accept, which a later release may write"},
        ],
        "damaged": [
            {"vault": "lpv2", "secret": PASSPHRASE, "flip_byte": len(v2) - 1, "outcome": "damaged",
             "why": "last byte of the authentication tag"},
            {"vault": "lpv2", "secret": PASSPHRASE, "flip_byte": ciphertext_start, "outcome": "damaged",
             "why": "first byte of the entries ciphertext"},
            {"vault": "lpv2", "secret": PASSPHRASE, "flip_byte": 7, "outcome": "damaged",
             "why": "scrypt N becomes 16385, not a power of two"},
            {"vault": "lpv2-next", "secret": PASSPHRASE, "flip_byte": 5, "outcome": "damaged",
             "why": "scrypt N becomes 2^18 + 2^16, not a power of two"},
            {"vault": "lpv2-next", "secret": PASSPHRASE, "set_n": 2**19, "outcome": "damaged",
             "why": "scrypt N = 2^19 is above what readers accept"},
            {"vault": "lpv2", "secret": PASSPHRASE, "flip_byte": 20, "outcome": "wrong_secret",
             "why": "passphrase salt changed, so the derived key is different"},
            {"vault": "lpv2", "secret": RECOVERY, "flip_byte": 40, "outcome": "wrong_secret",
             "why": "recovery salt changed, so the recovery key derives a different key"},
            {"vault": "lpv2", "secret": RECOVERY, "flip_byte": wraps + 20, "outcome": "damaged",
             "why": "the passphrase wrap is part of the entries' associated data"},
            {"vault": "lpv2", "secret": PASSPHRASE, "truncate": ciphertext_start + 15, "outcome": "damaged",
             "why": "too short to hold a tag"},
            {"vault": "lpv1", "secret": PASSPHRASE, "flip_byte": 33, "outcome": "wrong_secret",
             "why": "LPV1 cannot tell a changed nonce from a wrong passphrase"},
        ],
        "plaintext": plaintext_cases(),
    }


def plaintext_cases() -> list[dict]:
    """Decrypted payloads and what a reader makes of them."""
    entry = '{"name": "Email", "password": "Synthetic-Mail-Value-42!"}'
    passkey = (
        '{"credential_id": "c3ludGhldGljLWNyZWQtMQ", "rp_id": "forum.example", "algorithm": -7, '
        '"private_key": "c3ludGhldGljLWtleQ", "user_handle": "dXNlci0x", "user_name": "me"}'
    )
    passkey_only = f'{{"name": "Forum", "password": "", "passkeys": [{passkey}]}}'
    no_key = '{"name": "Forum", "password": "", "passkeys": [{"credential_id": "x"}]}'
    emoji = "\N{KEY}"
    full = f'{{"name": "{emoji * 80}", "password": "p", "username": "{emoji * 200}", "category": "{emoji * 40}"}}'
    longer = f'{{"name": "{"n" * 81}", "password": "p", "username": "{"u" * 201}", "category": "{"c" * 41}"}}'
    return [
        {"plaintext": f"[{entry}]", "outcome": "opens", "names": ["Email"], "why": "the bare list releases up to 1.36.0 wrote"},
        {"plaintext": f'{{"version": 2, "entries": [{entry}], "meta": {{}}}}', "outcome": "opens",
         "names": ["Email"], "why": "the versioned wrapper"},
        {"plaintext": f'{{"version": 2, "entries": [{entry}]}}', "outcome": "opens", "names": ["Email"],
         "why": "meta may be left out"},
        {"plaintext": f'{{"version": 2, "entries": [{entry}], "meta": {{"x": 1}}, "later": true}}',
         "outcome": "opens", "names": ["Email"], "why": "unknown keys are ignored"},
        {"plaintext": f'{{"version": 3, "entries": [{entry}, {passkey_only}], "meta": {{}}}}', "outcome": "opens",
         "names": ["Email", "Forum"], "why": "version 3, written when a login has only a passkey (1.38.0)"},
        {"plaintext": f'{{"version": 3, "entries": [{no_key}]}}', "outcome": "damaged",
         "why": "an empty password needs a valid passkey or a code"},
        {"plaintext": '{"version": 5, "entries": []}', "outcome": "newer", "why": "a version this reader does not know"},
        {"plaintext": '{"version": 4, "entries": [{"name": "A", "password": "", "totp": "JBSWY3DPEHPK3PXP"}]}',
         "outcome": "opens", "names": ["A"], "why": "version 4, written when a login has only a website code (1.40.0)"},
        {"plaintext": f'{{"version": 2, "entries": [{full}]}}', "outcome": "opens", "names": [emoji * 80],
         "why": "fields filled to their limits with emoji, each of which is one character"},
        {"plaintext": f'{{"version": 2, "entries": [{longer}]}}', "outcome": "opens", "names": ["n" * 81],
         "why": "a field over its limit does not keep the vault closed"},
        {"plaintext": '{"version": 1, "entries": []}', "outcome": "damaged", "why": "version 1 is the bare list"},
        {"plaintext": '{"entries": []}', "outcome": "damaged", "why": "no version"},
        {"plaintext": '{"version": "2", "entries": []}', "outcome": "damaged", "why": "version is not a number"},
        {"plaintext": '{"version": 2.5, "entries": []}', "outcome": "damaged", "why": "version is not a whole number"},
        {"plaintext": '{"version": 2}', "outcome": "damaged", "why": "no entries"},
        {"plaintext": '{"version": 2, "entries": {}}', "outcome": "damaged", "why": "entries is not a list"},
        {"plaintext": '{"version": 2, "entries": [], "meta": []}', "outcome": "damaged", "why": "meta is not an object"},
        {"plaintext": '"text"', "outcome": "damaged", "why": "neither a list nor a wrapper"},
    ]


def render(vectors: dict) -> str:
    return json.dumps(vectors, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    OUT.write_text(render(build()), encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")
