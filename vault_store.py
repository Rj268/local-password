"""The vault file: its format, keys, locks, backups, merges, and CSV import and export.

No GTK. password_app re-exports these names for older callers.
"""

from __future__ import annotations

import csv
import errno
import hashlib
import io
import json
import os
import re
import secrets
import sys
import tempfile
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from itertools import chain, count
from pathlib import Path
from typing import IO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

import random_password_generator as generator
from i18n import _, ngettext
from totp import MAX_TOTP_LENGTH, TOTP_KEY, clean_totp, entry_totp
from vault_model import (
    KNOWN_ENTRY_KEYS,
    MAX_NAME_LENGTH,
    MAX_PASSWORD_HISTORY,
    PasswordRevision,
    SavedPassword,
    _password_line,
    clean_category,
    clean_name,
    clean_notes,
    clean_url,
    clean_username,
    distinct_names,
    name_key,
    stored_password,
    utc_now,
    with_changed_password,
)
from passkeys import with_merged
from sign_in import CODE_ONLY, ORDINARY, PASSKEY_ONLY, file_level, has_code, needs_no_password

MIN_PASSPHRASE_LENGTH = generator.PASSPHRASE_MIN_LENGTH
RECOVERY_WORD_COUNT = 8
# scrypt memory is 128 * N * r bytes. New keys use 2**17 (128 MiB) from 1.37.0; earlier
# releases used 2**15 (32 MiB). A vault keeps its N until both its secrets are chosen
# again (a passphrase change, or adding a recovery key to an LPV1 vault), because the
# recovery key is never stored and both wraps share the header's N.
SCRYPT_N = 2**17
# Readers accept up to 2^18 (256 MiB), as every release since 1.36.0 does.
MAX_READ_SCRYPT_N = 2**18
# Plaintext layout version written in the {"version": ...} wrapper from 1.37.0.
# Releases from 1.36.0 read it; the bare list of entries is still read.
PLAINTEXT_VERSION = 2
# Written instead of 2 only when the vault holds a login with a passkey and no
# password, which 1.37.0 and earlier would read as damaged (docs/PASSKEYS.md).
PASSKEY_PLAINTEXT_VERSION = 3
# Written when the vault holds a login with only a website code, which 1.39.0 and
# earlier would read as damaged (docs/WEBSITE_CODES.md).
CODE_PLAINTEXT_VERSION = 4
_VERSIONS = {
    ORDINARY: PLAINTEXT_VERSION,
    PASSKEY_ONLY: PASSKEY_PLAINTEXT_VERSION,
    CODE_ONLY: CODE_PLAINTEXT_VERSION,
}
SCRYPT_R = 8
SCRYPT_P = 1
VAULT_MAGIC = b"LPV1"
VAULT_MAGIC_V2 = b"LPV2"
WRAP_LEN = 60
MAX_VAULT_BACKUPS = 10
VAULT_BACKUP_INTERVAL_SECONDS = 24 * 60 * 60
VAULT_BACKUP_PREFIX = "saved-"
VAULT_BACKUP_SUFFIX = ".vault"
VAULT_BACKUP_STAMP_FORMAT = "%Y%m%dT%H%M%S%fZ"
VAULT_BACKUP_DAILY_TAG = "auto"


def data_directory() -> Path:
    """Per-user folder for saved passwords. Windows uses Local AppData."""
    data_home = os.environ.get("XDG_DATA_HOME")
    if data_home:
        return Path(data_home)
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local)
        return Path.home() / "AppData" / "Local"
    if sys.platform == "darwin":
        legacy = Path.home() / ".local" / "share"
        if (legacy / "local-password" / "saved.vault").is_file() or (legacy / "local-password" / "saved.txt").is_file():
            return legacy
        return Path.home() / "Library" / "Application Support"
    return Path.home() / ".local" / "share"


def saved_passwords_path() -> Path:
    """Per-user file for passwords the person chose to keep."""
    return data_directory() / "local-password" / "saved.txt"


def is_vault_blob(blob: bytes) -> bool:
    return len(blob) >= 48 and blob.startswith((VAULT_MAGIC, VAULT_MAGIC_V2))


def read_vault_blob(path: Path | None = None) -> bytes:
    path = vault_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The vault file is a symbolic link."))
    if not path.is_file():
        raise ValueError(_("There is no vault on this computer yet."))
    blob = path.read_bytes()
    if not is_vault_blob(blob):
        raise ValueError(_("The vault file is damaged."))
    return blob


def _legacy_name(used: set[str]) -> str:
    name = _("Untitled")
    number = 2
    while name_key(name) in used:
        name = _("Untitled {number}").format(number=number)
        number += 1
    return name


def _record_from_line(line: str, used: set[str]) -> SavedPassword:
    try:
        parsed = json.loads(line)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict) and isinstance(parsed.get("name"), str) and isinstance(parsed.get("password"), str):
        item = SavedPassword(clean_name(parsed["name"]), _password_line(parsed["password"]))
    else:
        item = SavedPassword(_legacy_name(used), _password_line(line))
    return item


def load_saved_passwords(path: Path | None = None) -> list[SavedPassword]:
    """Read named passwords. A missing file means none are saved.

    Older files stored one password per line. Those load with the name Untitled.
    """
    path = saved_passwords_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The vault file is a symbolic link."))
    if not path.exists():
        return []
    if not path.is_file():
        raise ValueError(_("The vault file is not a regular file."))
    used: set[str] = set()
    saved: list[SavedPassword] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        item = _record_from_line(line, used)
        if name_key(item.name) in used:
            continue
        used.add(name_key(item.name))
        saved.append(item)
    return saved


def remember_named(
    existing: list[SavedPassword],
    name: str,
    passwords: list[str],
    *, replace_existing: bool = False,
) -> list[SavedPassword]:
    """Create entries without replacing any saved password."""
    label = clean_name(name)
    if not passwords:
        raise ValueError(_("There is no password to save."))
    names = [label] if len(passwords) == 1 else [f"{label} {i}" for i in range(1, len(passwords) + 1)]
    for entry_name in names:
        clean_name(entry_name)
    taken = {name_key(entry.name) for entry in existing}
    if not replace_existing and any(name_key(entry_name) in taken for entry_name in names):
        raise ValueError(_("A login already uses that name. Choose a different name, or use Edit in Vault to update it. Nothing was replaced."))
    now = utc_now()
    fresh = [SavedPassword(n, _password_line(p), created=now, modified=now) for n, p in zip(names, passwords)]
    if replace_existing:
        by_name = {name_key(entry.name): entry for entry in existing}
        fresh = [with_changed_password(by_name[name_key(item.name)], item.password)
                 if name_key(item.name) in by_name else item for item in fresh]
        changed = {name_key(item.name) for item in fresh}
        return fresh + [item for item in existing if name_key(item.name) not in changed]
    return fresh + list(existing)


