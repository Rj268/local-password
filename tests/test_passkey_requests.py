"""Reading websites' passkey requests and saving new passkeys (the desktop app's side).

The same cases as Android's PasskeyRequestsTest.kt, so both apps answer sites alike.
"""
import hashlib
import json
import unittest
from pathlib import Path

import passkey_requests as requests
import passkey_signing
import passkey_sites
import passkeys
from passkey_signing import PasskeyError
from vault_model import SavedPassword

ROOT = Path(__file__).resolve().parents[1]
RULES = passkey_sites.parse_rules((ROOT / "public_suffixes.txt").read_text(encoding="utf-8"))
ORIGIN = "https://accounts.example.com"
NOW = "2026-12-11T20:00:00Z"


def create_options(rp_id="example.com", algorithms=(-8, -7), exclude=(), verification=None):
    rp = {"name": "Example\nInc"}
    if rp_id is not None:
        rp["id"] = rp_id
    options = {
        "rp": rp,
        "user": {"id": "dXNlci0x", "name": "ana@example.com", "displayName": "Ana"},
        "challenge": "Y2hhbGxlbmdlLTEyMzQ=",
        "pubKeyCredParams": [{"type": "public-key", "alg": alg} for alg in algorithms],
        "excludeCredentials": [{"type": "public-key", "id": value} for value in exclude],
    }
    if verification:
        options["authenticatorSelection"] = {"userVerification": verification}
    return options


def new_passkey(rp_id="example.com", user="ana@example.com"):
    return passkey_signing.new_passkey(rp_id, "Example", b"user-1", user, "Ana", NOW)


def login(name, url, user, extras=None, **changes):
    return SavedPassword(name, f"secret-{name}", username=user, url=url, extras=extras or {}, **changes)


class ParseTests(unittest.TestCase):
    def test_reads_a_create_request(self):
        request = requests.parse_create(create_options(), ORIGIN, RULES)
        self.assertEqual(request.rp_id, "example.com")
        self.assertEqual(request.rp_name, "Example\nInc")
        self.assertEqual(request.user_handle, b"user-1")
        self.assertEqual(request.user_name, "ana@example.com")
        self.assertEqual(request.user_display_name, "Ana")
        # Padded base64 from a website is accepted.
        self.assertEqual(request.challenge, b"challenge-1234")
        self.assertEqual(request.excluded, frozenset())
        self.assertEqual(request.user_verification, "preferred")
        self.assertEqual(requests.parse_create(create_options(verification="required"), ORIGIN, RULES).user_verification,
                         "required")

    def test_a_missing_rp_id_is_the_origins_host(self):
        self.assertEqual(requests.parse_create(create_options(rp_id=None), ORIGIN, RULES).rp_id, "accounts.example.com")

    def test_refuses_sites_that_may_not_use_the_rp_id(self):
        for rp_id, origin in (("example.com", "https://example.org"), ("com", "https://example.com"),
                              ("co.uk", "https://shop.co.uk"), ("example.com", "http://example.com")):
            with self.subTest(rp_id=rp_id, origin=origin), self.assertRaises(PasskeyError):
                requests.parse_create(create_options(rp_id=rp_id), origin, RULES)

    def test_refuses_algorithms_it_cannot_make_and_malformed_requests(self):
        with self.assertRaises(PasskeyError):
            requests.parse_create(create_options(algorithms=(-8, -257)), ORIGIN, RULES)
        for broken in ([], "text", {"rp": {}, "challenge": "AA"}, {**create_options(), "user": {"name": "x"}},
                       {key: value for key, value in create_options().items() if key != "challenge"}):
            with self.subTest(broken=broken), self.assertRaises(PasskeyError):
                requests.parse_create(broken, ORIGIN, RULES)
        long_handle = create_options()
        long_handle["user"]["id"] = passkey_signing.b64url(b"x" * 65)
        with self.assertRaises(PasskeyError):
            requests.parse_create(long_handle, ORIGIN, RULES)

    def test_reads_a_sign_in_request(self):
        options = {"rpId": "example.com", "challenge": "AAEC", "userVerification": "required",
                   "allowCredentials": [{"type": "public-key", "id": "AQID"}, {"type": "other", "id": "BBBB"},
                                        {"type": "public-key", "id": "not base64!"}]}
        request = requests.parse_get(options, ORIGIN, RULES)
        self.assertEqual(request.rp_id, "example.com")
        self.assertEqual(request.challenge, b"\x00\x01\x02")
        self.assertEqual(request.allowed, frozenset({"AQID"}))
        self.assertEqual(request.user_verification, "required")
        with self.assertRaises(PasskeyError):
            requests.parse_get(options, "https://example.net", RULES)
        with self.assertRaises(PasskeyError):
            requests.parse_get("not json", ORIGIN, RULES)

    def test_decodes_what_websites_send(self):
        self.assertEqual(requests.decode("+/8="), b"\xfb\xff")
        self.assertEqual(requests.decode("-_8"), b"\xfb\xff")
        for bad in ("", "a b", None, 5):
            with self.subTest(bad=bad), self.assertRaises(PasskeyError):
                requests.decode(bad)

    def test_the_bundled_suffix_list_loads(self):
        self.assertTrue(passkey_sites.rp_id_allowed("example.co.uk", "https://www.example.co.uk", requests.suffix_rules()))
        self.assertFalse(passkey_sites.rp_id_allowed("co.uk", "https://www.example.co.uk", requests.suffix_rules()))


