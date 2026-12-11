"""Passkey signing: the same cases PasskeySigningTest.kt checks on Android."""

from __future__ import annotations

import copy
import hashlib
import json
import unittest
from pathlib import Path

import passkey_signing as ps
import passkeys

VECTORS = json.loads(
    (Path(__file__).resolve().parent.parent / "android/vault/src/test/resources/passkey_signing_vectors.json")
    .read_text(encoding="utf-8"))


def value(typed: dict) -> object:
    """A CBOR value written in the vectors with its type spelled out."""
    if "int" in typed:
        return typed["int"]
    if "bytes" in typed:
        return bytes.fromhex(typed["bytes"])
    if "text" in typed:
        return typed["text"]
    if "list" in typed:
        return [value(item) for item in typed["list"]]
    return {value(key): value(item) for key, item in typed["map"]}


def key(name: str) -> dict:
    return next(row for row in VECTORS["keys"] if row["name"] == name)


def passkey_with(private_key: str) -> dict:
    return {**VECTORS["passkey"], "private_key": private_key}


class VectorTests(unittest.TestCase):
    def test_cbor_matches_android(self):
        self.assertGreaterEqual(len(VECTORS["cbor"]), 20)
        for case in VECTORS["cbor"]:
            self.assertEqual(case["hex"], ps.cbor(value(case["value"])).hex(), case["note"])
        for bad in (True, None, 1.5):
            with self.assertRaises(ps.PasskeyError):
                ps.cbor(bad)

    def test_aaguid_is_the_shared_one(self):
        self.assertEqual(VECTORS["aaguid"], ps.AAGUID.hex())

    def test_public_keys_and_cose_keys(self):
        for case in VECTORS["keys"]:
            public = ps.private_key_of(passkey_with(case["private_key"])).public_key()
            self.assertEqual(case["spki"], ps.spki(public).hex(), case["name"])
            self.assertEqual(case["cose"], ps.cose_key(public).hex(), case["name"])
            numbers = public.public_numbers()
            self.assertEqual(case["x"], numbers.x.to_bytes(32, "big").hex())
            self.assertEqual(case["y"], numbers.y.to_bytes(32, "big").hex())

    def test_authenticator_data(self):
        for case in VECTORS["authenticator_data"]:
            public = None
            if case["key"]:
                public = ps.private_key_of(passkey_with(key(case["key"])["private_key"])).public_key()
            credential = ps.from_b64url(case["credential_id"]) if case["credential_id"] else None
            made = ps.authenticator_data(case["rp_id"], user_verified=case["user_verified"], credential_id=credential,
                                         public_key=public)
            self.assertEqual(case["hex"], made.hex(), case["rp_id"])
        attestation = VECTORS["attestation_object"]
        self.assertEqual(attestation["hex"], ps.attestation_object(bytes.fromhex(attestation["auth_data"])).hex())
        with self.assertRaises(ps.PasskeyError):
            ps.authenticator_data("a.example", user_verified=False, credential_id=b"x")

    def test_flags(self):
        cases = {case["rp_id"] + str(case["user_verified"]) + str(bool(case["key"])): bytes.fromhex(case["hex"])[32]
                 for case in VECTORS["authenticator_data"]}
        self.assertEqual(0x19, cases["example.comFalseFalse"], "present, backup eligible, backed up")
        self.assertEqual(0x1D, cases["example.comTrueFalse"], "and user verified")
        self.assertEqual(0x5D, cases["forum.exampleTrueTrue"], "and a new credential")
        for case in VECTORS["authenticator_data"]:
            self.assertEqual("00000000", case["hex"][66:74], "the counter is always 0")

    def test_client_data(self):
        for case in VECTORS["client_data"]:
            made = ps.client_data_json(case["kind"], ps.from_b64url(case["challenge"]), case["origin"])
            self.assertEqual(case["json"], made.decode("utf-8"), case["note"])
            parsed = json.loads(made)
            self.assertEqual((case["kind"], case["origin"], False), (parsed["type"], parsed["origin"], parsed["crossOrigin"]))
        with self.assertRaises(ps.PasskeyError):
            ps.client_data_json("payment.get", b"\x01", "https://a")
        with self.assertRaises(ps.PasskeyError):
            ps.client_data_json(ps.GET, b"", "https://a")

    def test_signatures_from_both_apps_verify(self):
        signed = VECTORS["signed"]
        public = ps.private_key_of(passkey_with(key(signed["key"])["private_key"])).public_key()
        other = ps.private_key_of(passkey_with(key(signed["wrong_key"])["private_key"])).public_key()
        auth_data, digest = bytes.fromhex(signed["auth_data"]), bytes.fromhex(signed["client_data_hash"])
        self.assertEqual({"python", "java"}, {row["made_by"] for row in signed["signatures"]})
        for row in signed["signatures"]:
            signature = bytes.fromhex(row["hex"])
            self.assertTrue(ps.verify(public, auth_data, digest, signature), row["made_by"])
            self.assertFalse(ps.verify(other, auth_data, digest, signature), row["made_by"])
            self.assertFalse(ps.verify(public, auth_data, bytes([digest[0] ^ 1]) + digest[1:], signature))
        private = ps.private_key_of(passkey_with(key(signed["key"])["private_key"]))
        self.assertTrue(ps.verify(public, auth_data, digest, ps.sign(private, auth_data, digest)))

    def test_registration_response(self):
        case = VECTORS["registration"]
        made = ps.registration_response(VECTORS["passkey"], case["client_data"].encode("utf-8"),
                                        user_verified=case["user_verified"])
        self.assertEqual(case["response"], made)

    def test_authentication_response(self):
        case = VECTORS["authentication"]
        client_data = case["client_data"].encode("utf-8")
        made = ps.authentication_response(VECTORS["passkey"], client_data, user_verified=case["user_verified"])
        signature = ps.from_b64url(made["response"].pop("signature"))
        expected = copy.deepcopy(case["response"])
        del expected["response"]["signature"]
        self.assertEqual(expected, made)
        public = ps.private_key_of(VECTORS["passkey"]).public_key()
        auth_data = ps.from_b64url(made["response"]["authenticatorData"])
        self.assertTrue(ps.verify(public, auth_data, hashlib.sha256(client_data).digest(), signature))

    def test_passkeys_that_cannot_sign(self):
        self.assertGreaterEqual(len(VECTORS["cannot_sign"]), 4)
        for case in VECTORS["cannot_sign"]:
            with self.assertRaises(ps.PasskeyError, msg=case["note"]):
                ps.assertion(case["passkey"], bytes(32), user_verified=False)
        with self.assertRaises(ps.PasskeyError):
            ps.assertion(VECTORS["passkey"], bytes(31), user_verified=False)


