"""Keep the vault in step on several devices through a folder that a sync tool shares.

Each device writes only its own file, ``local-password-<device>.lpsync``, so a tool
such as Syncthing, Dropbox, or iCloud Drive never sees two writers on one file.
Every file is sealed in the same LPV2 envelope, with the same key, as saved.vault.
It holds the device's entries, each with the time this vault first saw that
version, and the names deleted recently.

The file a device wrote last time is the base of a three-way merge. An entry that
differs from it gets a new stamp; a name that has gone since then becomes a
deletion. For each name the newest stamp wins, a deletion wins over versions that
are not newer, and the passwords of the versions that lose move to its history.
Every device applies the same rules to the same files, so all of them settle on
the same list. Android's FolderSync.kt follows these rules exactly.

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
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from i18n import _
from vault_model import PasswordRevision, SavedPassword, distinct_names, utc_now
from passkeys import with_merged
from sign_in import CODE_ONLY, ORDINARY, PASSKEY_ONLY, file_level, needs_no_password
from vault_store import (
    _entry_from_json,
    _entry_to_json,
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
_STAMP_TEXT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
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
class DeviceCopy:
    """One device's published state: name -> (entry JSON, stamp), and deletions."""

    device: str
    written: str
    entries: dict[str, tuple[dict, str]]
    deleted: dict[str, str]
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
    # Names edited here since the last sync that a newer edit or deletion elsewhere
    # replaced (the password edited here moves to history), and stamps lowered to
    # now + MAX_CLOCK_SKEW.
    conflicts: int = 0
    clamped: int = 0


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
    # Device files iCloud Drive has not downloaded yet (asked to download; read next time).
    waiting: int = 0
    peers: tuple[PeerDevice, ...] = ()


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


def _same(left: dict, right: dict) -> bool:
    """Equal apart from last_used, which every copy merges by taking the latest."""
    def strip(entry: dict) -> dict:
        return {key: value for key, value in entry.items() if key != "last_used"}

    return json.dumps(strip(left), sort_keys=True, ensure_ascii=False) == json.dumps(
        strip(right), sort_keys=True, ensure_ascii=False
    )


