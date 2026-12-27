import ctypes
import sys
import unittest
from unittest import mock

import desktop_biometrics


class StoreTests(unittest.TestCase):
    def setUp(self):
        desktop_biometrics._checked = False
        desktop_biometrics._store = None

    def tearDown(self):
        desktop_biometrics._checked = False
        desktop_biometrics._store = None

    def test_linux_without_a_reader_has_no_biometric_store(self):
        with mock.patch.object(sys, "platform", "linux"), \
             mock.patch.object(desktop_biometrics.LinuxFingerprint, "_enrolled", return_value=()):
            self.assertIsNone(desktop_biometrics.store())

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_source_runs_on_a_mac_keep_no_item(self):
        # Only the signed app may use the data protection keychain.
        self.assertFalse(desktop_biometrics.MacTouchID().available())
        self.assertIsNone(desktop_biometrics.store())

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_the_security_values_used_exist(self):
        touch = desktop_biometrics.MacTouchID()
        for name in (
            "kSecClass", "kSecClassGenericPassword", "kSecAttrService", "kSecAttrAccount",
            "kSecUseDataProtectionKeychain", "kSecAttrAccessControl", "kSecValueData", "kSecReturnData",
            "kSecMatchLimit", "kSecMatchLimitOne", "kSecUseOperationPrompt", "kSecUseAuthenticationUI",
            "kSecUseAuthenticationUIFail", "kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly",
        ):
            with self.subTest(name=name):
                self.assertTrue(touch._constant(name))
        objc = touch._objc
        self.assertIsNotNone(objc)
        self.assertTrue(objc.cls("LAContext"))

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_reading_without_an_item_returns_none_without_a_prompt(self):
        touch = desktop_biometrics.MacTouchID()
        with mock.patch.object(desktop_biometrics, "SERVICE", "app.localpassword.desktop.unlock.test"):
            self.assertFalse(touch.has_item())

    def test_turning_on_touch_id_needs_a_match(self):
        # macOS saves the item without showing Touch ID, so save() reads it back once.
        for answer, kept in (("secret", True), (None, False), ("other", False)):
            touch = desktop_biometrics.MacTouchID()
            with self.subTest(answer=answer), mock.patch.object(touch, "_add", return_value=True), \
                 mock.patch.object(touch, "read", return_value=answer) as read, \
                 mock.patch.object(touch, "remove") as remove:
                self.assertIs(touch.save("secret"), kept)
                read.assert_called_once()
                self.assertEqual(remove.called, not kept)

    def test_a_copy_that_may_not_use_the_keychain_has_no_touch_id(self):
        touch = desktop_biometrics.MacTouchID()
        touch._objc, touch._security = mock.MagicMock(), mock.MagicMock()
        with mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch.object(touch, "_item_status", return_value=-34018):
            self.assertFalse(touch.available())
            self.assertFalse(touch.has_item())

    def test_nothing_loads_off_macos(self):
        if sys.platform == "darwin":
            self.skipTest("macOS loads the frameworks")
        touch = desktop_biometrics.MacTouchID()
        self.assertFalse(touch.available())
        self.assertFalse(touch.save("secret"))
        self.assertIsNone(touch.read("unlock"))
        self.assertFalse(touch.has_item())
        touch.remove()
        self.assertIsInstance(ctypes.c_void_p, type)


if __name__ == "__main__":
    unittest.main()


class WindowsHelloSealTests(unittest.TestCase):
    def test_the_same_signature_opens_the_sealed_secret(self):
        sealed = desktop_biometrics.seal("correct horse ✓", b"c" * 32, b"signature")
        self.assertEqual(desktop_biometrics.sealed_challenge(sealed), b"c" * 32)
        self.assertEqual(desktop_biometrics.unseal(sealed, b"signature"), "correct horse ✓")
        self.assertNotIn("correct", str(sealed))

    def test_another_signature_or_a_changed_copy_does_not_open_it(self):
        sealed = desktop_biometrics.seal("secret", b"c" * 32, b"signature")
        self.assertIsNone(desktop_biometrics.unseal(sealed, b"other"))
        changed = dict(sealed, data=sealed["nonce"])
        self.assertIsNone(desktop_biometrics.unseal(changed, b"signature"))
        with self.assertRaises(ValueError):
            desktop_biometrics.sealed_challenge(dict(sealed, version=2))

    def test_the_saved_copy_is_only_a_file(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            hello = desktop_biometrics.WindowsHello(Path(folder) / "local-password" / "windows-hello.json")
            self.assertFalse(hello.has_item())
            self.assertIsNone(hello.read("unlock"))
            hello._write(desktop_biometrics.seal("secret", b"c" * 32, b"s"))
            self.assertTrue(hello.has_item())
            hello.remove_file()
            self.assertFalse(hello.has_item())

    def test_windows_hello_is_offered_only_on_windows(self):
        self.assertFalse(desktop_biometrics.WindowsHello().available() and sys.platform != "win32")

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_the_windows_interfaces_answer(self):
        # Activates KeyCredentialManager and asks IsSupportedAsync, which shows nothing. CI
        # machines have no Windows Hello, so the answer is usually False, but a wrong
        # interface ID, method slot or wait would raise here.
        self.assertIsInstance(desktop_biometrics.WindowsHello().is_supported(), bool)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_bytes_survive_a_windows_buffer(self):
        data = bytes(range(256))
        self.assertEqual(desktop_biometrics.WindowsHello.round_trip(data), data)