class NewPasskeyTests(unittest.TestCase):
    def test_a_new_passkey_signs_and_is_saved(self):
        passkey = ps.new_passkey("forum.example", "Forum\nline two", b"user-1", "x" * 300, "Me", "2026-12-11T10:00:00Z")
        self.assertTrue(passkeys.is_valid(passkey))
        self.assertEqual(16, len(ps.from_b64url(passkey["credential_id"])))
        self.assertEqual("Forum line two", passkey["rp_name"])
        self.assertEqual(200, len(passkey["user_name"]))
        digest = bytes(range(32))
        auth_data, signature = ps.assertion(passkey, digest, user_verified=True)
        self.assertEqual(0x1D, auth_data[32])
        self.assertTrue(ps.verify(ps.private_key_of(passkey).public_key(), auth_data, digest, signature))
        another = ps.new_passkey("forum.example", "Forum", b"\x01", "", "", "2026-12-11T10:00:00Z")
        self.assertNotEqual(passkey["credential_id"], another["credential_id"])
        self.assertNotEqual(passkey["private_key"], another["private_key"])

    def test_bad_requests_are_refused(self):
        for handle in (b"", bytes(65)):
            with self.assertRaises(ps.PasskeyError):
                ps.new_passkey("forum.example", "", handle, "", "", "")
        with self.assertRaises(ps.PasskeyError):
            ps.new_passkey("Forum.Example", "", b"\x01", "", "", "")

    def test_a_new_passkey_registers(self):
        passkey = ps.new_passkey("forum.example", "Forum", b"user-1", "me", "Me", "2026-12-11T10:00:00Z")
        client_data = ps.client_data_json(ps.CREATE, b"challenge", "https://forum.example")
        response = ps.registration_response(passkey, client_data, user_verified=True)
        auth_data = ps.from_b64url(response["response"]["authenticatorData"])
        self.assertEqual(hashlib.sha256(b"forum.example").digest(), auth_data[:32])
        self.assertEqual(ps.AAGUID, auth_data[37:53])
        self.assertEqual(ps.from_b64url(passkey["credential_id"]), auth_data[55:71])
        self.assertEqual(ps.cose_key(ps.private_key_of(passkey).public_key()), auth_data[71:])


class Base64UrlTests(unittest.TestCase):
    def test_strict(self):
        self.assertEqual(b"\xfb\xff", ps.from_b64url("-_8"))
        for bad in ("a", "ab=", "a+b", "a/b", "ab c", "-_9"):
            with self.assertRaises(ps.PasskeyError, msg=bad):
                ps.from_b64url(bad)


class OfflineTests(unittest.TestCase):
    def test_no_network_code(self):
        source = (Path(__file__).resolve().parent.parent / "passkey_signing.py").read_text(encoding="utf-8")
        for word in ("socket", "urllib", "http", "requests", "open("):
            self.assertNotIn(word, source.replace("https://", ""), word)


if __name__ == "__main__":
    unittest.main()
