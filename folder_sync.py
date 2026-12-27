"""Keep the vault in step on several devices through a folder that a sync tool shares.

Each device writes only its own file, ``local-password-<device>.lpsync``, so a tool
such as Syncthing, Dropbox, or iCloud Drive never sees two writers on one file.
Every file is sealed in the same LPV2 envelope, with the same key, as saved.vault.
It holds the device's entries, each with the times its fields last changed, and
the logins removed recently.

The file a device wrote last time is the base of the merge. A field that differs
from it was changed here, and gets the time of that change. Each field, the name
included, then takes its newest value on its own, so a star on one device never
undoes a new password from another, and the passwords that lose move to the
history. A removal takes a login along unless a device changed it later, or has a
password, code or passkey for it that the removing device had not seen. Two
accounts saved under one name on different devices are both kept.

A login keeps the id it gets in its first copy: when it was made, and its name
then. So a renamed login still gets the changes made to it under its old name.

Every device applies the same rules to the same files, so all of them settle on
the same list. Android's FolderSync.kt and the iPhone's FolderSync.swift follow
these rules exactly, and sync_vectors.json pins them. 1.39.0 and earlier have one
time for a whole login and take the newest login whole; docs/VAULT_FORMAT.md says
how both kinds of row are read.

A stamp later than this device's clock plus MAX_CLOCK_SKEW is read as that bound,
so a device whose clock runs ahead cannot win every later edit. The lowered stamp
is what this device publishes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

from i18n import _
from vault_model import SavedPassword, name_key, numbered_name, utc_now
from passkeys import DELETED_KEY, PASSKEYS_KEY, passkeys_of, with_merged
from sign_in import CODE_ONLY, ORDINARY, PASSKEY_ONLY, file_level, needs_no_password
from totp import TOTP_KEY
from vault_store import (
    _entry_from_json,
    _entry_to_json,
    file_sealed_with,
    fsync_directory,
    open_sealed_bytes,
    same_key_bytes,
    seal_bytes,
    vault_path,
)

SYNC_FORMAT = "local-password-sync"
SYNC_VERSION = 1
# Written instead of 1 only when a copy holds a login with a passkey and no
# password, which 1.37.0 and earlier would read as damaged (docs/PASSKEYS.md).
PASSKEY_SYNC_VERSION = 2
# Written when a copy holds a login with only a website code (docs/WEBSITE_CODES.md).
CODE_SYNC_VERSION = 3
_VERSIONS = {ORDINARY: SYNC_VERSION, PASSKEY_ONLY: PASSKEY_SYNC_VERSION, CODE_ONLY: CODE_SYNC_VERSION}
FILE_PREFIX = "local-password-"
FILE_SUFFIX = ".lpsync"
# Conflict copies keep the device name and add text before the suffix, such as
# "local-password-0123456789abcdef (conflicted copy).lpsync" or Syncthing's
# ".sync-conflict-<date>-<id>" part; they are read like any other device's file.
FILE_PATTERN = re.compile(r"^local-password-([0-9a-f]{16})[^/\\]*\.lpsync$")
# macOS 12 and 13 show an iCloud Drive file that is not downloaded yet as a hidden
# ".<name>.icloud" placeholder; the file itself appears once it is downloaded.
CLOUD_PLACEHOLDER = re.compile(r"^\.(local-password-[0-9a-f]{16}[^/\\]*\.lpsync)\.icloud$")
MAX_SYNC_FILE = 32 * 1024 * 1024
DELETION_DAYS = 180
MAX_DELETIONS = 5000
# Devices removed with Manage devices, kept in each copy so every device drops them.
MAX_FORGOTTEN = 256
DEVICE_KINDS = ("windows", "mac", "linux", "android", "iphone", "ipad")
MAX_HISTORY = 5
MAX_CLOCK_SKEW = timedelta(minutes=10)
_STAMP_TEXT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)
# These parts of a login are combined from every version, each by its own rule. All
# other fields, known or not, take their newest value.
_COMBINED = frozenset({"name", "created", "modified", "last_used", "history", PASSKEYS_KEY, DELETED_KEY})
# Stored only when true, so a missing one says "no".
_FLAGS = ("favorite", "archived")
# What a login is signed in with. A removal never takes a newer one of these along unseen.
_PASSWORDLESS = (TOTP_KEY, PASSKEYS_KEY)
_SIGN_IN = frozenset({"password", *_PASSWORDLESS})
# Windows opens os.open descriptors in text mode, which would turn each \n byte of a
# sealed file into \r\n.
_BINARY = getattr(os, "O_BINARY", 0)


@dataclass(frozen=True)
class SyncSettings:
    """Where this device syncs. Stored beside the vault; holds no passwords."""

    folder: str = ""
    device: str = ""
    written: str = ""


@dataclass(frozen=True)
class FieldTimes:
    """When the fields of one login last changed.

    ``known`` has the time of every change a device saw, by field name. "name" is
    when the login got its name, and "created" when it was put back, or kept, after
    a device had removed it. No other field changed later than ``others``. When
    "password" is not in there, nobody knows whether it changed after another
    device's.
    """

    others: str = ""
    known: dict[str, str] = field(default_factory=dict)

    def at(self, name: str) -> str:
        return self.known.get(name, self.others)

    def latest(self) -> str:
        return max([self.others, *self.known.values()])

    def edited(self) -> str:
        return max([self.others, *(when for name, when in self.known.items() if name != "created")])


class StampedEntry(NamedTuple):
    """A login in a device's copy.

    ``changed`` is the one time 1.39.0 and earlier go by. In a row they wrote,
    ``times`` is None. ``ids`` is empty when the login has only the id that its name
    and creation time give; it has several when devices had saved it separately.
    """

    entry: dict
    changed: str
    times: FieldTimes | None = None
    ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Removal:
    """A login that is gone from a name: removed, or ``renamed``.

    ``seen`` has the times of the version the removing device had. It is None in a
    row from 1.39.0 or earlier, which has only the name and the time.
    """

    when: str
    seen: FieldTimes | None = None
    ids: tuple[str, ...] = ()
    renamed: bool = False


@dataclass(frozen=True)
class DeviceCopy:
    """One device's published state: its logins by name, and the ones removed recently by name and creation time."""

    device: str
    written: str
    entries: dict[str, StampedEntry]
    deleted: dict[tuple[str, str], Removal]
    # What kind of device wrote it ("windows", "iphone", ...; "" from older versions),
    # and the devices removed with Manage devices: device ID -> when it was removed.
    kind: str = ""
    forgotten: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class MergeResult:
    items: list[SavedPassword]
    copy: DeviceCopy
    added: int
    updated: int
    removed: int
    # Logins changed here that a change or removal elsewhere replaced (a password that
    # loses moves to history), and rows whose times were lowered to now + MAX_CLOCK_SKEW.
    conflicts: int = 0
    clamped: int = 0
    # Logins removed on one device and changed on another, so they were kept.
    kept: int = 0


