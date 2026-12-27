#!/usr/bin/env python3
"""Regenerate sync_vectors.json and sync_random_vectors.json from folder_sync.merge.

tests/test_folder_sync.py, FolderSyncTest.kt and FolderSyncTests.swift check both, so
the desktop, Android and iPhone merges agree. Review the printed results of the named
cases by hand before committing a change to their expected values. The random cases
only show that the three apps do the same.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import folder_sync as sync  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/sync_vectors.json"
RANDOM_OUT = OUT.with_name("sync_random_vectors.json")
RANDOM_CASES = 40
RARE = ("removed", "conflicts", "kept")
COUNTS = ("added", "updated", "clamped", *RARE)
DEVICE = "a" * 16


def T(hour: int, minute: int = 0, second: int = 0) -> str:
    return f"2026-12-01T{hour:02d}:{minute:02d}:{second:02d}Z"


def e(name: str, password: str, **fields) -> dict:
    return {"name": name, "password": password, **fields}


def pk(credential: str, created: str, **fields) -> dict:
    """A synthetic passkey; the key is placeholder text, not a real key."""
    return {"credential_id": credential, "rp_id": "forum.example", "algorithm": -7,
            "private_key": "c3ludGhldGljLWtleQ", "user_handle": "dXNlci0x", "created": created, **fields}


def was(password: str, replaced_at: str) -> dict:
    return {"password": password, "replaced_at": replaced_at}


def row(entry: dict, others: str, *, changed: str = "", ids=(), **fields: str) -> dict:
    """A login in a copy: the times of the fields that changed after ``others``, or that a device saw change."""
    data = {"changed": changed or max([others, *fields.values()]), "entry": entry, "others": others}
    if fields:
        data["fields"] = fields
    if ids:
        data["ids"] = list(ids)
    return data


def old(entry: dict, changed: str) -> dict:
    """A login in a copy from 1.39.0 or earlier, which has one time for all of it."""
    return {"changed": changed, "entry": entry}


def gone(name: str, created: str, when: str, others: str = "", *, ids=(), renamed: bool = False, **fields: str) -> dict:
    """A login removed, or renamed, on a device that had its version of these times."""
    data: dict = {"name": name, "deleted": when, "created": created}
    if renamed:
        data["renamed"] = True
    data["others"] = others
    if fields:
        data["fields"] = fields
    if ids:
        data["ids"] = list(ids)
    return data


def old_gone(name: str, when: str) -> dict:
    return {"name": name, "deleted": when}


def copy(device: str, entries=(), deleted=(), *, written: str = "", forgotten=None) -> dict:
    data = {"device": device * 16, "written": written or T(0), "entries": list(entries), "deleted": list(deleted)}
    if forgotten:
        data["forgotten"] = [{"device": other, "forgotten": when} for other, when in forgotten.items()]
    return data


def cases() -> list[dict]:
    email = e("Email", "one", created=T(1), modified=T(1))
    # How a login that was never edited stands in a copy.
    kept = row(email, T(1), password=T(1))
    two = e("Email", "two", created=T(1), modified=T(3), history=[was("one", T(3))])
    peer_two = row(two, T(1), password=T(3))
    account = "2026-12-01T01:00:00Z Email"
    code = "JBSWY3DPEHPK3PXP"
    history = [was(f"h{index}", T(0, index)) for index in range(4)]
    forum = e("Forum", "one", created=T(1), modified=T(1))
    rows = [
        # What changed here since the last sync.
        ("unchanged", "A login equal to the one in this device's last copy keeps its times, so nothing changes.",
         [email], copy("a", [kept]), []),
        ("a_note_gets_its_own_time", "Only the field that was edited here gets a new time.",
         [email | {"notes": "n", "modified": T(8)}], copy("a", [kept]), [copy("b", [kept])]),
        ("a_star_counts_as_a_change", "A favorite is dated now, because it does not move modified.",
         [email | {"favorite": True}], copy("a", [kept]), [copy("b", [kept])]),
        ("an_edit_is_later_than_what_it_replaces",
         "This clock is behind: an edit of a password that was set, elsewhere, after this device's now is dated "
         "a second later than that password.",
         [e("Email", "mine", created=T(1), modified=T(8), history=[was("one", T(8))])],
         copy("a", [row(email, T(1), password=T(9, 5))]), [copy("b", [row(email, T(1), password=T(9, 5))])]),
        ("using_a_login_is_not_an_edit", "Copying a password moves only last_used, which is the latest of both.",
         [email | {"last_used": T(8)}], copy("a", [kept]),
         [copy("b", [row(two | {"last_used": T(5)}, T(1), password=T(3))])]),
        # Changes on two devices.
        ("a_star_does_not_undo_a_password", "Starred here after the password was changed on another device: both stay.",
         [email | {"favorite": True}], copy("a", [kept]), [copy("b", [peer_two])]),
        ("a_password_does_not_undo_a_star", "The same, the other way around.",
         [two], copy("a", [kept]), [copy("b", [row(email | {"favorite": True}, T(1), password=T(1), favorite=T(8))])]),
        ("signing_in_with_a_passkey_does_not_undo_a_password",
         "A passkey sign-in here moves only the passkey's last_used.",
         [forum | {"passkeys": [pk("bG9jYWw", T(1), last_used=T(8))]}],
         copy("a", [row(forum | {"passkeys": [pk("bG9jYWw", T(1))]}, T(1), password=T(1))]),
         [copy("b", [row(forum | {"password": "two", "modified": T(3), "history": [was("one", T(3))],
                                  "passkeys": [pk("bG9jYWw", T(1))]}, T(1), password=T(3))])]),
        ("changes_to_different_fields_are_all_kept", "Three devices each changed something else.",
         [email | {"notes": "n", "modified": T(8)}], copy("a", [kept]),
         [copy("b", [row(email | {"username": "me", "modified": T(4)}, T(1), password=T(1), username=T(4))]),
          copy("c", [row(email | {"totp": code, "modified": T(5)}, T(1), password=T(1), totp=T(5))])]),
        ("the_newer_password_wins_and_the_other_is_in_the_history",
         "Edited here and, later, on another device: that password wins, and the merge counts one conflict.",
         [e("Email", "mine", created=T(1), modified=T(8), history=[was("one", T(8))])], copy("a", [kept]),
         [copy("b", [row(e("Email", "theirs", created=T(1), modified=T(8, 30), history=[was("one", T(8, 30))]), T(1),
                         password=T(8, 30))])]),
        ("a_cleared_field_stays_cleared", "Notes cleared here are cleared everywhere, not brought back.",
         [email | {"modified": T(8)}], copy("a", [row(email | {"notes": "n"}, T(1), password=T(1))]),
         [copy("b", [row(email | {"notes": "n"}, T(1), password=T(1))])]),
        ("the_same_time_goes_by_the_value", "At the same second the larger value wins, on every device.",
         [], None, [copy("b", [row(e("Shop", "bbb"), T(4), password=T(4))]),
                    copy("c", [row(e("Shop", "ccc"), T(4), password=T(4))])]),
        ("utf8_byte_order_not_utf16",
         "U+1F600 sorts after U+FF61 in UTF-8 bytes (and code points), before it in UTF-16 units.",
         [], None, [copy("b", [row(e("Mail", "\uff61"), T(4), password=T(4))]),
                    copy("c", [row(e("Mail", "\U0001F600"), T(4), password=T(4))])]),
        ("history_is_capped_and_ordered", "Every earlier password, the latest replaced first; at most five.",
         [], None,
         [copy("b", [row(e("Wiki", "win", created=T(0), history=history[:2]), T(7), password=T(7))]),
          copy("c", [row(e("Wiki", "lose1", created=T(0), modified=T(5), history=history[2:]), T(5), password=T(5))]),
          copy("d", [row(e("Wiki", "lose2", created=T(0), modified=T(6)), T(6), password=T(6))])]),
        ("a_login_keeps_a_way_to_sign_in",
         "One device cleared the password because there was a code, another removed the code: the password stays.",
         [], None,
         [copy("b", [row(e("Forum", "", created=T(1), modified=T(5), totp=code, history=[was("one", T(5))]), T(1),
                         password=T(5))]),
          copy("c", [row(e("Forum", "one", created=T(1), modified=T(4)), T(1), password=T(1), totp=T(4))])]),
        # Two devices that sync for the first time.
        ("first_sync_uses_modified_or_created", "Without a last copy a login's times come from the login itself.",
         [email, e("Notes", "n", created=T(2))], None, [copy("b", [row(two, T(3), password=T(3))])]),
        ("a_first_sync_keeps_what_only_one_copy_has",
         "The newer copy has no code and no username. That does not say they were removed, so they stay.",
         [email | {"totp": code, "username": "me"}], None, [copy("b", [row(two, T(3), password=T(3))])]),
        # Passkeys.
        ("passkeys_from_both_devices_are_kept", "The newer password wins, and the passkey made here stays beside the other.",
         [forum | {"passkeys": [pk("bG9jYWw", T(8))]}], copy("a", [row(forum, T(1), password=T(1))]),
         [copy("b", [row(forum | {"password": "two", "modified": T(8, 30), "history": [was("one", T(8, 30))],
                                  "passkeys": [pk("cGVlcg", T(3))]}, T(1), password=T(8, 30), passkeys=T(3))])]),
        ("a_passkey_deleted_on_a_peer_is_removed_here", "The deletion record wins over a copy that still has the passkey.",
         [e("Forum", "", created=T(1), modified=T(1), passkeys=[pk("YQ", T(1)), pk("Yg", T(1))])], None,
         [copy("b", [row(e("Forum", "", created=T(1), modified=T(5), passkeys=[pk("Yg", T(1))],
                           passkeys_deleted=[{"credential_id": "YQ", "deleted_at": T(5)}]), T(1), passkeys=T(5))])]),
        ("a_login_whose_passkeys_were_all_deleted_is_dropped",
         "Two devices each deleted one of the two passkeys of a login with no password: nothing is left.",
         [e("Forum", "", created=T(1), modified=T(6), passkeys=[pk("Yg", T(1))],
            passkeys_deleted=[{"credential_id": "YQ", "deleted_at": T(6)}])], None,
         [copy("b", [row(e("Forum", "", created=T(1), modified=T(5), passkeys=[pk("YQ", T(1))],
                           passkeys_deleted=[{"credential_id": "Yg", "deleted_at": T(5)}]), T(1), passkeys=T(5))])]),
        # Removals.
        ("a_login_removed_here_is_removed", "A login gone since the last copy is removed everywhere.",
         [], copy("a", [kept]), [copy("b", [kept])]),
        ("a_login_removed_elsewhere_is_removed_here", "The removing device had this version, so the login goes.",
         [email], copy("a", [kept]), [copy("b", [], [gone("Email", T(1), T(5), T(1), password=T(1))])]),
        ("a_removal_does_not_take_an_unseen_password_along",
         "The password was changed here before another device, which had only the old one, removed the login: it is kept.",
         [two], copy("a", [peer_two]), [copy("b", [], [gone("Email", T(1), T(5), T(1), password=T(1))])]),
        ("a_removal_takes_an_unseen_star_along", "The same with a favorite: the later removal wins, and it is one conflict.",
         [email | {"favorite": True}], copy("a", [kept]),
         [copy("b", [], [gone("Email", T(1), T(9, 5), T(1), password=T(1))])]),
        ("a_change_after_a_removal_keeps_the_login", "Notes added after another device removed the login keep it.",
         [email | {"notes": "n", "modified": T(8)}], copy("a", [kept]),
         [copy("b", [], [gone("Email", T(1), T(5), T(1), password=T(1))])]),
        ("undo_after_a_sync_keeps_the_login",
         "Removed here, synced, then put back with Undo: it stays, although nothing about it changed.",
         [email], copy("a", [], [gone("Email", T(1), T(8), T(1), password=T(1))]),
         [copy("b", [], [gone("Email", T(1), T(8), T(1), password=T(1))])]),
        ("a_new_login_with_the_name_of_a_removed_one_stays",
         "Made here at another time, so the removal is not about it.",
         [e("Email", "new", created=T(4), modified=T(4))], copy("a"),
         [copy("b", [], [gone("Email", T(1), T(5), T(1), password=T(1))])]),
        ("old_removals_are_dropped", "Removals older than 180 days are forgotten.",
         [], copy("a", [], [gone("Gone", "2026-04-01T00:00:00Z", "2026-05-01T00:00:00Z"),
                            gone("Recent", T(0), T(1), T(0), password=T(0))]), []),
        # Names.
        ("a_renamed_login_gets_the_new_password", "Renamed here while its password was changed elsewhere: one login.",
         [email | {"name": "Mail", "modified": T(8)}], copy("a", [kept]), [copy("b", [peer_two])]),
        ("a_rename_elsewhere_keeps_the_password_from_here", "The same, the other way around.",
         [two], copy("a", [kept]),
         [copy("b", [row(email | {"name": "Mail", "modified": T(8)}, T(1), password=T(1), name=T(8), ids=[account])],
               [gone("Email", T(1), T(8), renamed=True)])]),
        ("the_newer_name_wins", "Renamed on two devices.",
         [email | {"name": "Mail", "modified": T(8)}], copy("a", [kept]),
         [copy("b", [row(email | {"name": "Post", "modified": T(8, 30)}, T(1), password=T(1), name=T(8, 30), ids=[account])],
               [gone("Email", T(1), T(8, 30), renamed=True)])]),
        ("a_login_renamed_and_removed_is_gone", "Another device removed the login under the name it had there.",
         [email | {"name": "Mail", "modified": T(4)}],
         copy("a", [row(email | {"name": "Mail", "modified": T(4)}, T(1), password=T(1), name=T(4), ids=[account])],
              [gone("Email", T(1), T(4), renamed=True)]),
         [copy("b", [], [gone("Email", T(1), T(5), T(1), password=T(1))])]),
        ("two_accounts_with_one_name_are_both_kept",
         "Two devices each saved another account as Shop: the older one keeps the name.",
         [e("Shop", "mine", username="ann", created=T(2), modified=T(2))], None,
         [copy("b", [row(e("Shop", "theirs", username="bob", created=T(3), modified=T(3)), T(3), password=T(3))])]),
        ("one_account_saved_on_two_devices_becomes_one_login",
         "The same name and username: the later password is the login's, the other one goes to the history.",
         [e("Shop", "mine", username="ann", created=T(2), modified=T(2))], None,
         [copy("b", [row(e("Shop", "theirs", username="Ann", created=T(3), modified=T(3)), T(3), password=T(3))])]),
        ("names_that_differ_only_in_case_are_renamed",
         "Gmail here and gmail on another device: gmail sorts after Gmail, so every device renames that one.",
         [e("Gmail", "mine", created=T(1), modified=T(1))], None,
         [copy("b", [row(e("gmail", "theirs", created=T(2), modified=T(2)), T(2), password=T(2))])]),
        ("an_older_copy_beside_its_renamed_login_stays",
         "The login was renamed, and a copy of it from before that was imported: they are two logins.",
         [email | {"name": "Mail", "modified": T(4)}, email],
         copy("a", [row(email | {"name": "Mail", "modified": T(4)}, T(1), password=T(1), name=T(4), ids=[account])],
              [gone("Email", T(1), T(4), renamed=True)]), []),
        ("a_shared_id_joins_logins", "Two devices had saved the account separately; a third has both of their ids.",
         [], None,
         [copy("b", [row(email, T(1), password=T(1))]),
          copy("c", [row(e("Email", "one", created=T(2), modified=T(2)), T(2), password=T(2))]),
          copy("d", [row(two, T(2), password=T(3), ids=[account, "2026-12-01T02:00:00Z Email"])])]),
        # Copies from 1.39.0 and earlier.
        ("this_devices_last_copy_is_from_an_older_version", "The first sync after an update: nothing changed.",
         [two], copy("a", [old(two, T(3))]), [copy("b", [old(two, T(3))])]),
        ("a_star_in_an_older_version_does_not_undo_a_password",
         "The other device starred the login without having the new password. Its row says 08:00 for everything, "
         "but its history tells that its password is from 01:00.",
         [two], copy("a", [peer_two]), [copy("b", [old(email | {"favorite": True}, T(8))])]),
        ("a_password_from_an_older_version_wins", "Changed in 1.39.0 after the one here.",
         [two], copy("a", [peer_two]),
         [copy("b", [old(e("Email", "three", created=T(1), modified=T(8), history=[was("one", T(8))]), T(8))])]),
        ("a_password_an_older_version_brought_back_loses",
         "1.39.0 merged two copies whole and dates the password that lost like the login that won, after its last "
         "edit. So its password may be old, and it loses to one that is known to have replaced it.",
         [two], copy("a", [peer_two]),
         [copy("b", [old(email | {"favorite": True, "history": [was("two", T(8))]}, T(8))])]),
        ("a_rename_in_an_older_version", "1.39.0 removes the old name and adds the new one.",
         [two], copy("a", [peer_two]),
         [copy("b", [old(email | {"name": "Mail", "modified": T(8)}, T(8))], [old_gone("Email", T(8))])]),
        ("a_removal_in_an_older_version", "It has only the name, and wins when it is later than every change.",
         [two], copy("a", [peer_two]), [copy("b", [], [old_gone("Email", T(8))])]),
        ("a_removal_in_an_older_version_and_a_new_password_here",
         "The password was changed here since the last sync, so no other device has seen it: the login is kept.",
         [e("Email", "two", created=T(1), modified=T(7), history=[was("one", T(7))])], copy("a", [kept]),
         [copy("b", [], [old_gone("Email", T(8))])]),
        ("a_removal_in_an_older_version_and_a_first_sync",
         "This device never synced, so nobody knows whether its password was seen: the times decide.",
         [two], None, [copy("b", [], [old_gone("Email", T(8))])]),
        ("an_older_version_passes_a_removal_on", "It drops the details at the same time; the ones from here stay.",
         [], copy("a", [], [gone("Email", T(1), T(5), T(1), password=T(1))]), [copy("b", [], [old_gone("Email", T(5))])]),
        ("a_merged_login_is_later_than_its_older_versions",
         "1.39.0 takes the login with the latest time whole, so one that combines both is dated a second later.",
         [], None, [copy("b", [old(email | {"favorite": True}, T(8))]), copy("c", [peer_two])]),
        # Clocks.
        ("a_clock_ahead_is_bounded",
         "Times a day ahead are read, and published, as now + 10 minutes, so edits made after that win again.",
         [], None,
         [copy("b", [row(e("Email", "ahead", created=T(1)), T(1), password="2026-12-02T09:00:00Z")],
               [gone("Gone", T(1), "2026-12-02T09:00:00Z", T(1), password=T(1))]),
          copy("c", [row(e("Email", "before", created=T(1)), T(1), password=T(8))])]),
    ]
    out: list[dict] = [
        {"name": name, "note": note, "now": T(9), "device": DEVICE, "local": local, "base": base, "peers": peers}
        for name, note, local, base, peers in rows
    ]
    # Manage devices: removals go into this device's copy and spread; nothing is lost.
    bank = row(e("Bank", "old", created=T(3), modified=T(3)), T(3), password=T(3))
    late_bank = row(e("Bank", "old", created=T(6), modified=T(6)), T(6), password=T(6))
    old_phone, new_phone = "c" * 16, "d" * 16
    forget_rows = [
        ("removed_device_is_merged_once_and_listed",
         "A device removed here (forget) is still merged this once, so its login is kept, and the removal "
         "goes into this device's copy.",
         [email], copy("a", [kept]), [copy("c", [kept, bank], written=T(3))], {old_phone: T(8)}),
        ("removal_from_another_device_spreads",
         "A peer's copy lists a removed device: the removal is passed on in this device's copy.",
         [email], copy("a", [kept]),
         [copy("b", [kept], written=T(4), forgotten={old_phone: T(5)}), copy("c", [kept, bank], written=T(3))], None),
        ("a_removed_device_that_writes_again_comes_back",
         "A copy written after the removal brings the device back; the removal is still listed.",
         [email], copy("a", [kept], forgotten={new_phone: T(5)}), [copy("d", [kept, late_bank], written=T(6))], None),
        ("this_device_is_never_removed",
         "A peer that lists this device as removed does not make it drop itself, and the entry is not passed on.",
         [email], copy("a", [kept]), [copy("b", [kept], written=T(4), forgotten={DEVICE: T(5)})], None),
    ]
    for name, note, local, base, peers, forget in forget_rows:
        case = {"name": name, "note": note, "now": T(9), "device": DEVICE, "local": local, "base": base, "peers": peers}
        if forget:
            case["forget"] = forget
        out.append(case)
    return out


class _Device:
    """A device in the random cases. One that is ``dated`` writes its copy like 1.39.0."""

    def __init__(self, letter: str, dated: bool):
        self.device, self.dated = letter * 16, dated
        self.items: dict[str, dict] = {}
        self.base: dict | None = None
        self.removed: list[dict] = []

    def edit(self, rng: random.Random, now: str, step: int) -> None:
        names = ["Mail", "mail", "Shop"]
        name, action = rng.choice(names), rng.random()
        entry = self.items.get(name)
        if entry is None:
            if self.removed and action < 0.4:
                entry = self.removed.pop()
                self.items.setdefault(entry["name"], entry)
                return
            self.items[name] = e(name, f"p{step}", username=rng.choice(["ann", "bob", ""]), created=now, modified=now)
        elif action < 0.3:
            past = [was(entry["password"], now), *entry.get("history", [])]
            self.items[name] = entry | {"password": f"p{step}", "modified": now, "history": past[:5]}
        elif action < 0.4:
            self.items[name] = entry | {"notes": rng.choice(["", f"n{step}"]), "modified": now}
        elif action < 0.5:
            self.items[name] = entry | {"totp": rng.choice(["", "JBSWY3DPEHPK3PXP"]), "modified": now}
        elif action < 0.6:
            key = {"credential_id": f"k{step}", "rp_id": "a.b", "algorithm": -7, "private_key": "eA", "created": now}
            self.items[name] = entry | {"passkeys": [*entry.get("passkeys", []), key][-2:], "modified": now}
        elif action < 0.7:
            self.items[name] = entry | {"favorite": not entry.get("favorite", False)}
        elif action < 0.75:
            self.items[name] = entry | {"last_used": now}
        elif action < 0.88:
            self.removed.append(self.items.pop(name))
        else:
            fresh = rng.choice([other for other in names if other != name])
            if fresh not in self.items:
                self.items = {fresh if key == name else key: value for key, value in self.items.items()}
                self.items[fresh] = entry | {"name": fresh, "modified": now}


def random_cases(count: int = RANDOM_CASES, seed: int = 20261201) -> list[dict]:
    """Merges on three devices that edit, rename, remove and put back logins at random: the busiest one of each run."""
    rng = random.Random(seed)
    out: list[dict] = []
    while len(out) < count:
        devices = [_Device("a", False), _Device("b", rng.random() < 0.3), _Device("c", rng.random() < 0.3)]
        published: dict[str, dict] = {}
        busiest: tuple[int, dict] = (0, {})
        clock = 0
        for step in range(rng.randint(8, 24)):
            clock += rng.choice((1, 30, 400))
            now, device = T(1 + clock // 3600, clock // 60 % 60, clock % 60), rng.choice(devices)
            if rng.random() < 0.6:
                device.edit(rng, now, step)
                continue
            peers = [data for other, data in sorted(published.items()) if other != device.device]
            local = [json.loads(json.dumps(sync._to_json(sync._from_json(entry)))) for entry in device.items.values()]
            case = {"now": now, "device": device.device, "local": local, "base": device.base, "peers": peers}
            result = expected(case)
            device.items = {one["entry"]["name"]: one["entry"] for one in result["entries"]}
            data = {"device": device.device, "written": now, "entries": result["entries"], "deleted": result["deleted"]}
            if device.dated:
                data["entries"] = [old(one["entry"], one["changed"]) for one in data["entries"]]
                latest: dict[str, str] = {}
                for one in data["deleted"]:
                    latest[one["name"]] = max(latest.get(one["name"], ""), one["deleted"])
                data["deleted"] = [old_gone(name, when) for name, when in latest.items() if name not in device.items]
            published[device.device], device.base = data, data
            # Most merges add or update something; the others are what the apps could disagree on.
            events = sum(result[count] > 0 for count in COUNTS) + 2 * sum(result[count] > 0 for count in RARE)
            if len(peers) == 2 and events >= busiest[0]:
                busiest = events, case
        if busiest[0] > 2:
            out.append({"name": f"random_{len(out)}", **busiest[1]})
    return out


def as_copy(data: dict) -> sync.DeviceCopy:
    return sync.decode_copy(json.dumps({"format": sync.SYNC_FORMAT, "version": sync.CODE_SYNC_VERSION, **data}).encode())


def expected(case: dict) -> dict:
    """What the merge writes and counts. The list it returns is the ``entry`` of each row."""
    result = sync.merge(
        [sync._from_json(entry) for entry in case["local"]],
        as_copy(case["base"]) if case["base"] else None,
        [as_copy(peer) for peer in case["peers"]],
        case["device"],
        case["now"],
        forget=case.get("forget"),
    )
    written = json.loads(sync.encode_copy(result.copy))
    return {"entries": written["entries"], "deleted": written["deleted"], "forgotten": result.copy.forgotten,
            **{count: getattr(result, count) for count in COUNTS}}


def main() -> int:
    named, chance = cases(), random_cases()
    for case in [*named, *chance]:
        case["expect"] = expected(case)
    for case in named:
        print(case["name"], json.dumps(case["expect"], ensure_ascii=False))
    about = ("Folder sync merge cases shared by tests/test_folder_sync.py, FolderSyncTest.kt and FolderSyncTests.swift. "
             "Regenerate with tools/make_sync_vectors.py")
    OUT.write_text(json.dumps({"about": f"{about} and review the expected values by hand.", "cases": named},
                              indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ",\n".join(json.dumps(case, ensure_ascii=False, separators=(",", ":")) for case in chance)
    RANDOM_OUT.write_text(f'{{"about": {json.dumps(about + ".")},\n"cases": [\n{lines}\n]}}\n', encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