def _extra_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(part, str) for part in value):
        return "\x01".join(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return ""


def tiebreak(entry: dict) -> bytes:
    """Order two versions with the same stamp the same way on every platform."""
    parts = [
        entry.get("password", ""),
        entry.get("username", ""),
        entry.get("url", ""),
        entry.get("notes", ""),
        entry.get("category", ""),
        "1" if entry.get("favorite") else "0",
        "1" if entry.get("archived") else "0",
        entry.get("created", ""),
        entry.get("modified", ""),
    ]
    known = {"name", "password", "username", "url", "notes", "category", "favorite", "archived",
             "created", "modified", "last_used", "history"}
    for key in sorted(key for key in entry if key not in known):
        parts.append(f"{key}={_extra_text(entry[key])}")
    for revision in entry.get("history", []) or []:
        parts.append(f"{revision.get('password', '')}\x01{revision.get('replaced_at', '')}")
    return "\x00".join(str(part) for part in parts).encode("utf-8")


def _version_key(version: tuple[dict, str]) -> tuple[str, bytes]:
    return version[1], tiebreak(version[0])


def _merge_history(winner: SavedPassword, losers: list[SavedPassword], replaced_at: str) -> tuple[PasswordRevision, ...]:
    revisions: list[PasswordRevision] = []
    seen = {winner.password}

    def keep(password: str, replaced_at: str) -> None:
        # A passkey-only version has no password to remember.
        if not password or password in seen or len(revisions) >= MAX_HISTORY:
            return
        seen.add(password)
        revisions.append(PasswordRevision(password, replaced_at))

    for loser in losers:
        keep(loser.password, replaced_at)
    for revision in winner.history:
        keep(revision.password, revision.replaced_at)
    for loser in losers:
        for revision in loser.history:
            keep(revision.password, revision.replaced_at)
    return tuple(revisions)


def _stamp_ceiling(now: str) -> str:
    moment = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (moment + MAX_CLOCK_SKEW).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stamp_floor(now: str) -> str:
    moment = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (moment - timedelta(days=DELETION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")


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
    base_entries = base.entries if base else {}
    ceiling = _stamp_ceiling(now)
    clamped = 0

    def bound(stamp: str) -> str:
        nonlocal clamped
        if stamp > ceiling:
            clamped += 1
            return ceiling
        return stamp

    deleted: dict[str, str] = {name: bound(when) for name, when in base.deleted.items()} if base else {}

    ours: dict[str, tuple[dict, str]] = {}
    local_json: dict[str, dict] = {}
    edited: set[str] = set()
    for item in local:
        entry = _to_json(item)
        local_json[item.name] = entry
        previous = base_entries.get(item.name)
        if previous is not None and _same(previous[0], entry):
            stamp = bound(previous[1])
        else:
            stamp = now if previous is not None else bound(item.modified or item.created)
            edited.add(item.name)
        ours[item.name] = (entry, stamp)
    for name in base_entries:
        if name not in ours:
            deleted[name] = max(deleted.get(name, ""), now)

    versions: dict[str, list[tuple[dict, str]]] = {}
    order: list[str] = []
    for name, version in ours.items():
        versions.setdefault(name, []).append(version)
        order.append(name)
    for peer in peers:
        for name, (entry, stamp) in peer.entries.items():
            if name not in versions:
                versions[name] = []
                order.append(name)
            versions[name].append((_to_json(_from_json(entry)), bound(stamp)))
        for name, when in peer.deleted.items():
            when = bound(when)
            if when > deleted.get(name, ""):
                deleted[name] = when

    items: list[SavedPassword] = []
    published: dict[str, tuple[dict, str]] = {}
    conflicts = 0
    for name in order:
        ranked = sorted(versions[name], key=_version_key, reverse=True)
        winner_json, stamp = ranked[0]
        lost_here = name in edited and not _same(winner_json, local_json[name])
        if deleted.get(name, "") >= stamp and name in deleted:
            conflicts += name in edited
            continue
        conflicts += lost_here
        winner = _from_json(winner_json)
        losers = [_from_json(entry) for entry, _stamp in ranked[1:]]
        last_used = max([winner.last_used, *(loser.last_used for loser in losers)])
        extras = with_merged(winner.extras, [entry for entry, _stamp in ranked])
        if not winner.password and not needs_no_password(extras):
            # Its last passkeys were deleted on different devices: nothing is left to sign in with.
            continue
        merged = replace(
            winner, history=_merge_history(winner, losers, stamp), last_used=last_used, extras=extras
        )
        items.append(merged)
        published[name] = (_to_json(merged), stamp)

    # Two devices can each create a name that differs only in letter case. Rename
    # the same one every device would, publish it under the new name, and mark
    # the old name deleted so the other devices drop it instead of renaming again.
    unique = distinct_names(items)
    for before, after in zip(items, unique):
        if before.name != after.name:
            del published[before.name]
            published[after.name] = (_to_json(after), now)
            deleted[before.name] = max(deleted.get(before.name, ""), now)
    items = unique

    floor = _stamp_floor(now)
    kept = sorted(
        ((name, when) for name, when in deleted.items() if when >= floor and name not in published),
        key=lambda pair: (pair[1], pair[0]),
        reverse=True,
    )[:MAX_DELETIONS]

    names = {item.name for item in items}
    added = sum(1 for name in names if name not in local_json)
    removed = sum(1 for name in local_json if name not in names)
    updated = sum(
        1
        for name, (entry, _stamp) in published.items()
        if name in local_json and (not _same(entry, local_json[name])
                                   or entry.get("last_used", "") != local_json[name].get("last_used", ""))
    )
    copy = DeviceCopy(device, now, published, dict(kept), kind, forgotten)
    return MergeResult(items, copy, added, updated, removed, conflicts, clamped)


def encode_copy(copy: DeviceCopy) -> bytes:
    payload = {
        "format": SYNC_FORMAT,
        "version": _VERSIONS[file_level(entry for entry, _stamp in copy.entries.values())],
        "device": copy.device,
        "written": copy.written,
        "entries": [{"changed": stamp, "entry": entry} for entry, stamp in copy.entries.values()],
        "deleted": [{"name": name, "deleted": when} for name, when in copy.deleted.items()],
    }
    # Optional fields: older versions ignore them.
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
    entries: dict[str, tuple[dict, str]] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("changed"), str) or not isinstance(row.get("entry"), dict):
            raise ValueError(damaged)
        item = _from_json(row["entry"])
        entries.setdefault(item.name, (_to_json(item), row["changed"]))
    deleted: dict[str, str] = {}
    for row in gone:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not isinstance(row.get("deleted"), str):
            raise ValueError(damaged)
        deleted[row["name"]] = max(deleted.get(row["name"], ""), row["deleted"])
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
    other_passphrase = unreadable = 0
    for path in peer_files(folder, device):
        stamp = _file_stamp(path)
        known = cache.files.get(str(path)) if cache is not None else None
        if known is not None and stamp is not None and known[0] == stamp:
            seen.add(str(path))
            if known[1] is None:
                other_passphrase += 1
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
            other_passphrase += 1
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
        other_passphrase=other_passphrase,
        unreadable=unreadable,
        wrote=publish,
        conflicts=result.conflicts,
        clamped=result.clamped,
        waiting=waiting,
        peers=_peer_devices(kept_peers),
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