@dataclass(frozen=True)
class PeerDevice:
    """Another device whose copy this sync read: for Manage devices."""

    device: str
    kind: str
    written: str


@dataclass(frozen=True)
class SyncOutcome:
    items: list[SavedPassword] | None
    settings: SyncSettings
    added: int = 0
    updated: int = 0
    removed: int = 0
    devices: int = 0
    other_passphrase: int = 0
    unreadable: int = 0
    wrote: bool = False
    conflicts: int = 0
    clamped: int = 0
    kept: int = 0
    # Device files iCloud Drive has not downloaded yet (asked to download; read next time).
    waiting: int = 0
    peers: tuple[PeerDevice, ...] = ()
    # IDs of the devices whose files another passphrase sealed, for Manage devices.
    locked: tuple[str, ...] = ()


@dataclass
class PeerCache:
    """Peer copies already read with one key, so files that did not change are not opened again.

    Each file is keyed by its size, times and inode (a sync app replacing a file gives
    it a new inode or change time even when its size and mtime match). None records a copy sealed
    with another passphrase. Files that could not be read are not kept, so they are
    tried again. Drop the cache when the vault locks: it holds the key it was read with.
    """

    owner: object = None
    files: dict[str, tuple[tuple[int, ...], DeviceCopy | None]] = field(default_factory=dict)


def _file_stamp(path: Path) -> tuple[int, ...] | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino


@dataclass(frozen=True)
class SyncPlan:
    """A merge ready to publish: its outcome, and the copy publish_sync writes."""

    outcome: SyncOutcome
    own_path: Path
    blob: bytes | None
    stale: Path | None
    # Files of removed devices, deleted when the copy is published.
    dropped: tuple[Path, ...] = ()


def settings_path() -> Path:
    return vault_path().with_name("sync.json")


def new_device_id() -> str:
    return secrets.token_hex(8)


def this_device_kind() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "mac"
    return "linux"


def forgotten_devices(
    base: DeviceCopy | None, peers: list[DeviceCopy], device: str, now: str, forget: dict[str, str] | None = None
) -> dict[str, str]:
    """The removed devices every copy lists, with this device's new removals; never this device."""
    ceiling, floor = _stamp_ceiling(now), _stamp_floor(now)
    merged: dict[str, str] = {}
    for source in [base.forgotten if base else {}, *(peer.forgotten for peer in peers), forget or {}]:
        for other, when in source.items():
            when = min(when, ceiling)
            if other != device and when >= floor and when > merged.get(other, ""):
                merged[other] = when
    newest = sorted(merged.items(), key=lambda pair: (pair[1], pair[0]), reverse=True)[:MAX_FORGOTTEN]
    return dict(newest)


def is_forgotten(copy: DeviceCopy, forgotten: dict[str, str]) -> bool:
    """A copy written no later than its device was removed. A newer one brings the device back."""
    when = forgotten.get(copy.device)
    return when is not None and copy.written <= when


def file_name(device: str) -> str:
    return f"{FILE_PREFIX}{device}{FILE_SUFFIX}"


def load_settings(path: Path | None = None) -> SyncSettings:
    path = settings_path() if path is None else path
    if path.is_symlink() or not path.is_file():
        return SyncSettings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return SyncSettings()
    if not isinstance(data, dict):
        return SyncSettings()
    folder = data.get("folder", "")
    device = data.get("device", "")
    written = data.get("written", "")
    if not isinstance(folder, str) or not isinstance(device, str) or not isinstance(written, str):
        return SyncSettings()
    if not re.fullmatch(r"[0-9a-f]{16}", device):
        device = ""
    return SyncSettings(folder, device, written)


def store_settings(settings: SyncSettings, path: Path | None = None) -> None:
    path = settings_path() if path is None else path
    if path.is_symlink():
        raise ValueError(_("The sync settings file is a link."))
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = json.dumps(
        {"folder": settings.folder, "device": settings.device, "written": settings.written}
    ).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    try:
        os.write(descriptor, payload)
    finally:
        os.close(descriptor)
    os.chmod(path, 0o600)


def forget_base(settings: SyncSettings) -> SyncSettings:
    """After the vault is replaced on purpose, merge without treating missing names as deleted."""
    return replace(settings, written="")


def _to_json(item: SavedPassword) -> dict:
    return _entry_to_json(item)


def _from_json(entry: dict) -> SavedPassword:
    return _entry_from_json(entry)


def _text(value: object) -> str:
    """A stored value as text, the same on every platform. Empty means nothing is set."""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.6f}"
    if isinstance(value, list):
        return "\x01".join(_text(part) for part in value)
    if isinstance(value, dict):
        return "\x02".join(f"{key}={_text(value[key])}" for key in sorted(value))
    return ""


