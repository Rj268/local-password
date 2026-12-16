"""Unlock the vault with the computer's fingerprint or face: Touch ID on a Mac.

The passphrase is kept by the operating system, readable only after a fingerprint or face
match on this computer, as the phone apps do with Face ID and Android's biometric unlock:

- Mac: a keychain item in the data protection keychain, with an access control that needs
  Touch ID from the fingers enrolled when it was saved (biometryCurrentSet). Enrolling a new
  finger deletes it, and the app falls back to the passphrase. It needs the app's
  application identifier entitlement, so only the signed Mac app has it.

Local Password never sees the fingerprint or face, only whether macOS released the item.
There is no Linux version: Linux has no store that releases a secret only after a
fingerprint match, so any program running as the user could read one kept there.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Protocol

import macos_objc

SERVICE = "app.localpassword.desktop.unlock"
ACCOUNT = "vault passphrase"

# Security framework values (SecItem.h, SecAccessControl.h).
_ERR_SEC_SUCCESS = 0
_ERR_SEC_ITEM_NOT_FOUND = -25300
_ACCESS_BIOMETRY_CURRENT_SET = 1 << 3
_LA_POLICY_BIOMETRICS = 1  # LAPolicyDeviceOwnerAuthenticationWithBiometrics


class BiometricStore(Protocol):
    name: str

    def available(self) -> bool: ...

    def save(self, secret: str) -> bool: ...

    def read(self, reason: str) -> str | None: ...

    def has_item(self) -> bool: ...

    def remove(self) -> None: ...


class MacTouchID:
    """The passphrase in the data protection keychain, behind Touch ID."""

    name = "Touch ID"

    def __init__(self) -> None:
        self._objc = macos_objc.load("Security", "LocalAuthentication")
        self._security: ctypes.CDLL | None = None
        if self._objc is not None:
            try:
                security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
            except OSError:
                return
            pointer = ctypes.c_void_p
            security.SecItemAdd.argtypes = [pointer, ctypes.POINTER(pointer)]
            security.SecItemAdd.restype = ctypes.c_int32
            security.SecItemDelete.argtypes = [pointer]
            security.SecItemDelete.restype = ctypes.c_int32
            security.SecItemCopyMatching.argtypes = [pointer, ctypes.POINTER(pointer)]
            security.SecItemCopyMatching.restype = ctypes.c_int32
            security.SecAccessControlCreateWithFlags.argtypes = [pointer, pointer, ctypes.c_uint64,
                                                                 ctypes.POINTER(pointer)]
            security.SecAccessControlCreateWithFlags.restype = pointer
            self._security = security
            self._cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            self._cf.CFRelease.argtypes = [pointer]
            self._cf.CFRelease.restype = None

    def _constant(self, name: str) -> int | None:
        if self._security is None:
            return None
        return ctypes.c_void_p.in_dll(self._security, name).value

    def available(self) -> bool:
        """True when this Mac has Touch ID set up and this app may keep the item."""
        objc = self._objc
        if objc is None or self._security is None or not getattr(sys, "frozen", False):
            return False
        with objc.pool():
            context = objc.send(objc.send(objc.cls("LAContext"), "alloc"), "init")
            if not context:
                return False
            try:
                return bool(objc.send(context, "canEvaluatePolicy:error:", _LA_POLICY_BIOMETRICS, None,
                                      restype=ctypes.c_bool, argtypes=[ctypes.c_long, ctypes.c_void_p]))
            finally:
                objc.release(context)

    def _query(self, objc: macos_objc.ObjC) -> int | None:
        """The item's identity, as an autoreleased NSMutableDictionary (toll-free a CFDictionary)."""
        query = objc.send(objc.cls("NSMutableDictionary"), "dictionary")
        yes = objc.send(objc.cls("NSNumber"), "numberWithBool:", True, argtypes=[ctypes.c_bool])
        for key, value in (
            ("kSecClass", self._constant("kSecClassGenericPassword")),
            ("kSecAttrService", objc.string(SERVICE)),
            ("kSecAttrAccount", objc.string(ACCOUNT)),
            ("kSecUseDataProtectionKeychain", yes),
        ):
            objc.send(query, "setObject:forKey:", value, self._constant(key),
                      restype=None, argtypes=[ctypes.c_void_p, ctypes.c_void_p])
        return query

    def _set(self, objc: macos_objc.ObjC, dictionary: int | None, key: str, value: int | None) -> None:
        objc.send(dictionary, "setObject:forKey:", value, self._constant(key),
                  restype=None, argtypes=[ctypes.c_void_p, ctypes.c_void_p])

    def save(self, secret: str) -> bool:
        """Keep [secret] behind Touch ID, replacing any kept before."""
        objc, security = self._objc, self._security
        if objc is None or security is None:
            return False
        self.remove()
        with objc.pool():
            access = security.SecAccessControlCreateWithFlags(
                None, self._constant("kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly"),
                _ACCESS_BIOMETRY_CURRENT_SET, None)
            if not access:
                return False
            try:
                item = self._query(objc)
                self._set(objc, item, "kSecAttrAccessControl", access)
                self._set(objc, item, "kSecValueData", objc.data(secret.encode("utf-8")))
                return security.SecItemAdd(item, None) == _ERR_SEC_SUCCESS
            finally:
                self._cf.CFRelease(access)

    def read(self, reason: str) -> str | None:
        """The kept secret after a Touch ID match, or None (cancelled, no match, or none kept).

        It blocks while macOS shows the Touch ID sheet: call it off the GTK main loop.
        """
        objc, security = self._objc, self._security
        if objc is None or security is None:
            return None
        with objc.pool():
            query = self._query(objc)
            yes = objc.send(objc.cls("NSNumber"), "numberWithBool:", True, argtypes=[ctypes.c_bool])
            self._set(objc, query, "kSecReturnData", yes)
            self._set(objc, query, "kSecMatchLimit", self._constant("kSecMatchLimitOne"))
            self._set(objc, query, "kSecUseOperationPrompt", objc.string(reason))
            found = ctypes.c_void_p()
            if security.SecItemCopyMatching(query, ctypes.byref(found)) != _ERR_SEC_SUCCESS or not found.value:
                return None
            try:
                length = int(objc.send(found.value, "length", restype=ctypes.c_size_t) or 0)
                start = objc.send(found.value, "bytes")
                raw = ctypes.string_at(start, length) if start and length else b""
            finally:
                self._cf.CFRelease(found.value)
            try:
                return raw.decode("utf-8") or None
            except UnicodeDecodeError:
                return None

    def has_item(self) -> bool:
        """Whether an item is kept, without asking for Touch ID."""
        objc, security = self._objc, self._security
        if objc is None or security is None:
            return False
        with objc.pool():
            query = self._query(objc)
            # Fail instead of showing the Touch ID sheet: the answer is still "it is there".
            self._set(objc, query, "kSecUseAuthenticationUI", self._constant("kSecUseAuthenticationUIFail"))
            status = security.SecItemCopyMatching(query, None)
            return status != _ERR_SEC_ITEM_NOT_FOUND and status != -34018  # errSecMissingEntitlement

    def remove(self) -> None:
        objc, security = self._objc, self._security
        if objc is None or security is None:
            return
        with objc.pool():
            security.SecItemDelete(self._query(objc))


_store: BiometricStore | None = None
_checked = False


def store() -> BiometricStore | None:
    """This computer's biometric store when it has one set up, else None."""
    global _store, _checked
    if not _checked:
        _checked = True
        candidate: BiometricStore | None = MacTouchID() if sys.platform == "darwin" else None
        _store = candidate if candidate is not None and candidate.available() else None
    return _store
