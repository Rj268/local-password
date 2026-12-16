import base64
import sys
import unittest

import macos_objc
import system_logins
from vault_model import SavedPassword


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def passkey(rp_id="example.com", credential=b"\x01\x02\x03", handle=b"user-1", user_name="ana"):
    return {
        "credential_id": b64(credential),
        "private_key": b64(b"secret key bytes"),
        "rp_id": rp_id,
        "algorithm": -7,
        "user_handle": b64(handle),
        "user_name": user_name,
    }


class IdentityTests(unittest.TestCase):
    def test_logins_and_passkeys_become_sites_names_and_ids_only(self):
        items = [
            SavedPassword("Example", "pw-1", username="ana", url="https://www.example.com/login"),
            SavedPassword("Shop", "pw-2", username="bo", url="shop.example.org",
                          extras={"passkeys": [passkey("shop.example.org", b"\x09", b"h", "bo@shop")]}),
        ]
        found = system_logins.identities(items)
        self.assertEqual(
            found.passwords,
            (system_logins.PasswordIdentity("example.com", "ana"),
             system_logins.PasswordIdentity("shop.example.org", "bo")),
        )
        self.assertEqual(found.passkeys,
                         (system_logins.PasskeyIdentity("shop.example.org", "bo@shop", b"\x09", b"h"),))
        listed = repr(found)
        self.assertNotIn("pw-1", listed)
        self.assertNotIn("secret", listed)

    def test_archived_and_unlisted_sites_are_left_out(self):
        items = [
            SavedPassword("Old", "pw", username="a", url="https://old.example.com", archived=True,
                          extras={"passkeys": [passkey("old.example.com")]}),
            SavedPassword("No site", "pw", username="a"),
            SavedPassword("Router", "pw", username="admin", url="http://192.168.1.1"),
            SavedPassword("Port", "pw", username="a", url="https://example.com:8443"),
        ]
        found = system_logins.identities(items)
        self.assertEqual(found.passwords, ())
        self.assertEqual(found.passkeys, ())

    def test_a_passkey_only_login_lists_its_passkey_but_no_password(self):
        item = SavedPassword("Passkey only", "", username="", url="https://example.com",
                             extras={"passkeys": [passkey(user_name="")]})
        found = system_logins.identities([item])
        self.assertEqual(found.passwords, ())
        # No account name in the passkey or the login: the site stands in, as macOS needs a name.
        self.assertEqual(found.passkeys[0].user_name, "example.com")

    def test_the_fingerprint_follows_the_list(self):
        one = system_logins.identities([SavedPassword("A", "pw", username="a", url="a.example.com")])
        same = system_logins.identities([SavedPassword("A", "other pw", username="a", url="a.example.com")])
        other = system_logins.identities([SavedPassword("A", "pw", username="b", url="a.example.com")])
        # A new password changes nothing macOS shows, so nothing is sent again.
        self.assertEqual(one.fingerprint(), same.fingerprint())
        self.assertNotEqual(one.fingerprint(), other.fingerprint())

    def test_source_runs_keep_no_list(self):
        self.assertFalse(system_logins.available())


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class ObjCTests(unittest.TestCase):
    def test_foundation_values_round_trip(self):
        objc = macos_objc.load()
        self.assertIsNotNone(objc)
        assert objc is not None
        with objc.pool():
            self.assertEqual(objc.text(objc.string("mactest · ñ")), "mactest · ñ")
            data = objc.data(b"\x00\x01\xff")
            self.assertEqual(objc.send(data, "length", restype=__import__("ctypes").c_size_t), 3)
            self.assertEqual(objc.count(objc.array([objc.string("a"), objc.string("b")])), 2)

    def test_the_identity_classes_exist(self):
        objc = macos_objc.load("AuthenticationServices")
        self.assertIsNotNone(objc)
        assert objc is not None
        for name in ("ASCredentialIdentityStore", "ASPasswordCredentialIdentity", "ASPasskeyCredentialIdentity",
                     "ASCredentialServiceIdentifier"):
            self.assertIsNotNone(objc.cls(name), name)


class OffMacTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == "darwin", "not on macOS")
    def test_nothing_loads_off_macos(self):
        self.assertIsNone(macos_objc.load())
        self.assertFalse(system_logins.MacStore().replace(system_logins.identities([])))


if __name__ == "__main__":
    unittest.main()
