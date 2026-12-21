#!/usr/bin/env python3
"""Regenerate android/vault/src/test/resources/sync_vectors.json from folder_sync.merge.

Both tests/test_folder_sync.py and FolderSyncTest.kt check these cases, so the
desktop and Android merges agree. Review the printed results by hand before
committing a change to the expected values.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import folder_sync as sync  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/sync_vectors.json"
DEVICE = "a" * 16


def T(hour: int, minute: int = 0, second: int = 0) -> str:
    return f"2026-12-01T{hour:02d}:{minute:02d}:{second:02d}Z"


def e(name: str, password: str, **fields) -> dict:
    return {"name": name, "password": password, **fields}


def pk(credential: str, created: str) -> dict:
    """A synthetic passkey; the key is placeholder text, not a real key."""
    return {"credential_id": credential, "rp_id": "forum.example", "algorithm": -7,
            "private_key": "c3ludGhldGljLWtleQ", "user_handle": "dXNlci0x", "created": created}


def copy(device: str, entries, deleted=None, *, written=None, forgotten=None) -> dict:
    data = {
        "device": device,
        "written": written or T(0),
        "entries": [{"changed": stamp, "entry": entry} for entry, stamp in entries],
        "deleted": [{"name": name, "deleted": when} for name, when in (deleted or {}).items()],
    }
    if forgotten:
        data["forgotten"] = [{"device": other, "forgotten": when} for other, when in forgotten.items()]
    return data


def cases() -> list[dict]:
    email = e("Email", "one", created=T(1), modified=T(1))
    history = [{"password": f"h{index}", "replaced_at": T(0, index)} for index in range(4)]
    rows = [
        ("unchanged_keeps_its_stamp", "An entry equal to the base keeps the base stamp, so nothing changes.",
         [email], copy(DEVICE, [(email, T(2))]), []),
        ("local_edit_gets_a_new_stamp", "A local edit is stamped now and beats the peer's older copy.",
         [e("Email", "two", created=T(1), modified=T(1))], copy(DEVICE, [(email, T(2))]),
         [copy("b" * 16, [(email, T(2))])]),
        ("local_delete_becomes_a_deletion", "A name gone since the base is deleted everywhere.",
         [], copy(DEVICE, [(email, T(2))]), [copy("b" * 16, [(email, T(2))])]),
        ("newer_peer_wins_and_old_password_moves_to_history",
         "The peer's newer version wins; the local password is kept in history.",
         [email], copy(DEVICE, [(email, T(2))]),
         [copy("b" * 16, [(e("Email", "two", created=T(1), modified=T(3), username="me"), T(3))])]),
        ("same_stamp_ties_break_by_content", "Equal stamps: the larger tiebreak (password first) wins on every platform.",
         [], None, [copy("b" * 16, [(e("Shop", "bbb"), T(4))]), copy("c" * 16, [(e("Shop", "ccc"), T(4))])]),
        ("names_that_differ_only_in_case_are_renamed",
         "Gmail here and gmail on a peer: gmail sorts after Gmail, so every device renames it to gmail (2), "
         "publishes that now and marks gmail deleted so the peer drops it instead of renaming again.",
         [e("Gmail", "mine", created=T(1), modified=T(1))], None,
         [copy("b" * 16, [(e("gmail", "theirs", created=T(2), modified=T(2)), T(2))])]),
        ("utf8_byte_order_not_utf16",
         "U+1F600 sorts after U+FF61 in UTF-8 bytes (and code points), before it in UTF-16 units.",
         [], None, [copy("b" * 16, [(e("Mail", "\uff61"), T(4))]), copy("c" * 16, [(e("Mail", "\U0001F600"), T(4))])]),
        ("extras_take_part_in_ties", "String and string-list extras are part of the tiebreak.",
         [], None,
         [copy("b" * 16, [(e("Bank", "same", totp="JBSWY3DPEHPK3PXP"), T(4))]),
          copy("c" * 16, [(e("Bank", "same", android_apps=["com.bank", "com.bank.lite"]), T(4))])]),
        ("a_deletion_beats_versions_that_are_not_newer", "A deletion at the same second as the version wins.",
         [], None, [copy("b" * 16, [(email, T(5))]), copy("c" * 16, [], {"Email": T(5)})]),
        ("a_newer_edit_beats_a_deletion", "An edit after the deletion brings the entry back, and the deletion is dropped.",
         [], None, [copy("b" * 16, [(e("Email", "back"), T(6))]), copy("c" * 16, [], {"Email": T(5)})]),
        ("last_used_is_the_latest_and_does_not_decide",
         "A copy (last_used) is not an edit: the peer's password edit wins, last_used is merged.",
         [e("Email", "one", modified=T(1), last_used=T(8))], copy(DEVICE, [(e("Email", "one", modified=T(1)), T(2))]),
         [copy("b" * 16, [(e("Email", "two", modified=T(3)), T(3))])]),
        ("first_sync_uses_modified_or_created", "Without a base, an entry's stamp is its modified (or created) time.",
         [e("Email", "old", created=T(1), modified=T(1)), e("Notes", "n", created=T(2))], None,
         [copy("b" * 16, [(e("Email", "newer", modified=T(4)), T(4))])]),
        ("old_deletions_are_dropped", "Deletions older than 180 days are forgotten.",
         [], copy(DEVICE, [], {"Gone": "2026-05-01T00:00:00Z", "Recent": T(1)}), []),
        ("history_is_capped_and_ordered", "Losing passwords newest first, then the winner's history, then the losers' histories; at most five.",
         [], None,
         [copy("b" * 16, [(e("Wiki", "win", history=history[:2]), T(7))]),
          copy("c" * 16, [(e("Wiki", "lose1", modified=T(5), history=history[2:]), T(5))]),
          copy("d" * 16, [(e("Wiki", "lose2", modified=T(6)), T(6))])]),
        ("a_clock_ahead_is_bounded",
         "A peer stamped a day ahead is read, and published, as now + 10 minutes, so edits made after "
         "that win again; its deletion is bounded the same way.",
         [], None,
         [copy("b" * 16, [(e("Email", "ahead"), "2026-12-02T09:00:00Z")], {"Gone": "2026-12-02T09:00:00Z"}),
          copy("c" * 16, [(e("Email", "before"), T(8))])]),
        ("a_local_edit_that_loses_is_a_conflict",
         "Edited here and, later, on a peer: the peer wins, the password from here moves to history, "
         "and the merge counts one conflict.",
         [e("Email", "mine", modified=T(1))], copy(DEVICE, [(e("Email", "one", modified=T(1)), T(2))]),
         [copy("b" * 16, [(e("Email", "theirs", modified=T(9, 5)), T(9, 5))])]),
        ("a_local_edit_deleted_later_is_a_conflict", "Edited here, deleted later on a peer: one conflict.",
         [e("Email", "mine", modified=T(1))], copy(DEVICE, [(e("Email", "one", modified=T(1)), T(2))]),
         [copy("b" * 16, [], {"Email": T(9, 5)})]),
        ("favorite_without_modified_change", "A favorite toggle is a change even though modified did not move.",
         [e("Email", "one", modified=T(1), favorite=True)], copy(DEVICE, [(e("Email", "one", modified=T(1)), T(2))]),
         [copy("b" * 16, [(e("Email", "one", modified=T(1)), T(2))])]),
        ("passkeys_from_both_devices_are_kept",
         "The peer's newer password edit wins, but the passkey created here is kept beside the peer's.",
         [e("Forum", "one", modified=T(1), passkeys=[pk("bG9jYWw", T(8))])],
         copy(DEVICE, [(e("Forum", "one", modified=T(1)), T(2))]),
         [copy("b" * 16, [(e("Forum", "two", modified=T(9, 1), passkeys=[pk("cGVlcg", T(3))]), T(9, 1))])]),
        ("a_passkey_deleted_on_a_peer_is_removed_here",
         "The peer deleted a passkey that is still here: the deletion record wins and travels on.",
         [e("Forum", "", modified=T(1), passkeys=[pk("YQ", T(1)), pk("Yg", T(1))])], None,
         [copy("b" * 16, [(e("Forum", "", modified=T(5), passkeys=[pk("Yg", T(1))],
                             passkeys_deleted=[{"credential_id": "YQ", "deleted_at": T(5)}]), T(5))])]),
        ("a_login_whose_passkeys_were_all_deleted_is_dropped",
         "Two devices each deleted one of the two passkeys of a login with no password: nothing is left, "
         "so the login is dropped on every device.",
         [e("Forum", "", modified=T(6), passkeys=[pk("Yg", T(1))],
            passkeys_deleted=[{"credential_id": "YQ", "deleted_at": T(6)}])], None,
         [copy("b" * 16, [(e("Forum", "", modified=T(5), passkeys=[pk("YQ", T(1))],
                             passkeys_deleted=[{"credential_id": "Yg", "deleted_at": T(5)}]), T(5))])]),
    ]
    out = [
        {"name": name, "note": note, "now": T(9), "device": DEVICE, "local": local, "base": base, "peers": peers}
        for name, note, local, base, peers in rows
    ]
    # Manage devices: removals go into this device's copy and spread; nothing is lost.
    bank = e("Bank", "old", created=T(1), modified=T(1))
    old_phone, new_phone = "c" * 16, "d" * 16
    forget_rows = [
        ("removed_device_is_merged_once_and_listed",
         "A device removed here (forget) is still merged this once, so its login is kept, and the removal "
         "goes into this device's copy.",
         [email], copy(DEVICE, [(email, T(2))]),
         [copy(old_phone, [(email, T(2)), (bank, T(3))], written=T(3))], {old_phone: T(8)}),
        ("removal_from_another_device_spreads",
         "A peer's copy lists a removed device: the removal is passed on in this device's copy.",
         [email], copy(DEVICE, [(email, T(2))]),
         [copy("b" * 16, [(email, T(2))], written=T(4), forgotten={old_phone: T(5)}),
          copy(old_phone, [(email, T(2)), (bank, T(3))], written=T(3))], None),
        ("a_removed_device_that_writes_again_comes_back",
         "A copy written after the removal brings the device back; the removal is still listed.",
         [email], copy(DEVICE, [(email, T(2))], forgotten={new_phone: T(5)}),
         [copy(new_phone, [(email, T(2)), (bank, T(6))], written=T(6))], None),
        ("this_device_is_never_removed",
         "A peer that lists this device as removed does not make it drop itself, and the entry is not passed on.",
         [email], copy(DEVICE, [(email, T(2))]),
         [copy("b" * 16, [(email, T(2))], written=T(4), forgotten={DEVICE: T(5)})], None),
    ]
    for name, note, local, base, peers, forget in forget_rows:
        case = {"name": name, "note": note, "now": T(9), "device": DEVICE, "local": local, "base": base, "peers": peers}
        if forget:
            case["forget"] = forget
        out.append(case)
    return out


def as_copy(data: dict) -> sync.DeviceCopy:
    return sync.decode_copy(json.dumps({"format": sync.SYNC_FORMAT, "version": sync.PASSKEY_SYNC_VERSION, **data}).encode())


def expected(case: dict) -> dict:
    result = sync.merge(
        [sync._from_json(entry) for entry in case["local"]],
        as_copy(case["base"]) if case["base"] else None,
        [as_copy(peer) for peer in case["peers"]],
        case["device"],
        case["now"],
        forget=case.get("forget"),
    )
    return {
        "items": [sync._to_json(item) for item in result.items],
        "stamps": {name: stamp for name, (_entry, stamp) in result.copy.entries.items()},
        "deleted": result.copy.deleted,
        "added": result.added,
        "updated": result.updated,
        "removed": result.removed,
        "conflicts": result.conflicts,
        "clamped": result.clamped,
        "forgotten": result.copy.forgotten,
    }


def main() -> int:
    rows = cases()
    for case in rows:
        case["expect"] = expected(case)
        print(case["name"], json.dumps(case["expect"], ensure_ascii=False))
    about = ("Folder sync merge cases shared by tests/test_folder_sync.py and FolderSyncTest.kt. "
             "Regenerate with tools/make_sync_vectors.py and review the expected values by hand.")
    OUT.write_text(json.dumps({"about": about, "cases": rows}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