class SavingTests(unittest.TestCase):
    def test_a_new_passkey_goes_into_the_matching_login(self):
        items = [login("Other", "https://example.org", "ana"), login("Example", "https://www.example.com/login", "Ana@Example.com")]
        saved, name = requests.with_passkey(items, new_passkey(), NOW)
        self.assertEqual(name, "Example")
        self.assertEqual(len(saved), 2)
        updated = saved[0]
        self.assertEqual(updated.name, "Example")
        self.assertEqual(updated.password, "secret-Example")
        self.assertEqual(len(passkeys.passkeys_of(updated.extras)), 1)
        self.assertEqual(updated.modified, NOW)
        self.assertEqual(saved[1], items[0])

    def test_without_a_login_it_makes_a_passkey_only_one(self):
        items = [login("example.com", "https://example.com", "someone-else")]
        saved, name = requests.with_passkey(items, new_passkey(), NOW)
        self.assertEqual(name, "example.com (2)")
        entry = saved[0]
        self.assertTrue(passkeys.is_passkey_only(entry))
        self.assertEqual(entry.url, "https://example.com")
        self.assertEqual(entry.username, "ana@example.com")
        self.assertIsNone(requests.save_target(items, new_passkey()))

    def test_an_archived_login_is_not_used(self):
        items = [login("Example", "https://example.com", "ana@example.com", archived=True)]
        self.assertIsNone(requests.save_target(items, new_passkey()))

    def test_a_full_login_refuses_another_passkey(self):
        full = [new_passkey() for _ in range(passkeys.MAX_PASSKEYS)]
        items = [login("Example", "https://example.com", "ana@example.com", {passkeys.PASSKEYS_KEY: full})]
        with self.assertRaises(PasskeyError):
            requests.with_passkey(items, new_passkey(), NOW)

    def test_last_used_is_stamped_on_the_passkey_and_the_login(self):
        first, second = new_passkey(), new_passkey()
        items = [login("Example", "https://example.com", "ana", {passkeys.PASSKEYS_KEY: [first, second]})]
        updated = requests.with_last_used(items, "Example", second["credential_id"], NOW)[0]
        stamps = {passkey["credential_id"]: passkey["last_used"] for passkey in passkeys.passkeys_of(updated.extras)}
        self.assertEqual(stamps, {first["credential_id"]: "", second["credential_id"]: NOW})
        self.assertEqual(updated.last_used, NOW)


