import base64
import ctypes
import os
import platform
import sys
import tempfile
import threading
import unittest
from unittest import mock

import macos_objc
import system_logins
import vault_checkup
from vault_model import SavedPassword

try:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    HAS_DISPLAY = Gdk.Display.get_default() is not None
except (ImportError, ValueError):
    HAS_DISPLAY = False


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


    def test_macos_calls_a_block_made_here(self):
        objc = macos_objc.load()
        assert objc is not None
        seen: list[int | None] = []
        with objc.pool():
            item = objc.string("one")
            found = objc.send(objc.cls("NSSet"), "setWithObject:", item, argtypes=[macos_objc.pointer])
            objc.send(found, "enumerateObjectsUsingBlock:", objc.block(seen.append, macos_objc.pointer, b"@"),
                      restype=None, argtypes=[macos_objc.pointer])
            self.assertEqual(seen, [item])

    def test_the_autofill_calls_exist_from_their_macos_version(self):
        store = system_logins.MacStore()
        objc = macos_objc.load("AuthenticationServices")
        assert objc is not None
        major = int(platform.mac_ver()[0].split(".")[0])
        self.assertEqual(store.can_request_autofill(), major >= 15)
        self.assertEqual(objc.responds(objc.cls("ASSettingsHelper"), store._OPEN), major >= 14)
        with objc.pool():
            self.assertTrue(objc.responds(store._store(), "getCredentialIdentityStoreStateWithCompletion:"))


class BlockTests(unittest.TestCase):
    def test_a_block_is_laid_out_as_the_compiler_does_and_runs(self):
        seen: list[bool] = []
        address = macos_objc.make_block(0x1234, seen.append, ctypes.c_bool, b"B")
        block = macos_objc._Block.from_address(address)
        self.assertEqual(block.isa, 0x1234)
        self.assertEqual(block.flags, (1 << 28) | (1 << 30))
        self.assertEqual(block.descriptor.contents.size, ctypes.sizeof(macos_objc._Block))
        self.assertEqual(block.descriptor.contents.signature, b"v@?B")
        ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool)(block.invoke)(address, True)
        self.assertEqual(seen, [True])

    def test_an_error_in_the_handler_does_not_reach_macos(self):
        def fail(_value):
            raise RuntimeError

        block = macos_objc._Block.from_address(macos_objc.make_block(0, fail, ctypes.c_bool, b"B"))
        with mock.patch.object(sys, "unraisablehook") as printed:
            ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool)(block.invoke)(None, True)
        printed.assert_not_called()


@unittest.skipUnless(HAS_DISPLAY, "needs a display")
class AutofillQuestionTests(unittest.TestCase):
    """The window's side of macOS's AutoFill question, with macOS played by a stand-in."""

    class Store:
        def __init__(self, can_ask=True, answer=True):
            self.can_ask, self.answer, self.opened, self.lists = can_ask, answer, 0, 0

        def can_request_autofill(self):
            return self.can_ask

        def request_autofill(self, answered):
            if self.can_ask:
                threading.Timer(0.05, answered, [self.answer]).start()
            return self.can_ask

        def open_autofill_settings(self):
            self.opened += 1
            return True

        def autofill_enabled(self, answered):
            answered(self.answer)
            return True

        def replace(self, _found):
            self.lists += 1
            return True

    def setUp(self):
        import password_app

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = mock.patch.dict(os.environ, {"XDG_DATA_HOME": directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.addCleanup(self.window.window.destroy)

    def test_a_yes_turns_it_on_and_sends_the_list(self):
        store = self.window._system_logins = self.Store()
        self.window.vault_key = mock.MagicMock()
        self.assertTrue(self.window.turn_on_system_autofill())
        self.assertTrue(self.window.system_autofill_on)
        self.assertEqual((store.lists, store.opened), (1, 0))
        self.assertTrue(self.window.window.get_sensitive())
        self.assertIn("is on", self.window.status.get_text())

    def test_a_no_leaves_it_off_and_says_where_to_turn_it_on(self):
        self.window._system_logins = self.Store(answer=False)
        self.assertFalse(self.window.turn_on_system_autofill())
        self.assertIs(self.window.system_autofill_on, False)
        self.assertIn("Settings", self.window.status.get_text())

    def test_an_older_macos_opens_its_settings_page(self):
        store = self.window._system_logins = self.Store(can_ask=False)
        self.assertFalse(self.window.turn_on_system_autofill())
        self.assertEqual(store.opened, 1)

    def test_get_set_up_lists_it_only_where_the_system_has_it(self):
        def steps(on):
            return [step for step, _done in vault_checkup.setup_steps(
                has_recovery_key=True, last_copy="", sync_on=False, updates_on=False, autofill_on=on)]
        self.assertNotIn(vault_checkup.STEP_AUTOFILL, steps(None))
        self.assertIn(vault_checkup.STEP_AUTOFILL, steps(False))


class OffMacTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == "darwin", "not on macOS")
    def test_nothing_loads_off_macos(self):
        self.assertIsNone(macos_objc.load())
        self.assertFalse(system_logins.MacStore().replace(system_logins.identities([])))


if __name__ == "__main__":
    unittest.main()