def _moment(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _stamp_ceiling(now: str) -> str:
    return (_moment(now) + MAX_CLOCK_SKEW).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stamp_floor(now: str) -> str:
    return (_moment(now) - timedelta(days=DELETION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _after(stamp: str) -> str:
    """A second later. Text that is not a time stays as it is."""
    if not _STAMP_TEXT.fullmatch(stamp):
        return stamp
    try:
        return (_moment(stamp) + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return stamp


def _created(entry: dict) -> str:
    return entry.get("created", "")


def _fields(entry: dict) -> set[str]:
    return {name for name in entry if name not in _COMBINED}


def _without_use(passkeys: object) -> object:
    if not isinstance(passkeys, list):
        return passkeys
    return [{key: value for key, value in row.items() if key != "last_used"} if isinstance(row, dict) else row
            for row in passkeys]


def _alike(left: dict, right: dict) -> bool:
    """Equal apart from the history, and when the login or a passkey in it was last used."""
    def plain(entry: dict) -> dict:
        rest = {key: value for key, value in entry.items() if key not in ("last_used", "history")}
        if PASSKEYS_KEY in rest:
            rest[PASSKEYS_KEY] = _without_use(rest[PASSKEYS_KEY])
        return rest

    return plain(left) == plain(right)


def _linked(left: dict, right: dict) -> bool:
    """Whether two entries have a password, now or earlier, a code or a passkey in common."""
    def secrets_of(entry: dict) -> set[str]:
        found = {entry["password"], _text(entry.get(TOTP_KEY))}
        found.update(row.get("password", "") for row in entry.get("history") or [])
        found.update(passkey["credential_id"] for passkey in passkeys_of(entry))
        return found - {""}

    return not secrets_of(left).isdisjoint(secrets_of(right))


def _password_time(entry: dict) -> str:
    """When the login got its password: when it replaced the one before, or else when the login was made."""
    replaced = [row.get("replaced_at", "") for row in entry.get("history") or []]
    return max([_created(entry) if entry["password"] else "", *replaced])


def _guessed_times(entry: dict, changed: str) -> tuple[FieldTimes, bool]:
    """The times of a row that has only one, and whether the password's is certain.

    That one time stands for every other field. The history tells the password's, but
    not once 1.39.0 has merged the login: it dates the passwords that lose like the
    whole login, later than its last edit. The password can then be as new as that edit.
    """
    modified, history = entry.get("modified", ""), entry.get("history") or []
    recorded = history != [] or modified <= _created(entry)
    certain = recorded and all(row.get("replaced_at", "") <= modified for row in history)
    when = min(_password_time(entry) if certain else modified, changed)
    return FieldTimes(changed, {"password": when} if when else {}), certain


def _times_of(row: StampedEntry) -> tuple[FieldTimes, bool]:
    if row.times is None:
        return _guessed_times(row.entry, row.changed)
    return row.times, "password" in row.times.known


def _ids(stored: tuple[str, ...], entry: dict) -> set[str]:
    return set(stored) or {f"{_created(entry)} {entry['name']}"}


@dataclass
class _Version:
    """One device's version of a login while merging."""

    entry: dict
    changed: str
    times: FieldTimes
    # Empty until _identify finds them.
    ids: set[str]
    # The name and time it has in its device's copy.
    filed: tuple[str, str]
    # Written by 1.39.0 or earlier.
    old: bool = False
    # Whether the times were kept as the fields changed, not guessed from the entry.
    exact: bool = True
    # Whether the password's time is when it was set, not just the latest it can have been.
    certain: bool = True
    # The name this device has it under; None for another device's version.
    own_name: str | None = None

    def says(self, name: str) -> tuple[bool, str, bytes, bool]:
        """Orders the versions of one field: the largest is its value.

        An empty field counts only when a device saw it being cleared. Otherwise its
        version may just never have had the value, and must not remove it. A row from
        1.39.0 cannot tell, and is believed except about a password or website code.
        """
        value, known = _text(self.entry.get(name)), name in self.times.known
        believed = self.old and not self.exact and name not in _SIGN_IN
        return known or believed or value != "" or name in _FLAGS, self.times.at(name), value.encode("utf-8"), known


@dataclass
class _Login:
    """A login while merging: every device's version of it."""

    versions: list[_Version]
    ids: set[str]
    # Where it goes in the list.
    place: int
    name: str = ""
    # When it got that name, and when it was put back or kept after a removal; "" when no device saw that.
    named: str = ""
    returned: str = ""

    def newest(self, name: str) -> _Version:
        versions = self.versions
        if name == "password":
            # 1.39.0 may have kept an older password in a merge. It loses to one that is known to have replaced it.
            versions = [one for one in versions if one.certain or not any(
                other.certain and other.entry["password"] != one.entry["password"]
                and any(row.get("password") == one.entry["password"] for row in other.entry.get("history") or [])
                for other in versions)] or versions
        return max(versions, key=lambda version: version.says(name))

    def settle(self) -> None:
        """Works out its name, and when it got it."""
        self.named, self.name = max((one.times.known.get("name", ""), one.entry["name"]) for one in self.versions)
        self.returned = max(one.times.known.get("created", "") for one in self.versions)

    def here(self) -> bool:
        return any(version.own_name is not None for version in self.versions)


def _filed_as(own: dict[str, dict], before: dict[str, StampedEntry]) -> dict[str, str]:
    """For the logins here, the name each has in the copy this device wrote last.

    A login that is not there under its own name was renamed when exactly one login
    that is gone was made at the same second and has a password, code or passkey in
    common. When several could be it, none counts: the merge then sees a removal and
    a new login, which loses nothing.
    """
    names: dict[str, str] = {}
    for name, entry in own.items():
        if name in before:
            was = before[name].entry
            if not _created(was) or not _created(entry) or _created(was) == _created(entry) or _linked(was, entry):
                names[name] = name
    gone: dict[str, list[str]] = {}
    for name, row in before.items():
        if name not in names and _created(row.entry):
            gone.setdefault(_created(row.entry), []).append(name)
    pairs = [(old, new) for new, entry in own.items() if new not in names
             for old in gone.get(_created(entry), []) if _linked(before[old].entry, entry)]
    olds, news = Counter(old for old, _new in pairs), Counter(new for _old, new in pairs)
    names.update({new: old for old, new in pairs if olds[old] == 1 and news[new] == 1})
    return names


def _edited(entry: dict, filed: str, row: StampedEntry, now: str) -> tuple[_Version, set[str]]:
    """This device's version of a login in its last copy, and the fields changed here since."""
    was = row.entry
    times, certain = _times_of(row)
    changes = {key for key in _fields(was) | _fields(entry) if was.get(key) != entry.get(key)}
    if _without_use(was.get(PASSKEYS_KEY)) != _without_use(entry.get(PASSKEYS_KEY)):
        changes.add(PASSKEYS_KEY)
    if entry["name"] != filed:
        changes.add("name")
    changed = row.changed
    if changes:
        modified = entry.get("modified", "")
        if not was.get("modified", "") < modified <= now or _after(modified) == modified:
            modified = now
        known = dict(times.known)
        for key in changes:
            # Another field may have been edited after the password.
            when = min(_password_time(entry), modified) if key == "password" else modified
            # Always later than the value it replaces, whatever the clocks say.
            known[key] = max(when if when > times.at(key) else modified, _after(times.at(key)))
        times = FieldTimes(times.others, known)
        changed = max(times.latest(), _after(changed))
    version = _Version(entry, changed, times, _ids(row.ids, was), (filed, row.changed),
                       certain=certain or "password" in changes, own_name=entry["name"])
    return version, changes


def _newer_removal(left: Removal | None, right: Removal) -> Removal:
    if left is None:
        return right
    older, newer = sorted((left, right), key=lambda one: (one.when, one.seen is not None, not one.renamed, one.ids))
    if newer.seen is None or older.seen is None:
        return newer
    first, second = newer.seen, older.seen
    known = {key: max(first.at(key), second.at(key)) for key in first.known.keys() | second.known.keys()}
    return replace(newer, seen=FieldTimes(max(first.others, second.others), known),
                   ids=tuple(sorted({*newer.ids, *older.ids})))


def _changed_since(removal: Removal, version: _Version) -> bool:
    """Whether this version of a removed login was changed later, or has what the removing device had not seen.

    That is a password, code or passkey, or another device's login of the same name.
    """
    times, seen = version.times, removal.seen
    if times.edited() > removal.when:
        return True
    if seen is None:
        return False
    if not version.ids <= set(removal.ids):
        return True
    if times.at("password") > seen.at("password") and (version.certain or version.changed > seen.latest()):
        return True
    return any(times.known.get(key, "") > seen.at(key) and _text(version.entry.get(key)) != "" for key in _PASSWORDLESS)


def _identify(versions: list[_Version], removals: dict[tuple[str, str], Removal]) -> None:
    """Finds the ids of the versions without: rows from 1.39.0, and logins that are not in this device's last copy.

    Such a login is the one that has its name and creation time in another copy, or
    had them before it was removed or renamed. When 1.39.0 renames a login, its copy
    has a removal of the old name, and the same password under the new one.

    Two logins here are never one: an older copy of a renamed login that was put
    back or imported stays a login of its own.
    """
    named: dict[tuple[str, str], list[_Version]] = {}
    moved: dict[str, list[_Version]] = {}
    here: set[str] = set()
    for version in versions:
        if version.ids:
            created = _created(version.entry)
            for name in {version.entry["name"], version.filed[0]}:
                named.setdefault((name, created), []).append(version)
                if created and (name, "") in removals and removals[name, ""].seen is None:
                    moved.setdefault(created, []).append(version)
            here |= version.ids if version.own_name is not None else set()
    for version in versions:
        if version.ids:
            continue
        name, created = version.entry["name"], _created(version.entry)
        same = {tuple(sorted(one.ids)) for one in named.get((name, created), []) if _linked(one.entry, version.entry)}
        renamed = {tuple(sorted(one.ids)) for one in moved.get(created, []) if _linked(one.entry, version.entry)}
        if same:
            version.ids = set(min(same))
        elif (name, created) in removals:
            version.ids = _ids(removals[name, created].ids, version.entry)
        elif version.old and len(renamed) == 1:
            version.ids = set(renamed.pop())
            version.times.known["name"] = version.changed
        else:
            version.ids = _ids((), version.entry)
        if version.own_name is not None:
            if not version.ids.isdisjoint(here):
                version.ids = {f"{created} {name}+"}
            here |= version.ids


def _grouped(versions: list[_Version]) -> list[_Login]:
    """The logins that [versions] are of, in the order they first appear."""
    logins: dict[int, _Login] = {}
    holder: dict[str, int] = {}
    for number, version in enumerate(versions):
        numbers = sorted({holder[one] for one in version.ids if one in holder}) or [number]
        login = logins.setdefault(numbers[0], _Login([], set(), numbers[0]))
        for other in numbers[1:]:
            joined = logins.pop(other)
            login.versions += joined.versions
            login.ids |= joined.ids
        login.versions.append(version)
        login.ids |= version.ids
        holder.update(dict.fromkeys(login.ids, numbers[0]))
    return list(logins.values())


def _one_per_name(logins: list[_Login], now: str) -> list[_Login]:
    """Joins logins that are one account saved on two devices, and gives two accounts under one name a name each.

    Logins of one name are two accounts when both have a username and the usernames
    differ. The name that sorts first stays, or else the older account's; names are
    the same when only letter case differs, but such logins are never joined.
    """
    def made(login: _Login) -> str:
        return min((_created(one.entry) for one in login.versions if _created(one.entry)), default="")

    def user(login: _Login) -> str:
        return name_key(_text(login.newest("username").entry.get("username")))

    named: dict[str, list[_Login]] = {}
    for login in logins:
        named.setdefault(name_key(login.name), []).append(login)
    taken, result = set(named), [group[0] for group in named.values() if len(group) == 1]
    for key in sorted(key for key, group in named.items() if len(group) > 1):
        accounts: list[_Login] = []
        for login in sorted(named[key], key=lambda one: (one.name, made(one), sorted(one.ids))):
            same = next((one for one in accounts if one.name == login.name and (
                made(one) == made(login) or user(one) == user(login) or not user(one) or not user(login))), None)
            if same is None:
                accounts.append(login)
                continue
            same.versions += login.versions
            same.ids |= login.ids
            same.settle()
            same.place = min(same.place, login.place)
        for login in accounts[1:]:
            login.name, login.named = numbered_name(login.name, taken), now
            taken.add(name_key(login.name))
        result += accounts
    return sorted(result, key=lambda login: login.place)


def _merged_history(versions: list[_Version], password: str, replaced_at: str) -> list[dict]:
    """Every earlier password, the latest replaced first; at most MAX_HISTORY."""
    histories = [version.entry.get("history") or [] for version in versions]
    past: dict[str, str] = {}
    for row in (row for history in histories for row in history):
        past[row["password"]] = max(past.get(row["password"], ""), row.get("replaced_at", ""))
    lost = {version.entry["password"] for version in versions} - past.keys() - {password, ""}
    if not lost and password not in past and all(history == histories[0] for history in histories):
        return histories[0]
    past.update({other: replaced_at for other in lost})
    past.pop(password, None)
    rows = sorted(past.items(), key=lambda pair: (pair[1], pair[0]), reverse=True)[:MAX_HISTORY]
    return [{"password": other, "replaced_at": when} for other, when in rows]


def _combined(login: _Login) -> StampedEntry | None:
    """One login from every version of it, or None when nothing is left to sign in with."""
    versions, first, ids = login.versions, login.versions[0], tuple(sorted(login.ids))
    if (first.entry["name"], first.times.known.get("name", ""), first.times.known.get("created", "")) == (
            login.name, login.named, login.returned) and all(
            (one.entry, one.changed, one.times) == (first.entry, first.changed, first.times) for one in versions):
        return StampedEntry(first.entry, first.changed, first.times, ids)

    others = max(version.times.others for version in versions)
    known = {name: when for name, when in (("name", login.named), ("created", login.returned)) if when}
    entry: dict = {}
    for key in sorted(set().union(*(_fields(one.entry) | one.times.known.keys() for one in versions)) - _COMBINED):
        newest = login.newest(key)
        sure, when, value, listed = newest.says(key)
        if key in newest.entry:
            entry[key] = newest.entry[key]
        if key == "password" and not newest.certain:
            continue
        if listed or when != others or (sure and not value and key not in _FLAGS):
            known[key] = when
    changes = [version.times.known.get(PASSKEYS_KEY, "") for version in versions]
    if any(changes):
        known[PASSKEYS_KEY] = max(changes)
    ranked = sorted(versions, key=lambda one: (one.times.latest(), _text(one.entry).encode("utf-8")), reverse=True)
    entry = with_merged(entry, [version.entry for version in ranked])
    if not entry["password"] and not needs_no_password(entry):
        # Cleared on one device, while the passkeys or code that replaced it went on another.
        kept = [version for version in versions if version.entry["password"]]
        if not kept:
            return None
        entry["password"] = max(kept, key=lambda version: version.says("password")).entry["password"]
        known["password"] = _after(max(version.times.at("password") for version in versions))
    entry["name"] = login.name
    for key, pick in (("created", min), ("modified", max), ("last_used", max)):
        found = [version.entry[key] for version in versions if version.entry.get(key)]
        if found:
            entry[key] = pick(found)
    history = _merged_history(versions, entry["password"], known.get("password", others))
    if history:
        entry["history"] = history
    entry = _to_json(_from_json(entry))

    times = FieldTimes(others, known)
    changed = max([times.latest(), *(version.changed for version in versions)])
    different = [version for version in versions if not _alike(version.entry, entry)]
    if any(version.old for version in different) and max(version.changed for version in different) >= changed:
        # 1.39.0 takes the login with the latest time whole, so this one has to be later.
        changed = _after(changed)
    return StampedEntry(entry, changed, times, ids)


class _Bounds:
    """Reads times later than this device's clock plus MAX_CLOCK_SKEW as that bound, and counts such rows."""

    def __init__(self, now: str):
        self.ceiling = _stamp_ceiling(now)
        self.lowered = 0

    def _times(self, times: FieldTimes | None) -> FieldTimes | None:
        if times is None:
            return None
        return FieldTimes(min(times.others, self.ceiling),
                          {key: min(when, self.ceiling) for key, when in times.known.items()})

    def row(self, row: StampedEntry) -> StampedEntry:
        bounded = row._replace(changed=min(row.changed, self.ceiling), times=self._times(row.times))
        self.lowered += bounded != row
        return bounded

    def removal(self, removal: Removal) -> Removal:
        bounded = replace(removal, when=min(removal.when, self.ceiling), seen=self._times(removal.seen))
        self.lowered += bounded != removal
        return bounded


def merge(
    local: list[SavedPassword],
    base: DeviceCopy | None,
    peers: list[DeviceCopy],
    device: str,
    now: str,
    *,
    kind: str = "",
    forget: dict[str, str] | None = None,
) -> MergeResult:
    """Merge this device's list with the other devices' copies. Pure; touches no files.

    Devices removed with Manage devices ([forget], or listed in any copy) go into this
    device's copy. Their copies are still merged this once, so nothing only they held
    is lost; plan_sync then deletes their files.
    """
    forgotten = forgotten_devices(base, peers, device, now, forget)
    bounds = _Bounds(now)
    before = {name: bounds.row(row) for name, row in base.entries.items()} if base else {}
    removals = {key: bounds.removal(removal) for key, removal in base.deleted.items()} if base else {}
    own = {item.name: _to_json(item) for item in local}

    def remove(name: str, created: str, removal: Removal) -> None:
        removals[name, created] = _newer_removal(removals.get((name, created)), removal)

    # This device's logins, dated by what changed since its last copy, and the ones that are gone since.
    filed_as = _filed_as(own, before)
    versions: list[_Version] = []
    edited: dict[str, set[str]] = {}
    for name, entry in own.items():
        if name in filed_as:
            version, edited[name] = _edited(entry, filed_as[name], before[filed_as[name]], now)
        else:
            row = bounds.row(StampedEntry(entry, entry.get("modified") or _created(entry)))
            times, certain = _guessed_times(entry, row.changed)
            removal = removals.get((name, _created(entry))) or removals.get((name, ""))
            if removal is not None and not removal.renamed and removal.when >= row.changed:
                # Put back after it was removed, for example with Undo.
                times.known["created"] = max(now, _after(removal.when))
            version = _Version(entry, times.latest(), times, set(), (name, row.changed),
                               exact=False, certain=certain, own_name=name)
            edited[name] = {key for key in _fields(entry) if _text(entry[key])}
        versions.append(version)
    for name in before.keys() - set(filed_as.values()):
        row = before[name]
        remove(name, _created(row.entry), Removal(
            max(now, row.changed), _times_of(row)[0],
            tuple(sorted(_ids(row.ids, row.entry)))))

    # The other devices'.
    for peer in peers:
        for name, row in peer.entries.items():
            row = bounds.row(row)
            entry, changed, stored, ids = row
            times, certain = _times_of(row)
            versions.append(_Version(entry, changed, times, _ids(ids, entry) if stored else set(), (name, changed),
                                     old=stored is None, exact=stored is not None, certain=certain))
        for (name, created), removal in peer.deleted.items():
            remove(name, created, bounds.removal(removal))
    described: dict[str, str] = {}
    for (name, _created_at), removal in removals.items():
        if removal.seen is not None:
            described[name] = max(described.get(name, ""), removal.when)
    # 1.39.0 passes removals on without their details, at the same time.
    removals = {key: removal for key, removal in removals.items()
                if removal.seen is not None or removal.when > described.get(key[0], "")}

    _identify(versions, removals)
    logins: list[_Login] = []
    kept = 0
    removed_ids: dict[str, list[Removal]] = {}
    for removal in removals.values():
        for one in removal.ids if not removal.renamed else ():
            removed_ids.setdefault(one, []).append(removal)
    for login in _grouped(versions):
        for version in login.versions:
            if not version.exact and "created" not in version.times.known:
                twin = next((one for one in login.versions if one.exact and _alike(one.entry, version.entry)), None)
                if twin is not None:
                    # This row only passes the login on: the other one knows the times.
                    version.times, version.exact, version.certain = twin.times, True, twin.certain
        login.settle()
        unnamed = removals.get((login.name, ""))
        if unnamed is not None and unnamed.seen is None and all(
                version.times.latest() <= unnamed.when for version in login.versions):
            if base is None or not any(
                    edited[version.own_name] & _SIGN_IN for version in login.versions if version.own_name is not None):
                continue
            # No other device can have seen the password, code or passkey that is new here since the last sync.
            login.returned = _after(unnamed.when)
            kept += 1
        found = [removal for one in login.ids for removal in removed_ids.get(one, [])]
        if found:
            removal = found[0]
            for other in found[1:]:
                removal = _newer_removal(removal, other)
            changed_since = any(_changed_since(removal, version) for version in login.versions)
            if not changed_since and login.returned <= removal.when:
                for version in login.versions:
                    remove(version.filed[0], _created(version.entry), removal)
                continue
            if changed_since and (login.returned <= removal.when or not login.here()):
                kept += 1
            login.returned = max(login.returned, _after(removal.when))
        logins.append(login)

    logins = _one_per_name(logins, now)
    rows: dict[str, StampedEntry] = {}
    for login in logins:
        combined = _combined(login)
        if combined is None:
            continue
        rows[login.name] = combined
        for version in login.versions:
            if version.filed[0] != login.name:
                remove(version.filed[0], _created(version.entry), Removal(
                    max(login.named, version.filed[1]), FieldTimes(), combined.ids, renamed=True))
    for (name, _created_at), removal in removals.items():
        # 1.39.0 goes by these two times alone.
        if name in rows and rows[name].changed <= removal.when:
            rows[name] = rows[name]._replace(changed=_after(removal.when))

    # What became of the logins this device had.
    conflicts = updated = gone = 0
    came = {version.own_name: rows[login.name].entry for login in logins if login.name in rows
            for version in login.versions if version.own_name is not None}
    for name, entry in own.items():
        result = came.get(name)
        if result is None:
            gone += 1
            conflicts += bool(edited[name])
            continue
        updated += result != entry
        conflicts += any(_text(result.get(key)) != _text(entry.get(key)) for key in edited[name] - {"name", PASSKEYS_KEY})
    added = sum(login.name in rows and not login.here() for login in logins)

    floor = _stamp_floor(now)
    present = {(name, _created(row.entry)) for name, row in rows.items()}
    deleted = sorted(
        ((key, removal) for key, removal in removals.items()
         if removal.when >= floor and key not in present and (removal.seen is not None or key[0] not in rows)),
        key=lambda pair: (pair[1].when, pair[0]),
        reverse=True,
    )[:MAX_DELETIONS]
    copy = DeviceCopy(device, now, rows, dict(deleted), kind, forgotten)
    items = [_from_json(row.entry) for row in rows.values()]
    return MergeResult(items, copy, added, updated, gone, conflicts, bounds.lowered, kept)


def _times_json(times: FieldTimes | None) -> dict:
    if times is None:
        return {}
    return {"others": times.others, **({"fields": dict(sorted(times.known.items()))} if times.known else {})}


def _ids_json(name: str, created: str, ids: tuple[str, ...]) -> dict:
    return {} if set(ids) <= {f"{created} {name}"} else {"ids": list(ids)}


def _times_from(row: dict) -> FieldTimes | None:
    """The times in a stored row; None in a row from 1.39.0 or earlier. ValueError when they are malformed."""
    if "others" not in row:
        return None
    others, known = row["others"], row.get("fields", {})
    if not isinstance(others, str) or not isinstance(known, dict) or not all(isinstance(at, str) for at in known.values()):
        raise ValueError(_("A synced copy is damaged."))
    return FieldTimes(others, dict(known))


def _ids_from(row: dict) -> tuple[str, ...]:
    ids = row.get("ids", [])
    if not isinstance(ids, list) or not all(isinstance(one, str) for one in ids):
        raise ValueError(_("A synced copy is damaged."))
    return tuple(sorted(set(ids)))


def encode_copy(copy: DeviceCopy) -> bytes:
    payload = {
        "format": SYNC_FORMAT,
        "version": _VERSIONS[file_level(row.entry for row in copy.entries.values())],
        "device": copy.device,
        "written": copy.written,
        "entries": [
            {"changed": row.changed, "entry": row.entry, **_times_json(row.times),
             **_ids_json(row.entry["name"], _created(row.entry), row.ids)}
            for row in copy.entries.values()
        ],
        "deleted": [
            {"name": name, "deleted": removal.when, **({"created": created} if created else {}),
             **({"renamed": True} if removal.renamed else {}), **_times_json(removal.seen),
             **_ids_json(name, created, removal.ids)}
            for (name, created), removal in copy.deleted.items()
        ],
    }
    # Optional fields, like the times and ids above: older versions ignore them.
    if copy.kind:
        payload["kind"] = copy.kind
    if copy.forgotten:
        payload["forgotten"] = [{"device": other, "forgotten": when} for other, when in copy.forgotten.items()]
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def decode_copy(raw: bytes) -> DeviceCopy:
    damaged = _("A synced copy is damaged.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError(damaged) from exc
    if not isinstance(data, dict) or data.get("format") != SYNC_FORMAT:
        raise ValueError(damaged)
    if data.get("version") not in _VERSIONS.values() or isinstance(data.get("version"), bool):
        raise ValueError(_("A synced copy was made by a newer version of Local Password. Update this device."))
    device, written = data.get("device"), data.get("written")
    rows, gone = data.get("entries"), data.get("deleted")
    if not isinstance(device, str) or not isinstance(written, str) or not isinstance(rows, list) or not isinstance(gone, list):
        raise ValueError(damaged)
    entries: dict[str, StampedEntry] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("changed"), str) or not isinstance(row.get("entry"), dict):
            raise ValueError(damaged)
        item = _from_json(row["entry"])
        entries.setdefault(item.name, StampedEntry(_to_json(item), row["changed"], _times_from(row), _ids_from(row)))
    deleted: dict[tuple[str, str], Removal] = {}
    for row in gone:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not isinstance(row.get("deleted"), str):
            raise ValueError(damaged)
        key, seen, ids = (row["name"], row.get("created", "")), _times_from(row), _ids_from(row)
        if not isinstance(key[1], str):
            raise ValueError(damaged)
        if seen is not None and not ids:
            ids = (f"{key[1]} {key[0]}",)
        deleted[key] = _newer_removal(deleted.get(key), Removal(row["deleted"], seen, ids, row.get("renamed") is True))
    kind = data.get("kind", "")
    if kind not in DEVICE_KINDS:
        kind = ""  # Unknown or missing: shown as a device of unknown kind.
    forgotten: dict[str, str] = {}
    rows = data.get("forgotten", [])
    if not isinstance(rows, list):
        raise ValueError(damaged)
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("device"), str) or not isinstance(row.get("forgotten"), str):
            raise ValueError(damaged)
        if re.fullmatch(r"[0-9a-f]{16}", row["device"]) and _STAMP_TEXT.fullmatch(row["forgotten"]):
            forgotten[row["device"]] = max(forgotten.get(row["device"], ""), row["forgotten"])
    return DeviceCopy(device, written, entries, deleted, kind, forgotten)


def _read(path: Path) -> bytes | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SYNC_FILE:
            return None
        return path.read_bytes()
    except OSError:
        return None


def _write_atomic(path: Path, blob: bytes) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(temporary, flags, 0o600)
    try:
        os.write(descriptor, blob)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.replace(temporary, path)
    fsync_directory(path.parent)


def peer_files(folder: Path, device: str) -> list[Path]:
    own = file_name(device)
    try:
        names = sorted(entry.name for entry in os.scandir(folder))
    except OSError:
        return []
    return [folder / name for name in names if FILE_PATTERN.match(name) and name != own]


def _device_of(path: Path) -> str:
    """The device ID in a device file's name (see peer_files)."""
    match = FILE_PATTERN.match(path.name)
    return match.group(1) if match else ""


def cloud_placeholders(folder: Path) -> list[Path]:
    """Device files in [folder] that iCloud Drive lists but has not downloaded, by their real path."""
    try:
        names = sorted(entry.name for entry in os.scandir(folder))
    except OSError:
        return []
    found = (CLOUD_PLACEHOLDER.match(name) for name in names)
    return [folder / match.group(1) for match in found if match and match.group(1) not in names]


def _start_cloud_downloads(paths: list[Path]) -> None:
    """Ask macOS to download [paths] from iCloud Drive. Local only: iCloud Drive itself fetches them."""
    import ctypes

    import macos_objc

    objc = macos_objc.load()
    if objc is None:
        return
    pointer = ctypes.c_void_p
    with objc.pool():
        manager = objc.send(objc.cls("NSFileManager"), "defaultManager")
        for path in paths:
            url = objc.send(objc.cls("NSURL"), "fileURLWithPath:", objc.string(str(path)), argtypes=[pointer])
            objc.send(manager, "startDownloadingUbiquitousItemAtURL:error:", url, None,
                      restype=ctypes.c_bool, argtypes=[pointer, pointer])


def request_cloud_downloads(folder: Path) -> int:
    """Start downloading device files that are still iCloud placeholders. Returns how many there are."""
    waiting = cloud_placeholders(folder)
    if waiting and sys.platform == "darwin":
        try:
            _start_cloud_downloads(waiting)
        except (OSError, AttributeError, TypeError):
            pass
    return len(waiting)


def sync_folder(
    folder: Path,
    settings: SyncSettings,
    material,
    local: list[SavedPassword],
    *,
    now: str | None = None,
    cache: PeerCache | None = None,
    forget: dict[str, str] | None = None,
) -> SyncOutcome:
    """Merge with every device's copy in [folder], then publish this device's copy.

    Returns the new local list in ``items`` (None when nothing changed here) and
    the settings to store. Copies sealed with another passphrase are counted, not read.
    """
    return publish_sync(plan_sync(folder, settings, material, local, now=now, cache=cache, forget=forget))


def plan_sync(
    folder: Path,
    settings: SyncSettings,
    material,
    local: list[SavedPassword],
    *,
    now: str | None = None,
    cache: PeerCache | None = None,
    forget: dict[str, str] | None = None,
) -> SyncPlan:
    """Read and merge every device's copy in [folder] and seal this device's new copy.

    Writes nothing: publish_sync writes the copy, once the caller has saved the
    merged list (or found it has nothing to save). With a [cache], peer files that did
    not change since the last run are not read or decrypted again. Safe to run off
    the UI thread: it only reads the folder and its arguments.
    """
    if material is None or not material.recovery_wrap:
        raise ValueError(_("Unlock the vault and add a recovery key before syncing it."))
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(_("The sync folder is missing. Check that the sync app is running, or choose the folder again."))
    now = now or utc_now()
    waiting = request_cloud_downloads(folder)
    device = settings.device or new_device_id()
    own_path = folder / file_name(device)
    own_blob = _read(own_path)
    base: DeviceCopy | None = None
    collided = False
    if own_blob is not None:
        if settings.written and hashlib.sha256(own_blob).hexdigest() == settings.written:
            try:
                raw = same_key_bytes(own_blob, material)
                base = decode_copy(raw) if raw is not None else None
            except ValueError:
                base = None
        else:
            # Not the file this device last wrote: another device copied this name, or
            # the vault was replaced on purpose. Read it as a peer under a new name, so
            # nothing in it is lost and nothing missing from it counts as deleted.
            collided = True
    stale = own_path if collided else None
    stale_merged = False
    if collided:
        device = new_device_id()
        own_path = folder / file_name(device)

    if cache is not None and cache.owner is not material:
        cache.owner = material
        cache.files.clear()
    seen: set[str] = set()
    peers: list[DeviceCopy] = []
    paths: list[Path] = []
    unreadable = 0
    locked: list[str] = []  # One for each file, so a device can be in it twice.
    for path in peer_files(folder, device):
        stamp = _file_stamp(path)
        known = cache.files.get(str(path)) if cache is not None else None
        if known is not None and stamp is not None and known[0] == stamp:
            seen.add(str(path))
            if known[1] is None:
                locked.append(_device_of(path))
                continue
            peers.append(known[1])
            paths.append(path)
            stale_merged = stale_merged or path == stale
            continue
        blob = _read(path)
        if blob is None:
            unreadable += 1
            continue
        try:
            raw = same_key_bytes(blob, material)
        except ValueError:
            unreadable += 1
            continue
        if raw is None:
            locked.append(_device_of(path))
            if cache is not None and stamp is not None:
                cache.files[str(path)] = (stamp, None)
                seen.add(str(path))
            continue
        try:
            copy = decode_copy(raw)
        except ValueError:
            unreadable += 1
            continue
        peers.append(copy)
        paths.append(path)
        if cache is not None and stamp is not None:
            cache.files[str(path)] = (stamp, copy)
            seen.add(str(path))
        if path == stale:
            stale_merged = True
    if cache is not None:
        for gone in set(cache.files) - seen:
            del cache.files[gone]

    forgotten = forgotten_devices(base, peers, device, now, forget)
    dropped = tuple(path for path, peer in zip(paths, peers) if is_forgotten(peer, forgotten) and path != stale)
    kept_peers = [peer for peer in peers if not is_forgotten(peer, forgotten)]
    result = merge(local, base, peers, device, now, kind=this_device_kind(), forget=forget)
    changed_here = result.added or result.updated or result.removed
    publish = True
    if base is not None:
        publish = encode_copy(replace(result.copy, written="")) != encode_copy(replace(base, written=""))
    written = "" if collided else settings.written
    outcome = SyncOutcome(
        items=result.items if changed_here else None,
        settings=SyncSettings(str(folder), device, written),
        added=result.added,
        updated=result.updated,
        removed=result.removed,
        devices=len({peer.device for peer in kept_peers}),
        other_passphrase=len(locked),
        unreadable=unreadable,
        wrote=publish,
        conflicts=result.conflicts,
        clamped=result.clamped,
        kept=result.kept,
        waiting=waiting,
        peers=_peer_devices(kept_peers),
        locked=tuple(dict.fromkeys(locked)),
    )
    blob = seal_bytes(material, encode_copy(result.copy)) if publish else None
    return SyncPlan(outcome, own_path, blob, stale if stale is not None and stale_merged else None, dropped)


def _peer_devices(peers: list[DeviceCopy]) -> tuple[PeerDevice, ...]:
    """One row per device, with its newest copy (a sync app can leave conflicted copies)."""
    newest: dict[str, DeviceCopy] = {}
    for peer in peers:
        if peer.device not in newest or peer.written > newest[peer.device].written:
            newest[peer.device] = peer
    rows = sorted(newest.values(), key=lambda peer: (peer.written, peer.device), reverse=True)
    return tuple(PeerDevice(peer.device, peer.kind, peer.written) for peer in rows)


def publish_sync(plan: SyncPlan) -> SyncOutcome:
    """Write this device's copy that [plan] prepared and remove the file it replaces.

    Returns the outcome with the settings to store. Raises OSError when the write
    fails; then store nothing, and the next run reads the old file as before.
    """
    written = plan.outcome.settings.written
    if plan.blob is not None:
        _write_atomic(plan.own_path, plan.blob)
        written = hashlib.sha256(plan.blob).hexdigest()
    for path in (plan.stale, *plan.dropped) if plan.stale is not None else plan.dropped:
        try:
            path.unlink()
        except OSError:
            pass
    return replace(plan.outcome, settings=replace(plan.outcome.settings, written=written))


def reseal_own_copy(settings: SyncSettings, old, new) -> SyncSettings:
    """Seal this device's copy with the vault's new key. Returns the settings to store.

    For a passphrase change: the old passphrase then no longer opens the copy, and the next
    sync still knows what this device last published, so a login removed here before the
    change stays removed. When it cannot be done the settings come back unchanged, and the
    next sync writes the copy again from the vault.
    """
    if not (settings.folder and settings.device and settings.written):
        return settings
    path = Path(settings.folder) / file_name(settings.device)
    blob = _read(path)
    if blob is None or hashlib.sha256(blob).hexdigest() != settings.written:
        return settings
    try:
        raw = same_key_bytes(blob, old)
        if raw is None:
            return settings
        sealed = seal_bytes(new, raw)
        _write_atomic(path, sealed)
    except (OSError, ValueError):
        return settings
    return replace(settings, written=hashlib.sha256(sealed).hexdigest())


def remove_locked_files(folder: Path, device: str, material) -> bool:
    """Delete [device]'s files in the folder that this vault's key does not open.

    For Manage devices: after a passphrase change, a device no longer in use leaves a file
    that the old passphrase still opens. Returns False when one could not be deleted.
    """
    clean = True
    for path in peer_files(folder, ""):
        if _device_of(path) != device or file_sealed_with(path, material) is not False:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            clean = False
    return clean


def unlock_other_copy(folder: Path, settings: SyncSettings, material, secret: str):
    """Key material of a device copy that [secret] opens but this vault's key does not."""
    for path in peer_files(folder, settings.device):
        blob = _read(path)
        if blob is None:
            continue
        try:
            if same_key_bytes(blob, material) is not None:
                continue
        except ValueError:
            continue
        try:
            other, raw = open_sealed_bytes(secret, blob)
            decode_copy(raw)
        except ValueError:
            continue
        return other
    return None


@dataclass(frozen=True)
class JoinResult:
    """A new device's vault, made from the device copies in a sync folder."""

    material: object
    items: list[SavedPassword]
    settings: SyncSettings
    devices: int
    other_passphrase: int = 0
    waiting: int = 0


def join_folder(folder: Path, secret: str, *, now: str | None = None) -> JoinResult:
    """Open the vault the other devices share in [folder] with its passphrase or recovery key.

    For a device that has no vault yet. The first device copy that [secret] opens
    gives the key, so this device uses the same passphrase and recovery key as the
    others; every copy sealed with that key is merged into the list returned. Writes
    nothing: the caller saves the vault, stores the settings, and the next sync
    publishes this device's copy. Raises ValueError when no copy opens.
    """
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(_("The sync folder is missing. Check that the sync app is running, or choose the folder again."))
    waiting = request_cloud_downloads(folder)
    candidates = peer_files(folder, "")
    material = None
    for path in candidates:
        blob = _read(path)
        if blob is None:
            continue
        try:
            found, raw = open_sealed_bytes(secret, blob)
            decode_copy(raw)
        except ValueError:
            continue
        material = found
        break
    if material is None:
        still_coming = (
            " " + _("Some files are still downloading from iCloud Drive. Try again in a minute.") if waiting else ""
        )
        if not candidates:
            raise ValueError(_("No other device has synced to this folder yet.") + still_coming)
        raise ValueError(_("That passphrase or recovery key did not open the files in this folder.") + still_coming)
    plan = plan_sync(folder, SyncSettings(str(folder), new_device_id(), ""), material, [], now=now)
    outcome = plan.outcome
    return JoinResult(
        material,
        outcome.items or [],
        SyncSettings(str(folder), outcome.settings.device, ""),
        outcome.devices,
        outcome.other_passphrase,
        outcome.waiting,
    )
