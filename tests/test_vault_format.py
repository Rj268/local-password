"""The vault file format in docs/VAULT_FORMAT.md, checked against the vectors Android also reads."""

from __future__ import annotations

import json
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

import password_app as app

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "android/vault/src/test/resources"
sys.path.insert(0, str(ROOT / "tools"))

import make_format_vectors  # noqa: E402

VECTORS = json.loads((RESOURCES / "format_vectors.json").read_text(encoding="utf-8"))
VAULTS = {vault["name"]: vault for vault in VECTORS["vaults"]}


def outcome(secret: str, blob: bytes) -> str:
    try:
        app.open_vault_bytes(secret, blob)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("That passphrase"):
            return "wrong_secret"
        if "damaged" in message or "could not be verified" in message:
            return "damaged"
        raise
    return "opens"


def scrypt(secret: str, salt: bytes, header: dict) -> bytes:
    return Scrypt(salt=salt, length=32, n=header["n"], r=header["r"], p=header["p"]).derive(secret.encode("utf-8"))


class VaultFormatTests(unittest.TestCase):
    def test_vectors_match_what_the_desktop_writes_today(self) -> None:
        current = make_format_vectors.render(make_format_vectors.build())
        self.assertEqual((RESOURCES / "format_vectors.json").read_text(encoding="utf-8"), current)

    def test_layout_follows_the_spec(self) -> None:
        for name, vault in VAULTS.items():
            with self.subTest(vault=name):
                blob = bytes.fromhex(vault["file"])
                header = vault["header"]
                self.assertEqual(blob[:4], header["magic"].encode("ascii"))
                self.assertEqual([int.from_bytes(blob[i:i + 4], "big") for i in (4, 8, 12)],
                                 [header["n"], header["r"], header["p"]])
                self.assertEqual(blob[16:32].hex(), header["passphrase_salt"])
                plaintext = len(vault["plaintext"].encode("utf-8"))
                if header["magic"] == "LPV2":
                    self.assertEqual(blob[32:48].hex(), header["recovery_salt"])
                    self.assertEqual(len(blob), 48 + 60 + 60 + 12 + plaintext + 16)
                else:
                    self.assertEqual(len(blob), 32 + 12 + plaintext + 16)

    def test_spec_alone_decrypts_every_vector(self) -> None:
        """Only scrypt and AES-GCM, as the spec describes them; no Local Password code."""
        for name, vault in VAULTS.items():
            with self.subTest(vault=name):
                blob = bytes.fromhex(vault["file"])
                header = vault["header"]
                passphrase = unicodedata.normalize("NFC", make_format_vectors.PASSPHRASE)
                salt = bytes.fromhex(header["passphrase_salt"])
                if header["magic"] == "LPV1":
                    key = scrypt(passphrase, salt, header)
                    plain = AESGCM(key).decrypt(blob[32:44], blob[44:], blob[:32])
                else:
                    fixed = blob[:48]
                    wraps = blob[48:168]
                    keys = []
                    for secret, salt_hex, wrap in (
                        (passphrase, header["passphrase_salt"], wraps[:60]),
                        (make_format_vectors.RECOVERY, header["recovery_salt"], wraps[60:]),
                    ):
                        kek = scrypt(secret, bytes.fromhex(salt_hex), header)
                        keys.append(AESGCM(kek).decrypt(wrap[:12], wrap[12:], fixed))
                    self.assertEqual(keys[0], keys[1])
                    key = keys[0]
                    plain = AESGCM(key).decrypt(blob[168:180], blob[180:], fixed + wraps)
                self.assertEqual(key.hex(), vault["data_key"])
                self.assertEqual(plain.decode("utf-8"), vault["plaintext"])
                self.assertEqual(json.loads(plain), json.loads(vault["plaintext"]))

    def test_desktop_reads_the_entries(self) -> None:
        for name, vault in VAULTS.items():
            with self.subTest(vault=name):
                _key, items = app.open_vault_bytes(make_format_vectors.PASSPHRASE, bytes.fromhex(vault["file"]))
                self.assertEqual([make_format_vectors.entry_json(item) for item in items], vault["entries"])

    def test_unlock_outcomes(self) -> None:
        for case in VECTORS["unlock"]:
            with self.subTest(why=case["why"], vault=case["vault"]):
                self.assertEqual(outcome(case["secret"], bytes.fromhex(VAULTS[case["vault"]]["file"])), case["outcome"])

    def test_damaged_files(self) -> None:
        for case in VECTORS["damaged"]:
            with self.subTest(why=case["why"]):
                blob = bytearray.fromhex(VAULTS[case["vault"]]["file"])
                if "flip_byte" in case:
                    blob[case["flip_byte"]] ^= 1
                if "truncate" in case:
                    del blob[case["truncate"]:]
                if "set_n" in case:
                    blob[4:8] = case["set_n"].to_bytes(4, "big")
                self.assertEqual(outcome(case["secret"], bytes(blob)), case["outcome"])

    def test_plaintext_layouts(self) -> None:
        for case in VECTORS["plaintext"]:
            with self.subTest(why=case["why"]):
                try:
                    items = app._decode_saved(case["plaintext"].encode("utf-8"))
                except ValueError as exc:
                    got = "newer" if str(exc) == app.newer_vault_message() else "damaged"
                    self.assertIn(got, ("newer", "damaged"))
                    if got == "damaged":
                        self.assertEqual(str(exc), "The vault file is damaged.")
                else:
                    got = "opens"
                    self.assertEqual([item.name for item in items], case["names"])
                self.assertEqual(got, case["outcome"])

    def test_new_keys_use_n_2_17_and_saves_write_the_versioned_wrapper(self) -> None:
        recovery = app.new_recovery_key()
        material = app.new_vault_key("correct horse battery staple", recovery)
        self.assertEqual(material.n, 2**17)
        written = json.loads(app._encode_saved([app.SavedPassword("A", "b")]))
        self.assertEqual(written, {"version": 2, "entries": [{"name": "A", "password": "b"}], "meta": {}})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            app.write_vault(material, [app.SavedPassword("A", "b")], path, auto_backup=False)
            blob = path.read_bytes()
            self.assertEqual(int.from_bytes(blob[4:8], "big"), 2**17)
            for secret in ("correct horse battery staple", recovery):
                opened, items = app.open_vault(secret, path)
                self.assertEqual(opened.n, 2**17)
                self.assertEqual([item.name for item in items], ["A"])
            self.assertEqual(json.loads(app.same_key_bytes(blob, material)), written)

    def test_an_existing_vault_keeps_its_n_until_its_secrets_change(self) -> None:
        # The recovery key is not stored, so a save cannot re-derive its wrap at a new N.
        recovery = app.new_recovery_key()
        older = app.new_vault_key("correct horse battery staple", recovery, n=2**15)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            app.write_vault(older, [app.SavedPassword("A", "b")], path, auto_backup=False)
            opened, items = app.open_vault("correct horse battery staple", path)
            app.write_vault(opened, items + [app.SavedPassword("C", "d")], path, auto_backup=False)
            self.assertEqual(int.from_bytes(path.read_bytes()[4:8], "big"), 2**15)
            self.assertEqual(app.open_vault(recovery, path)[0].n, 2**15)
            changed, _shown = app.change_vault_credentials(items, "a new passphrase here", path=path)
            self.assertEqual(changed.n, 2**17)
            self.assertEqual(int.from_bytes(path.read_bytes()[4:8], "big"), 2**17)

    def test_the_largest_accepted_n_is_2_18(self) -> None:
        self.assertEqual(app.MAX_READ_SCRYPT_N, 2**18)
        self.assertEqual(VAULTS["lpv2-next"]["header"]["n"], app.MAX_READ_SCRYPT_N)

    def test_vault_sealed_on_android_opens_on_desktop(self) -> None:
        blob = (RESOURCES / "android.vault").read_bytes()
        self.assertTrue(blob.startswith(app.VAULT_MAGIC_V2))
        for secret in (make_format_vectors.PASSPHRASE, make_format_vectors.RECOVERY):
            with self.subTest(secret=secret[:6]):
                _key, items = app.open_vault_bytes(secret, blob)
                self.assertEqual([make_format_vectors.entry_json(item) for item in items], VAULTS["lpv2"]["entries"])