def upsert_entry(existing: list[SavedPassword], item: SavedPassword, *, previous_name: str | None = None) -> list[SavedPassword]:
    """Insert or replace one vault entry. Renames drop the old name."""
    label = clean_name(item.name, any_length=item.name == previous_name)
    if any(name_key(entry.name) == name_key(label) and entry.name != previous_name for entry in existing):
        raise ValueError(_("A login already uses that name. Choose a different name. Nothing was replaced."))
    if previous_name is not None and not any(entry.name == previous_name for entry in existing):
        raise ValueError(_("That login is gone."))
    now = utc_now()
    drop = {label, previous_name}
    prior = next((entry for entry in existing if entry.name in drop), None)

    def saved_as(field: str) -> bool:
        """A field that is not being changed may stay as long as it was saved."""
        return prior is not None and getattr(prior, field) == getattr(item, field)

    stamped = replace(
        item,
        name=label,
        password=stored_password(item),
        username=clean_username(item.username, any_length=saved_as("username")),
        url=clean_url(item.url, any_length=saved_as("url")),
        notes=clean_notes(item.notes, any_length=saved_as("notes")),
        category=clean_category(item.category, any_length=saved_as("category")),
        created=prior.created if prior and prior.created else (item.created or now),
        modified=now,
        last_used=item.last_used or (prior.last_used if prior else ""),
        history=tuple(item.history),
        extras=dict(item.extras),
    )
    kept = [entry for entry in existing if entry.name not in drop]
    return [stamped] + kept


@dataclass(frozen=True)
class VaultKey:
    key: bytes
    salt: bytes
    n: int
    r: int
    p: int
    recovery_salt: bytes = b""
    passphrase_wrap: bytes = b""
    recovery_wrap: bytes = b""


def vault_path() -> Path:
    """Encrypted file that holds saved passwords."""
    return saved_passwords_path().with_name("saved.vault")


def require_passphrase(passphrase: str) -> str:
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(
            _("Use at least {MIN_PASSPHRASE_LENGTH} characters for the passphrase.").format(MIN_PASSPHRASE_LENGTH=MIN_PASSPHRASE_LENGTH)
        )
    return passphrase


def normalize_recovery_key(recovery_key: str) -> str:
    """Ignore case and extra spaces so a written key still matches."""
    return " ".join(recovery_key.casefold().split())


def new_recovery_key() -> str:
    """Eight random words. This key is shown once and is not stored."""
    words = generator.load_wordlist()
    return " ".join(secrets.choice(words) for _ in range(RECOVERY_WORD_COUNT))


RECOVERY_CHECK_WORDS = 2


def recovery_check_positions() -> tuple[int, ...]:
    """Pick which words of the recovery key to ask back, as 0-based positions in order."""
    chosen = secrets.SystemRandom().sample(range(RECOVERY_WORD_COUNT), RECOVERY_CHECK_WORDS)
    return tuple(sorted(chosen))


def recovery_words_match(recovery_key: str, positions: tuple[int, ...], answers: list[str]) -> bool:
    """True when each answer is the recovery-key word at its position, ignoring case and spaces."""
    words = normalize_recovery_key(recovery_key).split()
    if len(answers) != len(positions):
        return False
    return all(
        0 <= position < len(words) and normalize_recovery_key(answer) == words[position]
        for position, answer in zip(positions, answers)
    )


def recovery_sheet_text(recovery_key: str, created: date | None = None) -> str:
    """The text of a printable recovery sheet. It holds the key, so keep the paper safe."""
    created = created or date.today()
    words = normalize_recovery_key(recovery_key).split()
    numbered = "\n".join(f"  {index:>2}. {word}" for index, word in enumerate(words, start=1))
    return (
        _(
            "Local Password recovery key\nCreated {value}\n\n{numbered}\n\nThis key opens "
            "your vault if you forget the passphrase.\nAnyone with this "
            "sheet and your vault file can open the vault.\nKeep it somewhere safe "
            "and private. Changing the passphrase replaces this key.\n"
        ).format(value=created.isoformat(), numbered=numbered)
    )


def require_recovery_key(recovery_key: str) -> str:
    normalized = normalize_recovery_key(recovery_key)
    if len(normalized.split()) != RECOVERY_WORD_COUNT:
        raise ValueError(_("The recovery key is not complete."))
    return normalized


def passphrase_forms(secret: str) -> list[str]:
    """The byte forms of a passphrase to try at unlock, in order.

    The same accented text can arrive composed (NFC) or decomposed (NFD)
    depending on the keyboard and system. New keys use NFC. Vaults sealed
    before that used the text as typed, which was almost always one of the
    two, so trying both plus the exact input keeps them opening.
    """
    forms: list[str] = []
    for form in (unicodedata.normalize("NFC", secret), unicodedata.normalize("NFD", secret), secret):
        if form not in forms:
            forms.append(form)
    return forms


def new_vault_key(passphrase: str, recovery_key: str, *, n: int = SCRYPT_N) -> VaultKey:
    """Derive an LPV2 key. The passphrase and recovery key are not kept."""
    require_passphrase(passphrase)
    passphrase = unicodedata.normalize("NFC", passphrase)
    salt = os.urandom(16)
    normalized = require_recovery_key(recovery_key)
    recovery_salt = os.urandom(16)
    header = _v2_header(n, SCRYPT_R, SCRYPT_P, salt, recovery_salt)
    dek = os.urandom(32)
    passphrase_wrap = _wrap_dek(_derive_key(passphrase, salt, n, SCRYPT_R, SCRYPT_P), dek, header)
    recovery_wrap = _wrap_dek(
        _derive_key(normalized, recovery_salt, n, SCRYPT_R, SCRYPT_P),
        dek,
        header,
    )
    return VaultKey(dek, salt, n, SCRYPT_R, SCRYPT_P, recovery_salt, passphrase_wrap, recovery_wrap)


def _derive_key(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    if r != SCRYPT_R or p != SCRYPT_P or n < 2**14 or n > MAX_READ_SCRYPT_N or n & (n - 1):
        raise ValueError(_("The vault file is damaged."))
    kdf = Scrypt(salt=salt, length=32, n=n, r=r, p=p)
    return kdf.derive(passphrase.encode("utf-8"))


def _entry_to_json(item: SavedPassword) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": clean_name(item.name, any_length=True),
        "password": stored_password(item),
    }
    if item.username:
        payload["username"] = clean_username(item.username, any_length=True)
    if item.url:
        payload["url"] = clean_url(item.url, any_length=True)
    if item.notes:
        payload["notes"] = clean_notes(item.notes, any_length=True)
    if item.category:
        payload["category"] = clean_category(item.category, any_length=True)
    if item.favorite:
        payload["favorite"] = True
    if item.archived:
        payload["archived"] = True
    if item.created:
        payload["created"] = item.created
    if item.modified:
        payload["modified"] = item.modified
    if item.last_used:
        payload["last_used"] = item.last_used
    if item.history:
        payload["history"] = [
            (
                {"password": revision.password, "replaced_at": revision.replaced_at}
                if revision.replaced_at
                else {"password": revision.password}
            )
            for revision in item.history
        ]
    for key, value in item.extras.items():
        if key not in KNOWN_ENTRY_KEYS:
            payload[key] = value
    return payload


