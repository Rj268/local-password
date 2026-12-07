"""Write LPV1 vaults, for test fixtures and format vectors only.

Local Password reads LPV1 (the format before recovery keys) but no longer writes
it: write_vault refuses a key without a recovery key. Tests that check the upgrade
from LPV1 build their files here, with the same layout docs/VAULT_FORMAT.md gives.
"""

from __future__ import annotations

import json
import os
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import vault_store as app  # noqa: E402



def legacy_key(passphrase: str, *, n: int = app.SCRYPT_N) -> app.VaultKey:
    """An LPV1 key: the passphrase-derived key itself, with no recovery key."""
    app.require_passphrase(passphrase)
    salt = os.urandom(16)
    phrase = unicodedata.normalize("NFC", passphrase)
    return app.VaultKey(app._derive_key(phrase, salt, n, app.SCRYPT_R, app.SCRYPT_P), salt, n, app.SCRYPT_R, app.SCRYPT_P)


def seal_legacy(material: app.VaultKey, items: list[app.SavedPassword]) -> bytes:
    header = (
        app.VAULT_MAGIC
        + material.n.to_bytes(4, "big")
        + material.r.to_bytes(4, "big")
        + material.p.to_bytes(4, "big")
        + material.salt
    )
    nonce = os.urandom(12)
    # LPV1 predates the versioned wrapper: its plaintext was always the bare list.
    plaintext = json.dumps([app._entry_to_json(item) for item in items], ensure_ascii=False).encode("utf-8")
    return header + nonce + app.AESGCM(material.key).encrypt(nonce, plaintext, header)


def write_legacy(material: app.VaultKey, items: list[app.SavedPassword], path: Path | None = None) -> Path:
    path = app.vault_path() if path is None else path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(seal_legacy(material, items))
    return path
