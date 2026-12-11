"""Passkey signing: create a passkey and sign in with it, the WebAuthn way. No I/O.

Everything here happens on this device: the private key stays in the vault and
nothing is sent anywhere. The browser or Android asks for a new passkey or a
sign-in; this module builds the answer a website expects, using the same bytes
as Android's PasskeySigning.kt. Both are checked against
android/vault/src/test/resources/passkey_signing_vectors.json
(see docs/PASSKEYS.md).

Rules: the key is ES256 (P-256 with SHA-256); attestation is "none"; the
signature counter is always 0; user present is always set, user verified only
when the user unlocked for this request, and backup eligible and backed up are
set because the vault is copied between devices. Checking that a website may
use a passkey's rp_id is the caller's job and happens before anything here.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

import passkeys

# Local Password's AAGUID: one fixed random value, the same on every device, so
# websites can show "Local Password" next to a passkey. It is not secret.
AAGUID = bytes.fromhex("b2dda68e9b5147769a7431a91301b716")
FLAG_USER_PRESENT = 0x01
FLAG_USER_VERIFIED = 0x04
FLAG_BACKUP_ELIGIBLE = 0x08
FLAG_BACKED_UP = 0x10
FLAG_ATTESTED = 0x40
CREDENTIAL_ID_BYTES = 16
MAX_USER_HANDLE_BYTES = 64
CREATE = "webauthn.create"
GET = "webauthn.get"
_BASE64URL = re.compile(r"[A-Za-z0-9_-]*")


class PasskeyError(ValueError):
    """The request or the stored passkey can't be used; nothing was signed."""


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def from_b64url(text: str) -> bytes:
    """Strict base64url without padding; anything else is a PasskeyError."""
    if not isinstance(text, str) or _BASE64URL.fullmatch(text) is None or len(text) % 4 == 1:
        raise PasskeyError("not base64url")
    data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if b64url(data) != text:
        raise PasskeyError("not base64url")
    return data


def _cbor_head(major: int, value: int) -> bytes:
    if value < 24:
        return bytes([major << 5 | value])
    for extra, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if value < 1 << (8 * size):
            return bytes([major << 5 | extra]) + value.to_bytes(size, "big")
    raise PasskeyError("number too large for CBOR")


def cbor(value: object) -> bytes:
    """CTAP2 canonical CBOR for the few types WebAuthn needs.

    Integers, byte strings, text, lists and maps. Map keys are ordered by their
    encoded bytes, shorter first, so every device writes the same bytes.
    """
    if isinstance(value, bool) or value is None:
        raise PasskeyError("unsupported CBOR value")
    if isinstance(value, int):
        return _cbor_head(0, value) if value >= 0 else _cbor_head(1, -1 - value)
    if isinstance(value, (bytes, bytearray)):
        return _cbor_head(2, len(value)) + bytes(value)
    if isinstance(value, str):
        encoded = value.encode("utf-8")
        return _cbor_head(3, len(encoded)) + encoded
    if isinstance(value, list):
        return _cbor_head(4, len(value)) + b"".join(cbor(item) for item in value)
    if isinstance(value, dict):
        pairs = sorted(((cbor(key), cbor(item)) for key, item in value.items()), key=lambda pair: (len(pair[0]), pair[0]))
        if len({key for key, _item in pairs}) != len(pairs):
            raise PasskeyError("duplicate CBOR map key")
        return _cbor_head(5, len(pairs)) + b"".join(key + item for key, item in pairs)
    raise PasskeyError("unsupported CBOR value")


def private_key_of(passkey: dict) -> ec.EllipticCurvePrivateKey:
    """The passkey's P-256 key; a PasskeyError for any other kind of key."""
    if not passkeys.is_valid(passkey) or passkey["algorithm"] != passkeys.ES256:
        raise PasskeyError("unsupported passkey")
    try:
        key = serialization.load_der_private_key(from_b64url(passkey["private_key"]), password=None)
    except (ValueError, TypeError) as error:
        raise PasskeyError("unreadable passkey key") from error
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise PasskeyError("unsupported passkey key")
    return key


