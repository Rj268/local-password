"""The list of logins macOS offers in Safari and other apps before anyone picks Local Password.

macOS keeps this list itself (ASCredentialIdentityStore) so its AutoFill sheet can show
"mactest - Local Password" straight away. It holds what the sheet shows and nothing more:
each login's site and username, and each passkey's site, account name and ID. Passwords and
private keys stay in the encrypted vault; picking a listed login still goes to this app for
approval. The app keeps the list in step with the vault while it is unlocked, and empties it
when the person turns the list off in Settings.

macOS offers Local Password there only once it is on under System Settings, General, AutoFill &
Passwords. No app can switch itself on: request_autofill has macOS ask the person, in its own
window (macOS 15), and open_autofill_settings goes to the right page (macOS 14).
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import platform
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import macos_objc
from browser_bridge import AUTOFILL_EXTENSION
from browser_native import saved_origin
from passkey_sites import is_domain
from passkeys import passkeys_of
from recovery_words import holds_password

# Far more than a vault holds; it bounds the work for a damaged or huge vault.
MAX_IDENTITIES = 5000
# Objective-C's BOOL is a C bool on Apple Silicon and a signed char on Intel.
_BOOL_ENCODING = b"B" if platform.machine() == "arm64" else b"c"
_DOMAIN = 0  # ASCredentialServiceIdentifierType.domain


@dataclass(frozen=True, order=True)
class PasswordIdentity:
    host: str
    user: str


@dataclass(frozen=True, order=True)
class PasskeyIdentity:
    rp_id: str
    user_name: str
    credential_id: bytes
    user_handle: bytes


@dataclass(frozen=True)
class Identities:
    passwords: tuple[PasswordIdentity, ...]
    passkeys: tuple[PasskeyIdentity, ...]

    def fingerprint(self) -> str:
        """Changes whenever the list does, so an unchanged vault is not sent again."""
        digest = hashlib.sha256()
        for item in self.passwords:
            digest.update(f"p\0{item.host}\0{item.user}\n".encode())
        for key in self.passkeys:
            digest.update(f"k\0{key.rp_id}\0{key.user_name}\0".encode() + key.credential_id + b"\0"
                          + key.user_handle + b"\n")
        return digest.hexdigest()


def login_host(url: str) -> str | None:
    """The domain macOS matches a saved login against: example.com for https://www.example.com/x."""
    try:
        origin = saved_origin(url)
    except (ValueError, UnicodeError):
        return None
    host = origin[len("https://"):]
    if ":" in host:  # A port, or an IPv6 address: macOS lists neither.
        return None
    if host.startswith("www.") and "." in host[4:]:
        host = host[4:]
    return host if is_domain(host) else None


def _bytes(value: object) -> bytes | None:
    if not isinstance(value, str):
        return None
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except ValueError:
        return None


def identities(items: Iterable) -> Identities:
    """What macOS may list for the vault's [items]: no archived logins, no secrets."""
    passwords: set[PasswordIdentity] = set()
    passkeys: dict[bytes, PasskeyIdentity] = {}
    for item in items:
        if item.archived:
            continue
        if item.url and holds_password(item):
            host = login_host(item.url)
            if host:
                passwords.add(PasswordIdentity(host, item.username))
        for passkey in passkeys_of(item.extras):
            credential_id = _bytes(passkey["credential_id"])
            handle = _bytes(passkey.get("user_handle", "")) or b""
            if not credential_id or credential_id in passkeys:
                continue
            name = passkey.get("user_name") or item.username or passkey["rp_id"]
            passkeys[credential_id] = PasskeyIdentity(passkey["rp_id"], name, credential_id, handle)
    return Identities(
        tuple(sorted(passwords))[:MAX_IDENTITIES],
        tuple(sorted(passkeys.values()))[:MAX_IDENTITIES],
    )


def available() -> bool:
    """True in the Mac app with its AutoFill extension: the only copy macOS lets keep the list."""
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return False
    contents = Path(sys.executable).resolve().parents[1]
    return (contents / "PlugIns" / AUTOFILL_EXTENSION).is_dir()


