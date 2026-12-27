"""Unlock the vault with the computer's fingerprint, face or PIN: Touch ID, Windows Hello and fprintd.

On a Mac and Windows the passphrase is kept by the operating system, readable only after a fingerprint or face
match on this computer, as the phone apps do with Face ID and Android's biometric unlock:

- Mac: a keychain item in the data protection keychain, with an access control that needs
  Touch ID from the fingers enrolled when it was saved (biometryCurrentSet). Enrolling a new
  finger deletes it, and the app falls back to the passphrase. It needs the app's
  application identifier entitlement, so only the signed Mac app has it.
- Windows: a Windows Hello key (KeyCredentialManager), kept by Windows and usually in the
  computer's TPM. Turning it on signs a random challenge with that key; the passphrase is
  encrypted (AES-GCM) with a key made from the signature and saved in this user's Local
  AppData. Unlocking asks Windows Hello to sign the challenge again. The signature (RSA,
  PKCS #1 v1.5) is the same each time, and nothing can make it without Windows Hello's
  face, fingerprint or PIN check. Resetting Windows Hello deletes the key, and the app falls
  back to the passphrase. Windows Hello is called through its WinRT interfaces with ctypes,
  so no extra library is needed.

- Linux: nothing is saved. Linux has no store that releases a secret only after a fingerprint
  match: its fingerprint service (fprintd) only answers match or no match, and any program
  running as the user could read a passphrase kept in a file. So the passphrase typed since
  the app started stays in the app's memory, and a match opens the vault again after it
  locked. Quitting forgets it. See LinuxFingerprint.

Local Password never sees the fingerprint, face or PIN, only whether the system said yes.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, TypeVar

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import macos_objc
from i18n import _
from vault_store import data_directory

SERVICE = "app.localpassword.desktop.unlock"
ACCOUNT = "vault passphrase"

# Security framework values (SecItem.h, SecAccessControl.h).
_ERR_SEC_SUCCESS = 0
_ERR_SEC_ITEM_NOT_FOUND = -25300
_ERR_SEC_MISSING_ENTITLEMENT = -34018
_ACCESS_BIOMETRY_CURRENT_SET = 1 << 3
_LA_POLICY_BIOMETRICS = 1  # LAPolicyDeviceOwnerAuthenticationWithBiometrics


class BiometricStore(Protocol):
    @property
    def name(self) -> str: ...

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
        # An unsigned copy of the app may not use the keychain: offering Touch ID there could only fail.
        if self._item_status() == _ERR_SEC_MISSING_ENTITLEMENT:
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
        """Keep [secret] behind Touch ID, replacing any kept before.

        macOS saves the item without asking for a finger, so read it back once: Touch ID is on only
        after a match. Like read(), it blocks while the sheet shows.
        """
        if not self._add(secret):
            return False
        if self.read(_("turn on Touch ID unlock")) == secret:
            return True
        self.remove()
        return False

    def _add(self, secret: str) -> bool:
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
        return self._item_status() not in (_ERR_SEC_ITEM_NOT_FOUND, _ERR_SEC_MISSING_ENTITLEMENT)

    def _item_status(self) -> int:
        """What the keychain answers about the item, without showing the Touch ID sheet."""
        objc, security = self._objc, self._security
        if objc is None or security is None:
            return _ERR_SEC_ITEM_NOT_FOUND
        with objc.pool():
            query = self._query(objc)
            # Fail instead of showing the Touch ID sheet: the answer is still "it is there".
            self._set(objc, query, "kSecUseAuthenticationUI", self._constant("kSecUseAuthenticationUIFail"))
            return int(security.SecItemCopyMatching(query, None))

    def remove(self) -> None:
        objc, security = self._objc, self._security
        if objc is None or security is None:
            return
        with objc.pool():
            security.SecItemDelete(self._query(objc))


# Windows Hello (Windows.Security.Credentials). Interface IDs and method slots are those of
# the Windows SDK metadata; slots 0-5 are IUnknown and IInspectable.
_IID_KEY_CREDENTIAL_MANAGER_STATICS = "6aac468b-0ef1-4ce0-8290-4106da6a63b5"
_IID_CRYPTOGRAPHIC_BUFFER_STATICS = "320b7e22-3cb0-4cdf-8663-1d28910065eb"
_IID_ASYNC_INFO = "00000036-0000-0000-c000-000000000046"
_SLOT_QUERY_INTERFACE, _SLOT_RELEASE = 0, 2
_SLOT_IS_SUPPORTED, _SLOT_REQUEST_CREATE, _SLOT_OPEN, _SLOT_DELETE = 6, 8, 9, 10
_SLOT_RESULT_CREDENTIAL, _SLOT_RESULT_STATUS = 6, 7  # Retrieval and operation results alike.
_SLOT_REQUEST_SIGN = 9
_SLOT_DECODE_HEX, _SLOT_ENCODE_HEX = 11, 12
_SLOT_ASYNC_STATUS, _SLOT_ASYNC_CANCEL = 7, 9
_SLOT_GET_RESULTS = 8
_ASYNC_STARTED, _ASYNC_COMPLETED = 0, 1
_KEY_STATUS_SUCCESS, _KEY_STATUS_NOT_FOUND = 0, 2
_CREATE_REPLACE_EXISTING = 0
_RO_INIT_MULTITHREADED = 1
_HELLO_PROMPT_SECONDS = 300
_HELLO_WINDOW_CLASS = "Credential Dialog Xaml Host"

HELLO_KEY_NAME = "app.localpassword.desktop.unlock"
_SEALED_VERSION = 1
_SEAL_LABEL = b"Local Password Windows Hello unlock v1"

T = TypeVar("T")


def _seal_key(signature: bytes) -> bytes:
    return hashlib.sha256(_SEAL_LABEL + signature).digest()


def seal(secret: str, challenge: bytes, signature: bytes) -> dict[str, Any]:
    """The saved form of [secret]: encrypted with a key made from the Windows Hello signature."""
    nonce = secrets.token_bytes(12)
    data = AESGCM(_seal_key(signature)).encrypt(nonce, secret.encode("utf-8"), _SEAL_LABEL)
    encode = base64.b64encode
    return {"version": _SEALED_VERSION, "challenge": encode(challenge).decode("ascii"),
            "nonce": encode(nonce).decode("ascii"), "data": encode(data).decode("ascii")}


def sealed_challenge(sealed: dict[str, Any]) -> bytes:
    if sealed.get("version") != _SEALED_VERSION:
        raise ValueError("unknown version")
    return base64.b64decode(str(sealed["challenge"]), validate=True)


def unseal(sealed: dict[str, Any], signature: bytes) -> str | None:
    """The secret, or None when [signature] does not open it."""
    try:
        nonce = base64.b64decode(str(sealed["nonce"]), validate=True)
        data = base64.b64decode(str(sealed["data"]), validate=True)
        return AESGCM(_seal_key(signature)).decrypt(nonce, data, _SEAL_LABEL).decode("utf-8") or None
    except (KeyError, ValueError, InvalidTag, UnicodeDecodeError):
        return None


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, text: str) -> _GUID:
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class WinRTError(OSError):
    pass


class _WinRT:
    """The few WinRT calls Windows Hello needs, made through each interface's method table."""

    def __init__(self) -> None:
        loader: Any = getattr(ctypes, "WinDLL")  # noqa: B009 - Windows only; typed as Any elsewhere.
        self.combase = loader("combase")
        self.user32 = loader("user32")
        self.ole32 = loader("ole32")
        pointer = ctypes.c_void_p
        c = self.combase
        c.RoInitialize.argtypes = [ctypes.c_int]
        c.RoInitialize.restype = ctypes.c_long
        c.RoUninitialize.argtypes = []
        c.RoUninitialize.restype = None
        c.WindowsCreateString.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(pointer)]
        c.WindowsCreateString.restype = ctypes.c_long
        c.WindowsDeleteString.argtypes = [pointer]
        c.WindowsDeleteString.restype = ctypes.c_long
        c.WindowsGetStringRawBuffer.argtypes = [pointer, ctypes.POINTER(ctypes.c_uint32)]
        c.WindowsGetStringRawBuffer.restype = pointer
        c.RoGetActivationFactory.argtypes = [pointer, ctypes.POINTER(_GUID), ctypes.POINTER(pointer)]
        c.RoGetActivationFactory.restype = ctypes.c_long
        self.user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        self.user32.FindWindowW.restype = pointer
        self.user32.SetForegroundWindow.argtypes = [pointer]
        self.user32.SetForegroundWindow.restype = ctypes.c_int

    @staticmethod
    def check(result: int, what: str) -> None:
        if result < 0:
            raise WinRTError(f"{what} failed: 0x{result & 0xFFFFFFFF:08X}")

    def call(self, this: int, slot: int, argtypes: list, *args: Any) -> int:
        table = ctypes.cast(ctypes.c_void_p(this), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
        prototype = getattr(ctypes, "WINFUNCTYPE")(ctypes.c_long, ctypes.c_void_p, *argtypes)  # noqa: B009
        return int(prototype(table[0][slot])(this, *args))

    def release(self, this: int | None) -> None:
        if this:
            self.call(this, _SLOT_RELEASE, [])

    def string(self, text: str) -> int:
        handle = ctypes.c_void_p()
        self.check(self.combase.WindowsCreateString(text, len(text.encode("utf-16-le")) // 2,
                                                    ctypes.byref(handle)), "WindowsCreateString")
        return handle.value or 0

    def text(self, handle: int) -> str:
        length = ctypes.c_uint32()
        raw = self.combase.WindowsGetStringRawBuffer(handle, ctypes.byref(length))
        return ctypes.wstring_at(raw, length.value) if raw and length.value else ""

    def factory(self, class_name: str, iid: str) -> int:
        name = self.string(class_name)
        out = ctypes.c_void_p()
        try:
            self.check(self.combase.RoGetActivationFactory(name, ctypes.byref(_GUID.of(iid)), ctypes.byref(out)),
                       f"RoGetActivationFactory({class_name})")
        finally:
            self.combase.WindowsDeleteString(name)
        return out.value or 0

    def out_pointer(self, this: int, slot: int, *before: tuple[Any, Any]) -> int:
        """Call a method whose last parameter receives an interface pointer."""
        out = ctypes.c_void_p()
        argtypes = [kind for kind, _value in before] + [ctypes.POINTER(ctypes.c_void_p)]
        values = [value for _kind, value in before] + [ctypes.byref(out)]
        self.check(self.call(this, slot, argtypes, *values), f"method {slot}")
        return out.value or 0

    def out_int(self, this: int, slot: int) -> int:
        out = ctypes.c_int32()
        self.check(self.call(this, slot, [ctypes.POINTER(ctypes.c_int32)], ctypes.byref(out)), f"method {slot}")
        return out.value

    def wait(self, operation: int, seconds: float, bring_forward: bool = False) -> None:
        """Wait for an IAsyncOperation or IAsyncAction to finish; raise unless it completed."""
        info = self.out_pointer(operation, _SLOT_QUERY_INTERFACE,
                                (ctypes.POINTER(_GUID), ctypes.byref(_GUID.of(_IID_ASYNC_INFO))))
        try:
            deadline = time.monotonic() + seconds
            raised = False
            while True:
                status = self.out_int(info, _SLOT_ASYNC_STATUS)
                if status != _ASYNC_STARTED:
                    if status != _ASYNC_COMPLETED:
                        raise WinRTError(f"the operation ended with status {status}")
                    return
                if time.monotonic() > deadline:
                    self.call(info, _SLOT_ASYNC_CANCEL, [])
                    raise WinRTError("the operation took too long")
                if bring_forward and not raised:
                    # The Windows Hello window can open behind the app; bring it forward once.
                    window = self.user32.FindWindowW(_HELLO_WINDOW_CLASS, None)
                    if window:
                        self.user32.SetForegroundWindow(window)
                        raised = True
                time.sleep(0.05)
        finally:
            self.release(info)

    def result_pointer(self, operation: int) -> int:
        return self.out_pointer(operation, _SLOT_GET_RESULTS)

    def result_bool(self, operation: int) -> bool:
        out = ctypes.c_ubyte()
        self.check(self.call(operation, _SLOT_GET_RESULTS, [ctypes.POINTER(ctypes.c_ubyte)], ctypes.byref(out)),
                   "GetResults")
        return bool(out.value)


def _in_mta(work: Callable[[_WinRT], T]) -> T:
    """Run [work] on a fresh thread in the multithreaded apartment; WinRT objects stay there."""
    result: dict[str, Any] = {}

    def run() -> None:
        try:
            winrt = _WinRT()
            initialized = winrt.combase.RoInitialize(_RO_INIT_MULTITHREADED) >= 0
            try:
                result["value"] = work(winrt)
            finally:
                if initialized:
                    winrt.combase.RoUninitialize()
        except BaseException as error:  # Re-raised on the calling thread.
            result["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join()
    if "error" in result:
        raise result["error"]
    return result["value"]


class WindowsHello:
    """The passphrase encrypted with a key that only a Windows Hello check can recreate."""

    name = "Windows Hello"

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_directory() / "local-password" / "windows-hello.json"

    @staticmethod
    def _manager(winrt: _WinRT) -> int:
        return winrt.factory("Windows.Security.Credentials.KeyCredentialManager",
                             _IID_KEY_CREDENTIAL_MANAGER_STATICS)

    def is_supported(self) -> bool:
        """Whether Windows Hello is set up for this user. Raises WinRTError if WinRT fails."""

        def work(winrt: _WinRT) -> bool:
            manager = self._manager(winrt)
            try:
                operation = winrt.out_pointer(manager, _SLOT_IS_SUPPORTED)
                try:
                    winrt.wait(operation, 30)
                    return winrt.result_bool(operation)
                finally:
                    winrt.release(operation)
            finally:
                winrt.release(manager)

        return _in_mta(work)

    def available(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            return self.is_supported()
        except (OSError, AttributeError):
            return False

    @staticmethod
    def round_trip(data: bytes) -> bytes:
        """Copy [data] into a WinRT buffer and back; a self-check of the buffer calls."""
        return _in_mta(lambda winrt: WindowsHello._from_buffer(winrt, WindowsHello._to_buffer(winrt, data)))

    @staticmethod
    def _buffers(winrt: _WinRT) -> int:
        return winrt.factory("Windows.Security.Cryptography.CryptographicBuffer", _IID_CRYPTOGRAPHIC_BUFFER_STATICS)

    @staticmethod
    def _to_buffer(winrt: _WinRT, data: bytes) -> int:
        statics = WindowsHello._buffers(winrt)
        text = winrt.string(data.hex())
        try:
            return winrt.out_pointer(statics, _SLOT_DECODE_HEX, (ctypes.c_void_p, text))
        finally:
            winrt.combase.WindowsDeleteString(text)
            winrt.release(statics)

    @staticmethod
    def _from_buffer(winrt: _WinRT, buffer: int) -> bytes:
        statics = WindowsHello._buffers(winrt)
        try:
            text = winrt.out_pointer(statics, _SLOT_ENCODE_HEX, (ctypes.c_void_p, buffer))
            try:
                return bytes.fromhex(winrt.text(text))
            finally:
                winrt.combase.WindowsDeleteString(text)
        finally:
            winrt.release(buffer)
            winrt.release(statics)

    def _credential(self, winrt: _WinRT, create: bool) -> tuple[int, int]:
        """(credential or 0, KeyCredentialStatus). Creating shows Windows Hello; opening does not."""
        manager = self._manager(winrt)
        name = winrt.string(HELLO_KEY_NAME)
        try:
            if create:
                operation = winrt.out_pointer(manager, _SLOT_REQUEST_CREATE, (ctypes.c_void_p, name),
                                              (ctypes.c_int32, _CREATE_REPLACE_EXISTING))
            else:
                operation = winrt.out_pointer(manager, _SLOT_OPEN, (ctypes.c_void_p, name))
            try:
                winrt.wait(operation, _HELLO_PROMPT_SECONDS, bring_forward=create)
                result = winrt.result_pointer(operation)
            finally:
                winrt.release(operation)
            try:
                status = winrt.out_int(result, _SLOT_RESULT_STATUS)
                if status != _KEY_STATUS_SUCCESS:
                    return 0, status
                return winrt.out_pointer(result, _SLOT_RESULT_CREDENTIAL), status
            finally:
                winrt.release(result)
        finally:
            winrt.combase.WindowsDeleteString(name)
            winrt.release(manager)

    def _sign(self, winrt: _WinRT, credential: int, challenge: bytes) -> bytes | None:
        """The signature of [challenge] after a Windows Hello check, or None (cancelled)."""
        buffer = self._to_buffer(winrt, challenge)
        try:
            operation = winrt.out_pointer(credential, _SLOT_REQUEST_SIGN, (ctypes.c_void_p, buffer))
        finally:
            winrt.release(buffer)
        try:
            winrt.wait(operation, _HELLO_PROMPT_SECONDS, bring_forward=True)
            result = winrt.result_pointer(operation)
        finally:
            winrt.release(operation)
        try:
            if winrt.out_int(result, _SLOT_RESULT_STATUS) != _KEY_STATUS_SUCCESS:
                return None
            return self._from_buffer(winrt, winrt.out_pointer(result, _SLOT_RESULT_CREDENTIAL))
        finally:
            winrt.release(result)

    def save(self, secret: str) -> bool:
        """Create the Windows Hello key and keep [secret] sealed with it. Shows Windows Hello."""

        def work(winrt: _WinRT) -> bool:
            credential, _status = self._credential(winrt, create=True)
            if not credential:
                return False
            try:
                challenge = secrets.token_bytes(32)
                signature = self._sign(winrt, credential, challenge)
            finally:
                winrt.release(credential)
            if not signature:
                return False
            self._write(seal(secret, challenge, signature))
            return True

        try:
            return _in_mta(work)
        except OSError:
            return False

    def _write(self, sealed: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(sealed), encoding="utf-8")
        os.replace(temporary, self.path)

    def read(self, reason: str) -> str | None:
        """The kept secret after a Windows Hello check, or None. Blocks: call it off the GTK loop.

        Windows Hello shows its own wording, so [reason] is not used here.
        """
        try:
            sealed = json.loads(self.path.read_text(encoding="utf-8"))
            challenge = sealed_challenge(sealed)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

        def work(winrt: _WinRT) -> bytes | None:
            credential, status = self._credential(winrt, create=False)
            if not credential:
                if status == _KEY_STATUS_NOT_FOUND:
                    self.remove_file()  # Windows Hello was reset: the saved copy can never open.
                return None
            try:
                return self._sign(winrt, credential, challenge)
            finally:
                winrt.release(credential)

        try:
            signature = _in_mta(work)
        except OSError:
            return None
        return unseal(sealed, signature) if signature else None

    def has_item(self) -> bool:
        return self.path.is_file()

    def remove_file(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def remove(self) -> None:
        """Delete the saved copy and the Windows Hello key. Deleting the key asks nothing."""
        self.remove_file()

        def work(winrt: _WinRT) -> None:
            manager = self._manager(winrt)
            name = winrt.string(HELLO_KEY_NAME)
            try:
                operation = winrt.out_pointer(manager, _SLOT_DELETE, (ctypes.c_void_p, name))
                try:
                    winrt.wait(operation, 30)
                except OSError:
                    pass  # Already gone.
                finally:
                    winrt.release(operation)
            finally:
                winrt.combase.WindowsDeleteString(name)
                winrt.release(manager)

        if sys.platform == "win32":
            try:
                _in_mta(work)
            except OSError:
                pass


# Linux: fprintd's D-Bus service (net.reactivated.Fprint.Manager and .Device).
_FPRINT = "net.reactivated.Fprint"
_FPRINT_MANAGER_PATH = "/net/reactivated/Fprint/Manager"
_FPRINT_CALL_MS = 10_000
_FPRINT_TRIES = 3
_PR_SET_DUMPABLE = 4


def _set_memory_readable(readable: bool) -> None:
    """Whether the user's other programs may read this app's memory, and a crash may save a copy."""
    zero = ctypes.c_ulong(0)
    try:
        ctypes.CDLL(None).prctl(_PR_SET_DUMPABLE, ctypes.c_ulong(1 if readable else 0), zero, zero, zero)
    except (AttributeError, OSError, TypeError):
        pass


class LinuxFingerprint:
    """The passphrase in this app's memory, handed back after a match by the fingerprint reader.

    [path] only says that the switch is on; the passphrase is never written. It is forgotten
    when the app quits, after three fingers that do not match, and when a finger was added or
    removed since it was typed.
    """

    def __init__(self, path: Path | None = None, connection: Any = None) -> None:
        self.path = path if path is not None else data_directory() / "fingerprint-unlock"
        self._connection = connection
        self._secret: str | None = None
        self._fingers: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return _("Fingerprint")

    def _call(self, path: str, interface: str, method: str, arguments: Any = None, timeout: int = _FPRINT_CALL_MS) -> Any:
        """The answer of one fprintd method. GLib.Error when it refuses or there is no such service."""
        from gi.repository import Gio

        if self._connection is None:
            self._connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        reply = self._connection.call_sync(_FPRINT, path, f"{_FPRINT}.{interface}", method, arguments, None,
                                           Gio.DBusCallFlags.NONE, timeout, None)
        return reply.unpack()

    def _device(self, timeout: int = _FPRINT_CALL_MS) -> str:
        return self._call(_FPRINT_MANAGER_PATH, "Manager", "GetDefaultDevice", timeout=timeout)[0]

    def _enrolled(self, timeout: int = _FPRINT_CALL_MS) -> tuple[str, ...]:
        """The fingers this user has set up, or none when there is no reader or no service."""
        try:
            from gi.repository import GLib
        except ImportError:
            return ()
        try:
            device = self._device(timeout)
            names = self._call(device, "Device", "ListEnrolledFingers", GLib.Variant("(s)", ("",)), timeout)[0]
        except GLib.Error:
            return ()
        return tuple(sorted(names))

    def available(self) -> bool:
        return bool(self._enrolled(timeout=3_000))

    def has_item(self) -> bool:
        """Whether the switch is on. The passphrase may still have to be typed once: see ready()."""
        return self.path.is_file()

    def ready(self) -> bool:
        return self._secret is not None and self.has_item()

    def remember(self, secret: str) -> None:
        """Keep a passphrase that just opened the vault, when the switch is on."""
        if not self.has_item():
            return
        fingers = self._enrolled()
        if not fingers:
            self.forget()
            return
        self._secret, self._fingers = secret, fingers

    def guard(self, locked: bool) -> None:
        """While the vault is locked and the passphrase is kept, close this app's memory to other programs.

        Not all the time: the desktop portal, which shows the file windows, refuses an app it
        cannot look into. An open vault is in memory anyway.
        """
        _set_memory_readable(not (locked and self._secret is not None))

    def forget(self) -> None:
        """Ask for the passphrase next time. The switch stays on."""
        self._secret, self._fingers = None, ()

    def save(self, secret: str, progress: Callable[[str], None] | None = None,
             cancelled: threading.Event | None = None) -> bool:
        """Turn the switch on after a match. When it is on already, only keep the new passphrase."""
        if not self.has_item():
            if self.verify(progress, cancelled) != "match":
                return False
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text("on\n", encoding="utf-8")
            except OSError:
                return False
        self.remember(secret)
        return True

    def read(self, reason: str, progress: Callable[[str], None] | None = None,
             cancelled: threading.Event | None = None) -> str | None:
        """The passphrase after a match, or None. Blocks: call it off the GTK loop.

        The app shows its own window while this waits, so [reason] is not used here.
        """
        if not self.ready():
            return None
        if self._enrolled() != self._fingers:
            self.forget()
            return None
        result = self.verify(progress, cancelled)
        if result == "no-match":
            self.forget()
        return self._secret if result == "match" else None

    def verify(self, progress: Callable[[str], None] | None = None,
               cancelled: threading.Event | None = None) -> str:
        """Wait for a finger: "match", "no-match" after three tries, "cancelled" or "unavailable"."""
        from gi.repository import GLib

        say = progress or (lambda text: None)
        stop = cancelled or threading.Event()
        # The reader answers with signals. They arrive in the loop of the thread that asked.
        context = GLib.MainContext.new()
        context.push_thread_default()
        try:
            return self._verify(context, say, stop)
        except GLib.Error:
            return "unavailable"
        finally:
            context.pop_thread_default()

    def _verify(self, context: Any, say: Callable[[str], None], stop: threading.Event) -> str:
        from gi.repository import Gio, GLib

        device = self._device()
        bus = self._connection
        # Any program may send a signal that says "match". Only the bus's own word on who sent it
        # counts, so listen to the address of the service, which only the system can own.
        owner = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                              "GetNameOwner", GLib.Variant("(s)", (_FPRINT,)), None,
                              Gio.DBusCallFlags.NONE, _FPRINT_CALL_MS, None).unpack()[0]
        answers: list[tuple[str, bool]] = []

        def on_status(_bus, sender, _path, _interface, _signal, parameters) -> None:
            if sender == owner:
                answers.append(parameters.unpack())

        subscription = bus.signal_subscribe(owner, f"{_FPRINT}.Device", "VerifyStatus", device, None,
                                            Gio.DBusSignalFlags.NONE, on_status)
        ticks = GLib.timeout_source_new(100)  # Wakes the loop to notice Cancel.
        ticks.set_callback(lambda *_args: True)
        ticks.attach(context)
        try:
            self._call(device, "Device", "Claim", GLib.Variant("(s)", ("",)))
            try:
                for left in reversed(range(_FPRINT_TRIES)):
                    result = self._one_finger(context, device, answers, say, stop)
                    if result != "verify-no-match":
                        return {"verify-match": "match", "cancelled": "cancelled"}.get(result, "unavailable")
                    if left:
                        say(_("That finger did not match. Try again."))
                return "no-match"
            finally:
                self._quietly(device, "Release")
        finally:
            ticks.destroy()
            bus.signal_unsubscribe(subscription)

    def _one_finger(self, context: Any, device: str, answers: list[tuple[str, bool]],
                    say: Callable[[str], None], stop: threading.Event) -> str:
        """fprintd's result for one VerifyStart, or "cancelled"."""
        from gi.repository import GLib

        answers.clear()
        self._call(device, "Device", "VerifyStart", GLib.Variant("(s)", ("any",)))
        try:
            while not stop.is_set():
                context.iteration(True)
                while answers:
                    result, done = answers.pop(0)
                    if done or result in ("verify-match", "verify-no-match", "verify-disconnected"):
                        return result
                    say(_("The reader could not see your finger well. Try again."))
            return "cancelled"
        finally:
            self._quietly(device, "VerifyStop")

    def _quietly(self, device: str, method: str) -> None:
        from gi.repository import GLib

        try:
            self._call(device, "Device", method)
        except GLib.Error:
            pass  # The reader is gone, or had already stopped.

    def remove(self) -> None:
        self.forget()
        self.path.unlink(missing_ok=True)


_store: BiometricStore | None = None
_checked = False


def store() -> BiometricStore | None:
    """This computer's biometric store when it has one set up, else None."""
    global _store, _checked
    if not _checked:
        _checked = True
        candidate: BiometricStore | None = None
        if sys.platform == "darwin":
            candidate = MacTouchID()
        elif sys.platform == "win32":
            candidate = WindowsHello()
        elif sys.platform.startswith("linux"):
            candidate = LinuxFingerprint()
        _store = candidate if candidate is not None and candidate.available() else None
    return _store