def cose_key(public_key: ec.EllipticCurvePublicKey) -> bytes:
    """The public key as a COSE EC2 key: kty 2, alg -7, crv 1 (P-256), x, y."""
    numbers = public_key.public_numbers()
    return cbor({1: 2, 3: passkeys.ES256, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")})


def spki(public_key: ec.EllipticCurvePublicKey) -> bytes:
    """The public key as DER SubjectPublicKeyInfo, which getPublicKey() returns."""
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def authenticator_data(rp_id: str, *, user_verified: bool, credential_id: bytes | None = None,
                       public_key: ec.EllipticCurvePublicKey | None = None) -> bytes:
    """rpIdHash, flags, a zero counter and, when creating, the new credential."""
    flags = FLAG_USER_PRESENT | FLAG_BACKUP_ELIGIBLE | FLAG_BACKED_UP
    if user_verified:
        flags |= FLAG_USER_VERIFIED
    data = hashlib.sha256(rp_id.encode("utf-8")).digest() + bytes([flags]) + bytes(4)
    if credential_id is None:
        return data
    if public_key is None:
        raise PasskeyError("a new credential needs its public key")
    data = data[:32] + bytes([flags | FLAG_ATTESTED]) + data[33:]
    return data + AAGUID + len(credential_id).to_bytes(2, "big") + credential_id + cose_key(public_key)


def attestation_object(auth_data: bytes) -> bytes:
    """Attestation format "none": no statement, only the authenticator data."""
    return cbor({"fmt": "none", "attStmt": {}, "authData": auth_data})


def _json_string(text: str) -> str:
    """A JSON string as WebAuthn's CCDToString writes it."""
    out = ['"']
    for character in text:
        code = ord(character)
        if character in '"\\':
            out.append("\\" + character)
        elif character in "\b\f\n\r\t":
            out.append({"\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}[character])
        elif code < 0x20 or 0xD800 <= code <= 0xDFFF:
            out.append(f"\\u{code:04x}")
        else:
            out.append(character)
    out.append('"')
    return "".join(out)


def client_data_json(kind: str, challenge: bytes, origin: str) -> bytes:
    """The client data a browser would make, in WebAuthn's fixed field order."""
    if kind not in (CREATE, GET):
        raise PasskeyError("unknown request type")
    if not challenge:
        raise PasskeyError("empty challenge")
    text = ('{"type":' + _json_string(kind) + ',"challenge":' + _json_string(b64url(challenge))
            + ',"origin":' + _json_string(origin) + ',"crossOrigin":false}')
    return text.encode("utf-8")


def sign(private_key: ec.EllipticCurvePrivateKey, auth_data: bytes, client_data_hash: bytes) -> bytes:
    """ECDSA P-256 SHA-256 over authenticator data and the client data hash, DER encoded."""
    return private_key.sign(auth_data + client_data_hash, ec.ECDSA(hashes.SHA256()))


def verify(public_key: ec.EllipticCurvePublicKey, auth_data: bytes, client_data_hash: bytes, signature: bytes) -> bool:
    try:
        public_key.verify(signature, auth_data + client_data_hash, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        return False
    return True


def _one_line(text: str) -> str:
    return text.replace("\r", " ").replace("\n", " ").strip(" ")[: passkeys.MAX_TEXT_LENGTH]


def new_passkey(rp_id: str, rp_name: str, user_handle: bytes, user_name: str, user_display_name: str,
                now: str) -> dict:
    """A new passkey to save with a login: a fresh P-256 key and credential ID."""
    if not 0 < len(user_handle) <= MAX_USER_HANDLE_BYTES:
        raise PasskeyError("the user handle must be 1 to 64 bytes")
    key = ec.generate_private_key(ec.SECP256R1())
    passkey = {
        "credential_id": b64url(os.urandom(CREDENTIAL_ID_BYTES)),
        "rp_id": rp_id,
        "rp_name": _one_line(rp_name),
        "user_handle": b64url(user_handle),
        "user_name": _one_line(user_name),
        "user_display_name": _one_line(user_display_name),
        "algorithm": passkeys.ES256,
        "private_key": b64url(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption())),
        "created": now,
        "last_used": "",
    }
    if not passkeys.is_valid(passkey):
        raise PasskeyError("this website's passkey details can't be saved")
    return passkey


def registration_response(passkey: dict, client_data: bytes, *, user_verified: bool) -> dict:
    """The PublicKeyCredential (as JSON) that answers a create request."""
    key = private_key_of(passkey)
    credential = from_b64url(passkey["credential_id"])
    auth_data = authenticator_data(passkey["rp_id"], user_verified=user_verified, credential_id=credential,
                                   public_key=key.public_key())
    return {
        "id": passkey["credential_id"],
        "rawId": passkey["credential_id"],
        "type": "public-key",
        "authenticatorAttachment": "platform",
        "response": {
            "clientDataJSON": b64url(client_data),
            "attestationObject": b64url(attestation_object(auth_data)),
            "authenticatorData": b64url(auth_data),
            "publicKey": b64url(spki(key.public_key())),
            "publicKeyAlgorithm": passkeys.ES256,
            "transports": ["internal"],
        },
        "clientExtensionResults": {"credProps": {"rk": True}},
    }


def assertion(passkey: dict, client_data_hash: bytes, *, user_verified: bool) -> tuple[bytes, bytes]:
    """Authenticator data and signature for a sign-in, from the client data hash."""
    if len(client_data_hash) != 32:
        raise PasskeyError("the client data hash must be 32 bytes")
    key = private_key_of(passkey)
    auth_data = authenticator_data(passkey["rp_id"], user_verified=user_verified)
    return auth_data, sign(key, auth_data, client_data_hash)


def authentication_response(passkey: dict, client_data: bytes, *, user_verified: bool) -> dict:
    """The PublicKeyCredential (as JSON) that answers a sign-in request."""
    auth_data, signature = assertion(passkey, hashlib.sha256(client_data).digest(), user_verified=user_verified)
    response = {
        "clientDataJSON": b64url(client_data),
        "authenticatorData": b64url(auth_data),
        "signature": b64url(signature),
    }
    if passkey.get("user_handle"):
        response["userHandle"] = passkey["user_handle"]
    return {
        "id": passkey["credential_id"],
        "rawId": passkey["credential_id"],
        "type": "public-key",
        "authenticatorAttachment": "platform",
        "response": response,
        "clientExtensionResults": {},
    }
