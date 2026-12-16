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

    def test_linux_has_no_biometric_store(self):
        with mock.patch.object(sys, "platform", "linux"):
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