def _history_from_json(value: object) -> tuple[PasswordRevision, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(_("The vault file is damaged."))
    revisions: list[PasswordRevision] = []
    for entry in value:
        if not isinstance(entry, dict):
            raise ValueError(_("The vault file is damaged."))
        password = entry.get("password")
        replaced_at = entry.get("replaced_at", "")
        if not isinstance(password, str):
            raise ValueError(_("The vault file is damaged."))
        if replaced_at is None:
            replaced_at = ""
        if not isinstance(replaced_at, str):
            raise ValueError(_("The vault file is damaged."))
        try:
            secret = _password_line(password)
        except ValueError as exc:
            raise ValueError(_("The vault file is damaged.")) from exc
        if any(secret == kept.password for kept in revisions):
            continue
        revisions.append(PasswordRevision(secret, replaced_at.strip()))
        if len(revisions) >= MAX_PASSWORD_HISTORY:
            break
    return tuple(revisions)


def _entry_from_json(entry: dict) -> SavedPassword:
    if not isinstance(entry.get("name"), str) or not isinstance(entry.get("password"), str):
        raise ValueError(_("The vault file is damaged."))
    username = entry.get("username", "")
    url = entry.get("url", "")
    notes = entry.get("notes", "")
    category = entry.get("category", "")
    favorite = entry.get("favorite", False)
    archived = entry.get("archived", False)
    created = entry.get("created", "")
    modified = entry.get("modified", "")
    last_used = entry.get("last_used", "")
    if username is None:
        username = ""
    if url is None:
        url = ""
    if notes is None:
        notes = ""
    if category is None:
        category = ""
    if created is None:
        created = ""
    if modified is None:
        modified = ""
    if last_used is None:
        last_used = ""
    if not isinstance(username, str) or not isinstance(url, str) or not isinstance(notes, str):
        raise ValueError(_("The vault file is damaged."))
    if not isinstance(category, str) or not isinstance(created, str) or not isinstance(modified, str):
        raise ValueError(_("The vault file is damaged."))
    if not isinstance(last_used, str):
        raise ValueError(_("The vault file is damaged."))
    if not isinstance(favorite, bool) or not isinstance(archived, bool):
        raise ValueError(_("The vault file is damaged."))
    history = _history_from_json(entry.get("history"))
    extras = {
        key: value
        for key, value in entry.items()
        if key not in KNOWN_ENTRY_KEYS
    }
    password = entry["password"]
    if not (password == "" and needs_no_password(extras)):
        password = _password_line(password)
    return SavedPassword(
        clean_name(entry["name"], any_length=True),
        password,
        username=clean_username(username, any_length=True),
        url=clean_url(url, any_length=True),
        notes=clean_notes(notes, any_length=True),
        category=clean_category(category, any_length=True),
        favorite=favorite,
        archived=archived,
        created=created.strip(),
        modified=modified.strip(),
        last_used=last_used.strip(),
        history=history,
        extras=extras,
    )


def _encode_saved(items: list[SavedPassword]) -> bytes:
    # "meta" is reserved for later releases; they must not rely on this one keeping it.
    entries = [_entry_to_json(item) for item in items]
    version = _VERSIONS[file_level(entries)]
    payload = {"version": version, "entries": entries, "meta": {}}
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _decode_saved(raw: bytes) -> list[SavedPassword]:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(_("The vault file is damaged.")) from exc
    if isinstance(parsed, dict):
        parsed = _entries_from_versioned(parsed)
    if not isinstance(parsed, list):
        raise ValueError(_("The vault file is damaged."))
    saved: list[SavedPassword] = []
    used: set[str] = set()
    for entry in parsed:
        if not isinstance(entry, dict):
            raise ValueError(_("The vault file is damaged."))
        try:
            item = _entry_from_json(entry)
        except ValueError as exc:
            raise ValueError(_("The vault file is damaged.")) from exc
        if item.name in used:
            continue
        used.add(item.name)
        saved.append(item)
    # Names that differ only in letter case, from older versions or other apps, are renamed.
    return distinct_names(saved)


def newer_vault_message() -> str:
    return _("This vault was saved by a newer version of Local Password. Update this app to open it.")


def _entries_from_versioned(wrapper: dict) -> object:
    """The entries inside {"version": 2, "entries": [...], "meta": {...}}.

    Written from 1.37.0 and read from 1.36.0. Earlier releases wrote the bare
    list, which is still read. Unknown keys are ignored, and "meta" is reserved.
    """
    version = wrapper.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < PLAINTEXT_VERSION:
        raise ValueError(_("The vault file is damaged."))
    if version > CODE_PLAINTEXT_VERSION:
        raise ValueError(newer_vault_message())
    meta = wrapper.get("meta", {})
    if not isinstance(meta, dict):
        raise ValueError(_("The vault file is damaged."))
    return wrapper.get("entries")


def _prefer_text(left: str, right: str) -> str:
    return left if left.strip() else right


def _merge_histories(
    left: tuple[PasswordRevision, ...],
    right: tuple[PasswordRevision, ...],
    *,
    current_password: str,
) -> tuple[PasswordRevision, ...]:
    merged: list[PasswordRevision] = []
    for revision in (*left, *right):
        try:
            secret = _password_line(revision.password)
        except ValueError:
            continue
        if secret == current_password:
            continue
        if any(secret == kept.password for kept in merged):
            continue
        merged.append(PasswordRevision(secret, revision.replaced_at))
        if len(merged) >= MAX_PASSWORD_HISTORY:
            break
    return tuple(merged)


def _merge_matching_entry(local: SavedPassword, incoming: SavedPassword) -> SavedPassword:
    """Same password: keep one row and fill empty optional fields from the other copy."""
    favorites = local.favorite or incoming.favorite
    archived = local.archived and incoming.archived
    extras = dict(local.extras)
    for key, value in incoming.extras.items():
        extras.setdefault(key, value)
    extras = with_merged(extras, [local.extras, incoming.extras])
    created = local.created or incoming.created
    modified = max(local.modified, incoming.modified) if local.modified and incoming.modified else (
        local.modified or incoming.modified
    )
    last_used = max(local.last_used, incoming.last_used) if local.last_used and incoming.last_used else (
        local.last_used or incoming.last_used
    )
    return SavedPassword(
        local.name,
        local.password,
        username=_prefer_text(local.username, incoming.username),
        url=_prefer_text(local.url, incoming.url),
        notes=_prefer_text(local.notes, incoming.notes),
        category=_prefer_text(local.category, incoming.category),
        favorite=favorites,
        archived=archived,
        created=created,
        modified=modified,
        last_used=last_used,
        history=_merge_histories(local.history, incoming.history, current_password=local.password),
        extras=extras,
    )


def _v2_header(n: int, r: int, p: int, passphrase_salt: bytes, recovery_salt: bytes) -> bytes:
    return (
        VAULT_MAGIC_V2
        + n.to_bytes(4, "big")
        + r.to_bytes(4, "big")
        + p.to_bytes(4, "big")
        + passphrase_salt
        + recovery_salt
    )


def _wrap_dek(kek: bytes, dek: bytes, header: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(kek).encrypt(nonce, dek, header)


def _unwrap_dek(kek: bytes, wrapped: bytes, header: bytes) -> bytes:
    if len(wrapped) != WRAP_LEN:
        raise ValueError(_("The vault file is damaged."))
    nonce, ciphertext = wrapped[:12], wrapped[12:]
    return AESGCM(kek).decrypt(nonce, ciphertext, header)


VAULT_CHANGED_MESSAGE = (
    _("The vault was changed by another Local Password window or another app since it was "
    "opened here. Your change was not saved. The latest version is shown; make the change again.")
)


class VaultChangedError(ValueError):
    """The vault file changed on disk since this window last read or wrote it."""


_ANY_FINGERPRINT = object()
LEGACY_READ_ONLY_MESSAGE = _(
    "This vault was made by an older version and has no recovery key, so it can only be read. "
    "Lock it, unlock it again and add the recovery key it offers, then save your change."
)


def vault_fingerprint(path: Path | None = None) -> str | None:
    """SHA-256 of the vault file's bytes, or None when there is no file."""
    path = vault_path() if path is None else path
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


# msvcrt reports a held lock as EACCES (non-blocking) or EDEADLOCK (after retrying).
_LOCK_HELD_ERRNOS = frozenset(
    {errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, getattr(errno, "EDEADLOCK", errno.EDEADLK)}
)
# Some network and FUSE folders cannot lock at all; the app then runs as it did before locks.
_LOCK_UNSUPPORTED_ERRNOS = frozenset(
    {errno.ENOLCK, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EINVAL, errno.ENOSYS}
)


def _lock_stream(stream, *, blocking: bool) -> None:
    """Take an OS lock on an open file. The OS drops it if the process exits."""
    if sys.platform == "win32":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))


