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

import password_app as app  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/format_vectors.json"
N = 2**14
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


def seal(label: str, recovery: str | None) -> tuple[bytes, app.VaultKey]:
    with tempfile.TemporaryDirectory() as directory, patch.object(app.os, "urandom", Seeded(label)):
        material = app.new_vault_key(PASSPHRASE, recovery, n=N)
        path = app.write_vault(material, ENTRIES, Path(directory) / "saved.vault", auto_backup=False)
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


def vault_vector(name: str, blob: bytes, material: app.VaultKey) -> dict:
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
        "plaintext": app._encode_saved(ENTRIES).decode("utf-8"),
        "entries": [entry_json(item) for item in ENTRIES],
    }


def build() -> dict:
    v2, v2_key = seal("lpv2", RECOVERY)
    v1, v1_key = seal("lpv1", None)
    wraps = 48
    ciphertext_start = 48 + 2 * app.WRAP_LEN + 12
    return {
        "about": "Synthetic vaults for docs/VAULT_FORMAT.md. Regenerate with python3 tools/make_format_vectors.py.",
        "vaults": [vault_vector("lpv2", v2, v2_key), vault_vector("lpv1", v1, v1_key)],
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
        ],
        "damaged": [
            {"vault": "lpv2", "secret": PASSPHRASE, "flip_byte": len(v2) - 1, "outcome": "damaged",
             "why": "last byte of the authentication tag"},
            {"vault": "lpv2", "secret": PASSPHRASE, "flip_byte": ciphertext_start, "outcome": "damaged",
             "why": "first byte of the entries ciphertext"},
            {"vault": "lpv2", "secret": PASSPHRASE, "flip_byte": 7, "outcome": "damaged",
             "why": "scrypt N becomes 16385, not a power of two"},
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
    }


def render(vectors: dict) -> str:
    return json.dumps(vectors, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    OUT.write_text(render(build()), encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")