class MacStore:
    """macOS's list (ASCredentialIdentityStore). Calls return False when macOS refuses or lacks it."""

    def __init__(self) -> None:
        self._objc = macos_objc.load("AuthenticationServices")

    def _store(self) -> int | None:
        if self._objc is None:
            return None
        return self._objc.send(self._objc.cls("ASCredentialIdentityStore"), "sharedStore")

    def replace(self, found: Identities) -> bool:
        """Make macOS's list exactly [found]."""
        objc = self._objc
        store = self._store()
        if objc is None or not store or not objc.cls("ASPasskeyCredentialIdentity"):
            return False
        made: list[int] = []  # Made with alloc/init: released below.
        listed: list[int] = []
        try:
            with objc.pool():
                for login in found.passwords:
                    service = objc.send(objc.send(objc.cls("ASCredentialServiceIdentifier"), "alloc"),
                                        "initWithIdentifier:type:", objc.string(login.host), _DOMAIN,
                                        argtypes=[macos_objc.pointer, ctypes.c_long])
                    if not service:
                        continue
                    made.append(service)
                    identity = objc.send(objc.send(objc.cls("ASPasswordCredentialIdentity"), "alloc"),
                                         "initWithServiceIdentifier:user:recordIdentifier:", service,
                                         objc.string(login.user), None,
                                         argtypes=[macos_objc.pointer] * 3)
                    if identity:
                        made.append(identity)
                        listed.append(identity)
                for key in found.passkeys:
                    identity = objc.send(objc.send(objc.cls("ASPasskeyCredentialIdentity"), "alloc"),
                                         "initWithRelyingPartyIdentifier:userName:credentialID:userHandle:"
                                         "recordIdentifier:",
                                         objc.string(key.rp_id), objc.string(key.user_name),
                                         objc.data(key.credential_id), objc.data(key.user_handle), None,
                                         argtypes=[macos_objc.pointer] * 5)
                    if identity:
                        made.append(identity)
                        listed.append(identity)
                # The completion handler may be nil: the list is replaced in the background.
                objc.send(store, "replaceCredentialIdentityEntries:completion:", objc.array(listed), None,
                          restype=None, argtypes=[macos_objc.pointer, macos_objc.pointer])
            return True
        finally:
            for value in made:
                objc.release(value)

    def clear(self) -> bool:
        """Empty macOS's list of Local Password logins."""
        objc = self._objc
        store = self._store()
        if objc is None or not store:
            return False
        objc.send(store, "removeAllCredentialIdentitiesWithCompletion:", None,
                  restype=None, argtypes=[macos_objc.pointer])
        return True

    # The AutoFill switch itself (ASSettingsHelper).

    _REQUEST = "requestToTurnOnCredentialProviderExtensionWithCompletionHandler:"
    _OPEN = "openCredentialProviderAppSettingsWithCompletionHandler:"

    def can_request_autofill(self) -> bool:
        """Whether this macOS can ask the person to turn AutoFill on for this app (macOS 15)."""
        objc = self._objc
        return objc is not None and objc.responds(objc.cls("ASSettingsHelper"), self._REQUEST)

    def request_autofill(self, answered: Callable[[bool], None]) -> bool:
        """Have macOS ask; [answered] gets whether AutoFill is on afterwards, on any thread.

        macOS asks nothing when it is already on. False when this macOS cannot ask. Call it on
        the main thread. macOS ignores a second request within 10 seconds.
        """
        objc = self._objc
        if objc is None or not self.can_request_autofill():
            return False
        with objc.pool():
            objc.send(objc.cls("ASSettingsHelper"), self._REQUEST,
                      objc.block(lambda on: answered(bool(on)), ctypes.c_bool, _BOOL_ENCODING),
                      restype=None, argtypes=[macos_objc.pointer])
        return True

    def open_autofill_settings(self) -> bool:
        """Open System Settings at AutoFill & Passwords (macOS 14 or later)."""
        objc = self._objc
        helper = objc.cls("ASSettingsHelper") if objc is not None else None
        if objc is None or not objc.responds(helper, self._OPEN):
            return False
        with objc.pool():
            objc.send(helper, self._OPEN, None, restype=None, argtypes=[macos_objc.pointer])
        return True

    def autofill_enabled(self, answered: Callable[[bool], None]) -> bool:
        """Ask macOS whether AutoFill is on for this app; [answered] runs on any thread."""
        objc = self._objc
        store = self._store()
        if objc is None or not store:
            return False

        def got(state: int | None) -> None:
            answered(bool(objc.send(state, "isEnabled", restype=ctypes.c_bool)))

        with objc.pool():
            objc.send(store, "getCredentialIdentityStoreStateWithCompletion:",
                      objc.block(got, macos_objc.pointer, b"@"),
                      restype=None, argtypes=[macos_objc.pointer])
        return True