def _unlock_stream(stream) -> None:
    if sys.platform == "win32":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@contextmanager
def _vault_write_lock(path: Path):
    """Serialize check-and-replace of the vault file across processes."""
    with open(path.with_name(path.name + ".lock"), "a+b") as stream:
        try:
            _lock_stream(stream, blocking=True)
        except OSError as exc:
            if exc.errno not in _LOCK_UNSUPPORTED_ERRNOS:
                raise
            yield
            return
        try:
            yield
        finally:
            _unlock_stream(stream)


class InstanceLock:
    """Held while the app runs, so a second copy does not edit the same vault."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._stream: IO[bytes] | None = None

    def acquire(self) -> bool:
        """False only when another running copy holds the lock."""
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            stream = open(self.path, "a+b")
        except OSError:
            return True
        try:
            _lock_stream(stream, blocking=False)
        except OSError as exc:
            stream.close()
            return exc.errno not in _LOCK_HELD_ERRNOS
        self._stream = stream
        return True

    def release(self) -> None:
        if self._stream is None:
            return
        try:
            _unlock_stream(self._stream)
        except OSError:
            pass
        self._stream.close()
        self._stream = None


def instance_lock_path() -> Path:
    return vault_path().with_name(".instance.lock")


def fsync_directory(directory: Path) -> None:
    """Flush a folder's entries, so a file just renamed into it survives a power cut.

    Windows has no way to open a folder for this, and NTFS journals renames, so
    it is skipped there. Elsewhere a file system that refuses is not an error.
    """
    if sys.platform == "win32":
        return
    try:
        descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write_vault(path: Path, blob: bytes) -> None:
    """Commit complete encrypted bytes; failed writes leave the existing vault intact."""
    if path.is_symlink():
        raise ValueError(_("The vault file is a symbolic link."))
    descriptor, temporary = tempfile.mkstemp(prefix=".vault-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(blob)
            stream.flush()
            os.fsync(stream.fileno())
        # Recheck before replacement, including dangling symbolic links.
        if path.is_symlink():
            raise ValueError(_("The vault file is a symbolic link."))
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    # Without this, a power cut soon after can bring back the old vault.
    fsync_directory(path.parent)


def vault_backup_directory(path: Path | None = None) -> Path:
    path = vault_path() if path is None else path
    return path.parent / "backups"


def _backup_stamp(candidate: Path) -> datetime | None:
    stem = candidate.name[len(VAULT_BACKUP_PREFIX):-len(VAULT_BACKUP_SUFFIX)]
    try:
        return datetime.strptime(stem.split("-", 1)[0], VAULT_BACKUP_STAMP_FORMAT).replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None


def _is_daily_backup(candidate: Path) -> bool:
    """Daily backups are tagged "auto"; others were taken before an import, merge, or CSV import."""
    stem = candidate.name[len(VAULT_BACKUP_PREFIX):-len(VAULT_BACKUP_SUFFIX)]
    parts = stem.split("-", 1)
    return len(parts) == 1 or parts[1] == VAULT_BACKUP_DAILY_TAG


def list_vault_backups(path: Path | None = None) -> list[Path]:
    """Encrypted vault backups, newest first."""
    directory = vault_backup_directory(path)
    if directory.is_symlink() or not directory.is_dir():
        return []
    found = []
    for candidate in directory.iterdir():
        name = candidate.name
        if not (name.startswith(VAULT_BACKUP_PREFIX) and name.endswith(VAULT_BACKUP_SUFFIX)):
            continue
        if candidate.is_symlink() or not candidate.is_file() or _backup_stamp(candidate) is None:
            continue
        found.append(directory / name)
    return sorted(found, key=lambda item: item.name, reverse=True)


def backup_vault_file(
    path: Path | None = None,
    *,
    reason: str = VAULT_BACKUP_DAILY_TAG,
    now: datetime | None = None,
    keep: int = MAX_VAULT_BACKUPS,
) -> Path | None:
    """Copy the encrypted vault file into backups/ and prune the oldest copies.

    The bytes are copied unchanged, so a backup opens with the passphrase or
    recovery key that sealed it. Daily backups and backups taken before an
    import, merge, or CSV import are pruned separately, `keep` of each, so a
    busy day of merges cannot push out the daily history. Returns None when
    there is no vault file.
    """
    path = vault_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The vault file is a symbolic link."))
    if not path.is_file():
        return None
    blob = path.read_bytes()
    directory = vault_backup_directory(path)
    if directory.is_symlink():
        raise ValueError(_("The vault backup folder is a symbolic link."))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    tag = re.sub(r"[^a-z0-9]+", "-", reason.casefold()).strip("-") or VAULT_BACKUP_DAILY_TAG
    daily = tag == VAULT_BACKUP_DAILY_TAG
    existing = [backup for backup in list_vault_backups(path) if _is_daily_backup(backup) == daily]
    if existing and existing[0].read_bytes() == blob:
        return existing[0]
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    target = directory / (
        f"{VAULT_BACKUP_PREFIX}{moment.strftime(VAULT_BACKUP_STAMP_FORMAT)}-{tag}{VAULT_BACKUP_SUFFIX}"
    )
    _atomic_write_vault(target, blob)
    same_kind = [backup for backup in list_vault_backups(path) if _is_daily_backup(backup) == daily]
    for stale in same_kind[max(1, keep):]:
        try:
            stale.unlink()
        except OSError:
            pass
    return target


def _backup_due(path: Path, now: datetime | None = None) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    backups = [backup for backup in list_vault_backups(path) if _is_daily_backup(backup)]
    if not backups:
        return True
    newest = _backup_stamp(backups[0])
    if newest is None:
        return True
    moment = now or datetime.now(timezone.utc)
    return (moment - newest).total_seconds() >= VAULT_BACKUP_INTERVAL_SECONDS


def _vault_key_section(blob: bytes) -> bytes | None:
    """The header and key wraps, identical in every file sealed with the same key material."""
    if blob.startswith(VAULT_MAGIC_V2):
        size = 48 + WRAP_LEN + WRAP_LEN
    elif blob.startswith(VAULT_MAGIC):
        size = 32
    else:
        return None
    return blob[:size] if len(blob) > size else None


def backups_sealed_like(blob: bytes, path: Path | None = None) -> list[Path]:
    """The automatic backups that open with the same passphrase and recovery key as the vault file [blob]."""
    section = _vault_key_section(blob)
    if section is None:
        return []
    return [backup for backup in list_vault_backups(path) if _starts_with(backup, section)]


def _starts_with(path: Path, start: bytes) -> bool | None:
    """Whether the file starts with these bytes; None when it cannot be read."""
    try:
        with open(path, "rb") as stream:
            return stream.read(len(start)) == start
    except OSError:
        return None


def remove_vault_backups(path: Path | None = None, *, sealed_like: bytes | None = None) -> int:
    """Delete automatic backups. Used after the passphrase changes.

    With sealed_like (the bytes of a vault file), only backups sealed with that
    file's key material are deleted: the copies of this vault that its retired
    passphrase and recovery key would still open. Backups of other vaults, such
    as the one an import replaced, are kept.
    """
    removed = 0
    for backup in list_vault_backups(path) if sealed_like is None else backups_sealed_like(sealed_like, path):
        try:
            backup.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def delete_vault(path: Path | None = None) -> None:
    """Delete the vault on this computer: its backups first, then the file itself.

    Raises OSError while anything is left. The vault file goes last, so a failure never
    leaves a person with only some of their backups and no vault.
    """
    path = vault_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The vault file is a symbolic link."))
    if not path.parent.is_dir():
        return
    with _vault_write_lock(path):
        for backup in list_vault_backups(path):
            backup.unlink()
        # Left behind only if the computer lost power in the middle of a save.
        for folder in (path.parent, vault_backup_directory(path)):
            if folder.is_dir() and not folder.is_symlink():
                for unfinished in folder.glob(".vault-*.tmp"):
                    unfinished.unlink()
        erase_saved_file(path.with_name("saved.txt"))
        path.unlink(missing_ok=True)
    fsync_directory(path.parent)


def write_vault(
    material: VaultKey,
    items: list[SavedPassword],
    path: Path | None = None,
    *,
    auto_backup: bool = True,
    expect_fingerprint: object = _ANY_FINGERPRINT,
) -> str:
    """Encrypt saved passwords as LPV2. A later read needs the passphrase or the recovery key.

    Returns the SHA-256 of the bytes written (a vault_fingerprint value), so callers
    need not read the file back.

    With auto_backup, the previous file is copied to backups/ when the newest
    backup is more than a day old. A failed backup never blocks the save.

    With expect_fingerprint (a vault_fingerprint value, or None for no file),
    raises VaultChangedError instead of writing when the file on disk differs.
    A key from an LPV1 vault, which has no recovery key, is refused: LPV1 is read only.
    """
    if material is None:
        raise ValueError(_("The vault is locked. Unlock it and try again."))
    if not material.recovery_wrap:
        raise ValueError(LEGACY_READ_ONLY_MESSAGE)
    path = vault_path() if path is None else path
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    if path.is_symlink():
        raise ValueError(_("The vault file is a symbolic link."))
    header = _v2_header(material.n, material.r, material.p, material.salt, material.recovery_salt)
    associated = header + material.passphrase_wrap + material.recovery_wrap
    body = material.passphrase_wrap + material.recovery_wrap
    nonce = os.urandom(12)
    ciphertext = AESGCM(material.key).encrypt(nonce, _encode_saved(items), associated)
    with _vault_write_lock(path):
        if expect_fingerprint is not _ANY_FINGERPRINT and vault_fingerprint(path) != expect_fingerprint:
            raise VaultChangedError(VAULT_CHANGED_MESSAGE)
        if auto_backup and _backup_due(path):
            try:
                backup_vault_file(path)
            except (OSError, ValueError):
                pass
        blob = header + body + nonce + ciphertext
        _atomic_write_vault(path, blob)
    return hashlib.sha256(blob).hexdigest()


def change_vault_credentials(
    items: list[SavedPassword],
    new_passphrase: str,
    *,
    recovery_key: str | None = None,
    path: Path | None = None,
    n: int = SCRYPT_N,
    expect_fingerprint: object = _ANY_FINGERPRINT,
) -> tuple[VaultKey, str]:
    """Seal the vault under a new passphrase and recovery key.

    The previous passphrase and recovery key stop opening the file. Automatic
    backups sealed with them are removed once the new file is written; backups
    of other vaults are kept. With expect_fingerprint, raises VaultChangedError
    and changes nothing when the file on disk differs. Returns the new key
    material and the recovery key to show once.
    """
    path = vault_path() if path is None else path
    recovery = new_recovery_key() if recovery_key is None else require_recovery_key(recovery_key)
    material = new_vault_key(new_passphrase, recovery, n=n)
    try:
        previous = path.read_bytes() if path.is_file() and not path.is_symlink() else None
    except OSError:
        previous = None
    if expect_fingerprint is not _ANY_FINGERPRINT:
        seen = None if previous is None else hashlib.sha256(previous).hexdigest()
        if seen != expect_fingerprint:
            raise VaultChangedError(VAULT_CHANGED_MESSAGE)
    write_vault(material, items, path, auto_backup=False, expect_fingerprint=expect_fingerprint)
    if previous is not None:
        remove_vault_backups(path, sealed_like=previous)
    return material, recovery


def open_vault(secret: str, path: Path | None = None) -> tuple[VaultKey, list[SavedPassword]]:
    """Unlock saved passwords. A wrong passphrase or recovery key raises ValueError."""
    path = vault_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The vault file is a symbolic link."))
    if not path.is_file():
        raise ValueError(_("The vault file is damaged."))
    return open_vault_bytes(secret, path.read_bytes())


def open_vault_bytes(secret: str, blob: bytes) -> tuple[VaultKey, list[SavedPassword]]:
    """Unlock a vault that is already in memory."""
    if len(secret) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(_("That passphrase or recovery key did not unlock the vault."))
    if blob.startswith(VAULT_MAGIC_V2):
        return _open_vault_v2(secret, blob)
    if blob.startswith(VAULT_MAGIC):
        return _open_vault_v1(secret, blob)
    raise ValueError(_("The vault file is damaged."))


def items_from_same_vault(blob: bytes, material: VaultKey) -> list[SavedPassword] | None:
    """Read a vault sealed with this same key. A different vault returns None."""
    try:
        raw = same_key_bytes(blob, material)
    except ValueError:
        return None
    return None if raw is None else _decode_saved(raw)


def _sealed_prefix(material: VaultKey) -> bytes:
    header = _v2_header(material.n, material.r, material.p, material.salt, material.recovery_salt)
    return header + material.passphrase_wrap + material.recovery_wrap


def file_sealed_with(path: Path, material: VaultKey) -> bool | None:
    """Whether the file at [path] starts as every file sealed with this key does; None when it cannot be read.

    Its contents are not checked. Needs a key with a recovery wrap, as every synced vault has.
    """
    return _starts_with(path, _sealed_prefix(material))


def seal_bytes(material: VaultKey, raw: bytes) -> bytes:
    """Seal plaintext in the same LPV2 envelope, with the same key, as saved.vault."""
    if material is None or not material.recovery_wrap:
        raise ValueError(_("The vault is locked. Unlock it and try again."))
    prefix = _sealed_prefix(material)
    nonce = os.urandom(12)
    return prefix + nonce + AESGCM(material.key).encrypt(nonce, raw, prefix)


def same_key_bytes(blob: bytes, material: VaultKey) -> bytes | None:
    """Plaintext of an envelope sealed with this key; None when another key sealed it.

    Raises ValueError when the envelope is this key's but its contents do not
    verify, as with a file a sync tool has not finished copying.
    """
    if not material.recovery_wrap or not blob.startswith(VAULT_MAGIC_V2):
        return None
    prefix = _sealed_prefix(material)
    if not blob.startswith(prefix):
        return None
    if len(blob) < len(prefix) + 12 + 16:
        raise ValueError(_("The vault file is damaged."))
    nonce = blob[len(prefix) : len(prefix) + 12]
    try:
        return AESGCM(material.key).decrypt(nonce, blob[len(prefix) + 12 :], prefix)
    except InvalidTag as exc:
        raise ValueError(_("The vault file is damaged.")) from exc


def merge_saved(
    local: list[SavedPassword], incoming: list[SavedPassword]
) -> tuple[list[SavedPassword], int]:
    """Keep every name. Another password or username for the same name is stored beside it."""
    return merge_entries(local, incoming, conflict_suffix=_(" (other device)"))


@dataclass(frozen=True)
class MergeReport:
    """What a merge did: new entries, entries that matched one already saved, and renames."""

    added: int = 0
    matched: int = 0
    renamed: tuple[tuple[str, str], ...] = ()


def merge_entries(
    local: list[SavedPassword],
    incoming: list[SavedPassword],
    *,
    conflict_suffix: str = " (imported)",
) -> tuple[list[SavedPassword], int]:
    """Merge incoming entries. The same account fills empty fields; a clash gets a new name."""
    merged, report = merge_with_report(local, incoming, conflict_suffix=conflict_suffix)
    return merged, len(report.renamed)


def merge_with_report(
    local: list[SavedPassword],
    incoming: list[SavedPassword],
    *,
    conflict_suffix: str = " (imported)",
) -> tuple[list[SavedPassword], MergeReport]:
    """merge_entries, also saying which incoming names were renamed and to what."""
    merged: list[SavedPassword] = []
    taken: dict[str, int] = {}
    added = matched = 0
    renamed: list[tuple[str, str]] = []
    for item in local:
        taken[name_key(item.name)] = len(merged)
        merged.append(item)
    for item in incoming:
        # The name, then "name (imported)", "name (imported 2)"...: the first that is free or
        # already holds this account, so importing a file again adds nothing twice.
        for name in chain((item.name,), _names_with_suffix(item.name, conflict_suffix)):
            slot = taken.get(name_key(name))
            if slot is None or _same_account(merged[slot], item):
                break
        if slot is not None:
            merged[slot] = _merge_matching_entry(merged[slot], item)
            matched += 1
            continue
        taken[name_key(name)] = len(merged)
        merged.append(replace(item, name=name))
        added += 1
        if name != item.name:
            renamed.append((item.name, name))
    return merged, MergeReport(added, matched, tuple(renamed))


def _same_account(local: SavedPassword, incoming: SavedPassword) -> bool:
    """Whether two logins with one name are one account: the same password, and no two different usernames."""
    if local.password != incoming.password or _codes_clash(local, incoming):
        return False
    return len({name_key(item.username.strip()) for item in (local, incoming)} - {""}) < 2


def _codes_clash(local: SavedPassword, incoming: SavedPassword) -> bool:
    """Two logins with no password and different codes are different logins, so neither code is lost."""
    return (not local.password and has_code(local.extras) and has_code(incoming.extras)
            and entry_totp_text(local).strip() != entry_totp_text(incoming).strip())


def _names_with_suffix(name: str, suffix: str) -> Iterator[str]:
    """"name (copy)", "name (copy 2)", "name (copy 3)"..., each cut to fit MAX_NAME_LENGTH."""
    for number in count(1):
        numbered = suffix
        if number > 1:
            numbered = f"{suffix[:-1]} {number})" if suffix.endswith(")") else f"{suffix} {number}"
        yield name[: MAX_NAME_LENGTH - len(numbered)].rstrip() + numbered


def _unique_entry_name(name: str, taken: dict[str, int], suffix: str) -> str:
    """name + suffix, numbered until its name_key is not in taken (which holds name keys)."""
    return next(candidate for candidate in _names_with_suffix(name, suffix) if name_key(candidate) not in taken)


CSV_NAME_KEYS = ("name", "title", "account", "entry")
CSV_USERNAME_KEYS = ("username", "user", "login", "login_username", "email")
CSV_PASSWORD_KEYS = ("password", "pass", "passwd", "login_password")
CSV_URL_KEYS = ("url", "website", "web site", "login_uri", "uri", "href")
CSV_NOTES_KEYS = ("notes", "note", "comments", "extra")
CSV_CATEGORY_KEYS = ("category", "folder", "group", "grouping")
# Bitwarden login_totp, 1Password OTPAuth, KeePassXC TOTP, LastPass totp.
CSV_TOTP_KEYS = ("totp", "login_totp", "otpauth", "otp")
# Each manager's CSV export uses columns the keys above already read; tests pin those headers.
# Steps follow each maker's own help page, which the name links to.
CSV_EXPORT_STEPS = (
    (
        "Chrome",
        _("Open the ⋮ menu, then Passwords and autofill, then Google Password Manager. "
          "Open its Settings and choose Export passwords."),
        "https://support.google.com/chrome/answer/13068232",
    ),
    (
        "Microsoft Edge",
        _("Open the … menu, then Passwords. Open the … menu there and choose Export passwords."),
        "https://support.microsoft.com/en-us/edge/export-passwords-in-microsoft-edge",
    ),
    (
        "Firefox",
        _("Open about:logins, open its … menu, then choose Export Logins (Export Passwords in some versions)."),
        "https://support.mozilla.org/kb/export-login-data-firefox",
    ),
    (
        "Bitwarden",
        _("In the web app, choose Tools, then Export vault, with the .csv file format."),
        "https://bitwarden.com/help/export-your-data/",
    ),
    (
        "1Password",
        _("On a Mac choose File, then Export. On Windows open the … menu at the top of the sidebar, "
          "then Export. Pick the CSV format."),
        "https://support.1password.com/export/",
    ),
    (
        "LastPass",
        _("In the browser extension choose Account, then Fix a problem yourself, then Export vault items, "
          "then Export data for use anywhere."),
        "https://community.lastpass.com/kb/articles/40-export-vault-data-from-lastpass-as-a-generic-csv-file%EF%BB%BF",
    ),
    (
        "KeePassXC",
        _("Choose Database, then Export, then CSV File."),
        "https://keepassxc.org/docs/KeePassXC_UserGuide",
    ),
)
CSV_EXPORT_NOTE = (
    _("If a menu has moved, look for Export in that app's settings. "
    "The export file is not encrypted, so delete it after importing.")
)


# The csv module refuses a cell over 128 KiB, and with it the whole file. The file is in memory already.
csv.field_size_limit(2**31 - 1)


def _csv_cell(row: dict[str, str], keys: tuple[str, ...], *, exact: bool = False) -> str:
    """The first of these columns that has text.

    exact keeps the spaces at its ends, which belong to a password, unless the header has them
    too, as in a file written by hand: "name, password".
    """
    lowered = {str(key).strip().casefold(): (str(key), value) for key, value in row.items() if key is not None}
    for key in keys:
        header, value = lowered.get(key, ("", None))
        text = "" if value is None else str(value)
        if text.strip():
            return text.strip("\r\n") if exact and header == header.strip() else text.strip()
    return ""


# Why a CSV row was not imported.
SKIP_NO_PASSWORD = "no_password"
SKIP_MULTILINE_PASSWORD = "multiline_password"
SKIP_INVALID_FIELD = "invalid_field"


@dataclass(frozen=True)
class SkippedRow:
    """A CSV row left out. row is the spreadsheet row number: the header is row 1."""

    row: int
    reason: str
    detail: str = ""


@dataclass(frozen=True)
class CsvImport:
    items: list[SavedPassword]
    skipped: tuple[SkippedRow, ...] = ()
    renamed: tuple[tuple[str, str], ...] = ()


def parse_password_csv(text: str) -> list[SavedPassword]:
    """Read common password-manager CSV exports into vault entries."""
    return read_password_csv(text).items


def read_password_csv(text: str) -> CsvImport:
    """parse_password_csv, also listing skipped rows and names repeated in the file."""
    raw = text.lstrip("\ufeff")
    if not raw.strip():
        raise ValueError(_("That CSV file is empty."))
    try:
        return _csv_logins(csv.DictReader(io.StringIO(raw, newline="")))
    except csv.Error as exc:
        raise ValueError(_("Could not read that CSV file.")) from exc


def _csv_logins(reader: csv.DictReader) -> CsvImport:
    if reader.fieldnames is None:
        raise ValueError(_("That CSV file has no header row."))
    headers = {str(name).strip().casefold() for name in reader.fieldnames if name}
    if not headers:
        raise ValueError(_("That CSV file has no header row."))
    if not any(key in headers for key in CSV_PASSWORD_KEYS):
        raise ValueError(_("That CSV file needs a password column."))
    now = utc_now()
    items: list[SavedPassword] = []
    skipped: list[SkippedRow] = []
    renamed: list[tuple[str, str]] = []
    used: set[str] = set()
    unnamed = 0
    number = 1
    for row in reader:
        # Rows with every cell empty are not rows at all, here and on Android, and
        # are not counted, so row numbers match on both.
        if row is None or not any(_row_cells(row)):
            continue
        number += 1
        password = _csv_cell(row, CSV_PASSWORD_KEYS, exact=True)
        code = _imported_totp(_csv_cell(row, CSV_TOTP_KEYS))
        if not password and entry_totp(code) is None:
            skipped.append(SkippedRow(number, SKIP_NO_PASSWORD))
            continue
        try:
            secret = _password_line(password) if password else ""
        except ValueError:
            skipped.append(SkippedRow(number, SKIP_MULTILINE_PASSWORD))
            continue
        name = _csv_cell(row, CSV_NAME_KEYS)
        if not name:
            url = _csv_cell(row, CSV_URL_KEYS)
            unnamed += 1
            name = url if url else _("Imported {unnamed}").format(unnamed=unnamed)
        try:
            label = clean_name(name)
        except ValueError:
            unnamed += 1
            label = clean_name(_("Imported {unnamed}").format(unnamed=unnamed))
        try:
            entry = SavedPassword(
                label,
                secret,
                username=clean_username(_csv_cell(row, CSV_USERNAME_KEYS)),
                url=clean_url(_csv_cell(row, CSV_URL_KEYS)),
                notes=clean_notes(_csv_cell(row, CSV_NOTES_KEYS)),
                category=clean_category(_csv_cell(row, CSV_CATEGORY_KEYS)),
                created=now,
                modified=now,
                extras=code,
            )
        except ValueError as exc:
            skipped.append(SkippedRow(number, SKIP_INVALID_FIELD, str(exc)))
            continue
        if name_key(label) in used:
            fresh = _unique_entry_name(label, dict.fromkeys(used, 0), " (imported)")
            renamed.append((label, fresh))
            entry = replace(entry, name=fresh)
        used.add(name_key(entry.name))
        items.append(entry)
    if not items:
        raise ValueError(_("No password rows were found in that CSV file."))
    return CsvImport(items, tuple(skipped), tuple(renamed))


def _row_cells(row: dict) -> list[str]:
    """Every cell of a DictReader row, including cells beyond the header (kept under None)."""
    cells: list[str] = []
    for value in row.values():
        if isinstance(value, list):
            cells.extend(str(cell) for cell in value)
        elif value is not None:
            cells.append(str(value))
    return cells


def skipped_row_text(skipped: SkippedRow) -> str:
    if skipped.reason == SKIP_NO_PASSWORD:
        return _("Row {row}: no password.").format(row=skipped.row)
    if skipped.reason == SKIP_MULTILINE_PASSWORD:
        return _("Row {row}: the password has a line break.").format(row=skipped.row)
    return _("Row {row}: {problem}").format(row=skipped.row, problem=skipped.detail)


def import_details(
    report: MergeReport,
    skipped: tuple[SkippedRow, ...] = (),
    renamed_in_file: tuple[tuple[str, str], ...] = (),
) -> tuple[str, list[str]]:
    """Extra sentences for an import's status, and one line per rename or skipped row."""
    sentences: list[str] = []
    if report.matched:
        sentences.append(ngettext(
            "{count} was already saved with the same password; only empty details were filled in.",
            "{count} were already saved with the same password; only empty details were filled in.",
            report.matched,
        ).format(count=report.matched))
    if skipped:
        sentences.append(ngettext(
            "{count} row was skipped. Keep the CSV file until you have checked the list below.",
            "{count} rows were skipped. Keep the CSV file until you have checked the list below.",
            len(skipped),
        ).format(count=len(skipped)))
    lines = [
        _("Renamed to avoid a clash: {old} → {new}").format(old=old, new=new)
        for old, new in (*renamed_in_file, *report.renamed)
    ]
    lines += [skipped_row_text(row) for row in skipped]
    return " ".join(sentences), lines