class SignInTests(unittest.TestCase):
    def test_finds_passkeys_for_a_sign_in(self):
        first, other = new_passkey(), new_passkey(rp_id="example.org")
        items = [
            login("Example", "https://example.com", "ana", {passkeys.PASSKEYS_KEY: [first]}),
            login("Org", "https://example.org", "ana", {passkeys.PASSKEYS_KEY: [other]}),
            login("Old", "https://example.com", "old", {passkeys.PASSKEYS_KEY: [new_passkey()]}, archived=True),
        ]
        found = requests.matches(items, requests.Get("example.com", b"", frozenset(), "preferred"))
        self.assertEqual([match.item_name for match in found], ["Example"])
        credential = first["credential_id"]
        self.assertEqual(requests.find(items, "example.com", credential).passkey["credential_id"], credential)
        self.assertIsNone(requests.find(items, "example.org", credential))
        self.assertEqual(requests.matches(items, requests.Get("example.com", b"", frozenset({"AAAA"}), "preferred")), [])
        known = requests.parse_create(create_options(exclude=(credential,)), ORIGIN, RULES)
        self.assertTrue(requests.already_saved(items, known))
        self.assertFalse(requests.already_saved(items, requests.parse_create(create_options(), ORIGIN, RULES)))
        # Another website that lists the same passkey learns nothing.
        elsewhere = create_options("example.org", exclude=(credential,))
        self.assertFalse(requests.already_saved(items, requests.parse_create(elsewhere, "https://example.org", RULES)))

    def test_answers_verify_with_the_public_key(self):
        passkey = new_passkey()
        public_key = passkey_signing.private_key_of(passkey).public_key()
        create = requests.parse_create(create_options(), ORIGIN, RULES)
        registration = requests.registration(passkey, create, ORIGIN, user_verified=True)
        client = json.loads(passkey_signing.from_b64url(registration["response"]["clientDataJSON"]))
        self.assertEqual((client["type"], client["origin"]), ("webauthn.create", ORIGIN))
        self.assertEqual(passkey_signing.from_b64url(client["challenge"]), b"challenge-1234")

        get = requests.Get("example.com", b"challenge", frozenset(), "preferred")
        for verified, flags in ((True, 0x1D), (False, 0x19)):
            answer = requests.sign_in(passkey, get, ORIGIN, user_verified=verified)
            auth_data = passkey_signing.from_b64url(answer["response"]["authenticatorData"])
            self.assertEqual(auth_data[32], flags)
            self.assertTrue(passkey_signing.verify(public_key, auth_data, requests.client_data_hash(answer),
                                                   passkey_signing.from_b64url(answer["response"]["signature"])))
            self.assertEqual(answer["response"]["userHandle"], passkey_signing.b64url(b"user-1"))
            self.assertEqual(auth_data[:32], hashlib.sha256(b"example.com").digest())

    def test_answers_to_macos_sign_its_client_data_hash(self):
        passkey = new_passkey()
        public_key = passkey_signing.private_key_of(passkey).public_key()
        client_data_hash = hashlib.sha256(b"client data made by macOS").digest()
        for verified, flags in ((True, 0x1D), (False, 0x19)):
            answer = requests.system_sign_in(passkey, client_data_hash, user_verified=verified)
            self.assertEqual(set(answer), {"rp_id", "credential_id", "user_handle", "authenticator_data", "signature"})
            auth_data = passkey_signing.from_b64url(answer["authenticator_data"])
            self.assertEqual(auth_data[32], flags)
            self.assertEqual(auth_data[:32], hashlib.sha256(b"example.com").digest())
            self.assertTrue(passkey_signing.verify(public_key, auth_data, client_data_hash,
                                                   passkey_signing.from_b64url(answer["signature"])))
            self.assertEqual((answer["credential_id"], answer["user_handle"]),
                             (passkey["credential_id"], passkey_signing.b64url(b"user-1")))
        with self.assertRaises(PasskeyError):
            requests.system_sign_in(passkey, bytes(31), user_verified=True)

    def test_a_create_from_macos_returns_the_attestation_object(self):
        passkey = new_passkey()
        answer = requests.system_registration(passkey, user_verified=True)
        self.assertEqual(set(answer), {"rp_id", "credential_id", "attestation_object"})
        attestation = passkey_signing.from_b64url(answer["attestation_object"])
        auth_data = passkey_signing.authenticator_data(
            "example.com", user_verified=True, credential_id=passkey_signing.from_b64url(passkey["credential_id"]),
            public_key=passkey_signing.private_key_of(passkey).public_key())
        self.assertEqual(attestation, passkey_signing.attestation_object(auth_data))
        self.assertEqual(auth_data[32] & 0x40, 0x40)

    def test_another_site_may_not_ask_for_the_passkey(self):
        with self.assertRaises(PasskeyError):
            requests.parse_get({"rpId": "example.com", "challenge": "AA"}, "https://evil.example.net", RULES)



class OfflineTests(unittest.TestCase):
    def test_answering_passkey_requests_does_not_use_the_network(self):
        source = (ROOT / "passkey_requests.py").read_text(encoding="utf-8")
        for module in ("socket", "ssl", "http", "urllib", "requests", "asyncio"):
            self.assertNotRegex(source, rf"(?m)^\s*(import|from)\s+{module}\b")


if __name__ == "__main__":
    unittest.main()