def _imported_totp(text: str) -> dict[str, object]:
    """Keep an imported two-factor key. One that cannot be read is kept as written, for fixing in Edit."""
    if not text:
        return {}
    try:
        return {TOTP_KEY: clean_totp(text)}
    except ValueError:
        return {TOTP_KEY: text[:MAX_TOTP_LENGTH]}


def entry_totp_text(item: SavedPassword) -> str:
    value = item.extras.get(TOTP_KEY)
    return value if isinstance(value, str) else ""


def write_private_export(path: Path, data: bytes) -> None:
    """Write an export so only this user can read it, from the first byte.

    The file is created 0600 rather than chmod-ed after writing, an existing file
    being replaced is narrowed to 0600 before anything is written, and a symlink
    at the path is refused instead of followed.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(descriptor, 0o600)
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


# A cell starting with one of these runs as a formula in Excel or LibreOffice
# (OWASP "CSV injection"), including the full-width forms.
SPREADSHEET_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\uff1d", "\uff0b", "\uff0d", "\uff20")


def spreadsheet_safe_cell(value: str) -> str:
    """Prefix a cell a spreadsheet would run as a formula with an apostrophe."""
    return "'" + value if value.startswith(SPREADSHEET_FORMULA_STARTS) else value


def format_password_csv(items: list[SavedPassword], spreadsheet_safe: bool = False) -> str:
    """Write vault entries as a portable plaintext CSV other managers can import.

    With spreadsheet_safe, cells that a spreadsheet would run as formulas start
    with an apostrophe. Some password managers keep that apostrophe on import,
    so it is meant for files that will be opened in a spreadsheet.
    """
    if not items:
        raise ValueError(_("There are no logins to export."))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["name", "username", "password", "url", "notes", "category", "totp"])
    for item in items:
        row = [item.name, item.username, item.password, item.url, item.notes, item.category, entry_totp_text(item)]
        writer.writerow([spreadsheet_safe_cell(cell) for cell in row] if spreadsheet_safe else row)
    return buffer.getvalue()


IMPORT_MERGE = "merge"
IMPORT_REPLACE = "replace"


def store_vault_blob(
    blob: bytes,
    path: Path | None = None,
    *,
    expect_fingerprint: object = _ANY_FINGERPRINT,
) -> Path:
    """Write a vault received from another device without changing its bytes.

    With expect_fingerprint (a vault_fingerprint value, or None for no file),
    raises VaultChangedError instead of writing when the file on disk differs.
    """
    if not blob.startswith((VAULT_MAGIC, VAULT_MAGIC_V2)):
        raise ValueError(_("The vault file is damaged."))
    path = vault_path() if path is None else path
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError(_("The vault file is a symbolic link."))
    with _vault_write_lock(path):
        if expect_fingerprint is not _ANY_FINGERPRINT and vault_fingerprint(path) != expect_fingerprint:
            raise VaultChangedError(VAULT_CHANGED_MESSAGE)
        _atomic_write_vault(path, blob)
    return path


def _open_vault_v1(passphrase: str, blob: bytes) -> tuple[VaultKey, list[SavedPassword]]:
    if len(blob) < 44 + 16:
        raise ValueError(_("The vault file is damaged."))
    n = int.from_bytes(blob[4:8], "big")
    r = int.from_bytes(blob[8:12], "big")
    p = int.from_bytes(blob[12:16], "big")
    salt = blob[16:32]
    nonce = blob[32:44]
    ciphertext = blob[44:]
    header = blob[:32]
    for form in passphrase_forms(passphrase):
        try:
            key = _derive_key(form, salt, n, r, p)
            raw = AESGCM(key).decrypt(nonce, ciphertext, header)
        except InvalidTag:
            continue
        except ValueError as exc:
            raise ValueError(_("The vault file is damaged.")) from exc
        return VaultKey(key, salt, n, r, p), _decode_saved(raw)
    raise ValueError(_("That passphrase did not unlock the vault."))


def _open_vault_v2(secret: str, blob: bytes) -> tuple[VaultKey, list[SavedPassword]]:
    material, raw = open_sealed_bytes(secret, blob)
    return material, _decode_saved(raw)


def open_sealed_bytes(secret: str, blob: bytes) -> tuple[VaultKey, bytes]:
    """Unlock an LPV2 envelope and return its key material and plaintext."""
    if len(secret) < MIN_PASSPHRASE_LENGTH or not blob.startswith(VAULT_MAGIC_V2):
        raise ValueError(_("That passphrase or recovery key did not unlock the vault."))
    fixed = 48 + WRAP_LEN + WRAP_LEN + 12
    if len(blob) < fixed + 16:
        raise ValueError(_("The vault file is damaged."))
    n = int.from_bytes(blob[4:8], "big")
    r = int.from_bytes(blob[8:12], "big")
    p = int.from_bytes(blob[12:16], "big")
    passphrase_salt = blob[16:32]
    recovery_salt = blob[32:48]
    passphrase_wrap = blob[48:48 + WRAP_LEN]
    recovery_wrap = blob[48 + WRAP_LEN:48 + WRAP_LEN + WRAP_LEN]
    nonce = blob[48 + WRAP_LEN + WRAP_LEN:48 + WRAP_LEN + WRAP_LEN + 12]
    ciphertext = blob[48 + WRAP_LEN + WRAP_LEN + 12:]
    header = blob[:48]
    associated = header + passphrase_wrap + recovery_wrap
    dek = None
    for form in passphrase_forms(secret):
        dek = _unlock_dek(form, passphrase_salt, passphrase_wrap, n, r, p, header)
        if dek is not None:
            break
    if dek is None:
        dek = _unlock_dek(
            normalize_recovery_key(secret),
            recovery_salt,
            recovery_wrap,
            n,
            r,
            p,
            header,
        )
    if dek is None:
        raise ValueError(_("That passphrase or recovery key did not unlock the vault."))
    try:
        raw = AESGCM(dek).decrypt(nonce, ciphertext, associated)
    except InvalidTag as exc:
        raise ValueError(_("The vault unlocked, but its contents could not be verified. Keep this file and restore an encrypted backup.")) from exc
    material = VaultKey(
        dek,
        passphrase_salt,
        n,
        r,
        p,
        recovery_salt,
        passphrase_wrap,
        recovery_wrap,
    )
    return material, raw


def _unlock_dek(
    secret: str,
    salt: bytes,
    wrapped: bytes,
    n: int,
    r: int,
    p: int,
    header: bytes,
) -> bytes | None:
    try:
        kek = _derive_key(secret, salt, n, r, p)
        return _unwrap_dek(kek, wrapped, header)
    except InvalidTag:
        return None
    except ValueError as exc:
        raise ValueError(_("The vault file is damaged.")) from exc


def erase_saved_file(path: Path) -> None:
    """Overwrite a leftover plaintext file, then delete it."""
    if not path.exists():
        return
    if path.is_symlink() or not path.is_file():
        raise ValueError(_("The vault file is a symbolic link."))
    size = path.stat().st_size
    flags = os.O_WRONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "wb") as stream:
        stream.write(b"\0" * size)
        stream.flush()
        os.fsync(stream.fileno())
    path.unlink()
