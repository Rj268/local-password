#!/usr/bin/env python3
"""Regenerate android/vault/src/test/resources/wifi_sync_vectors.json from wifi_sync_protocol.

tests/test_wifi_sync_protocol.py, WifiSyncProtocolTest.kt and WifiSyncProtocolTests.swift
check these cases, so the three apps speak the same Sync over Wi-Fi protocol.

The "noise_reference" case is not generated: it is the Noise_NNpsk0_25519_AESGCM_SHA256
vector from the cacophony project's public test vectors
(https://github.com/haskell-cryptography/cacophony, vectors/cacophony.txt), kept so the
handshake is also checked against an implementation that is not ours.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import wifi_sync_protocol as w  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/wifi_sync_vectors.json"

NOISE_REFERENCE = {
    "source": "cacophony vectors/cacophony.txt, Noise_NNpsk0_25519_AESGCM_SHA256",
    "prologue": "4a6f686e2047616c74",
    "psk": "54686973206973206d7920417573747269616e20706572737065637469766521",
    "init_ephemeral": "893e28b9dc6ca8d611ab664754b8ceb7bac5117349a4439a6b0569da977c464a",
    "resp_ephemeral": "bbdb4cdbd309f1a1f2e1456967fe288cadd6f712d65dc7b7793d5e63da6b375b",
    "handshake_hash": "9f3b1f9afd7767767b5b9d1069844a6154fdbdcc36dfb3e31c0fffc5c973d530",
    "messages": [
        ["4c756477696720766f6e204d69736573",
         "ca35def5ae56cec33dc2036731ab14896bc4c75dbb07a61f879f8e3afa4c79447c37a89fc17813788d30df2d59501d6066f5f8aecc3406bbd9829f2d24a531b1"],
        ["4d757272617920526f746862617264",
         "95ebc60d2b1fa672c1f46a8aa265ef51bfe38e7ccb39ec5be34069f1448088432f29d79368ef9de4e1ae7a362fb05bf0ad668e026bf5714554497b3a720461"],
        ["462e20412e20486179656b", "7c01e898a6201f36aecee532e29cd0b7f8ffa29d3366ad0dce39a6"],
        ["4361726c204d656e676572", "a9ff535aace3db6a1da1a7fb00fe2de2622bb373abad9fb42c00e0"],
        ["4a65616e2d426170746973746520536179", "6cfc49a3e65472edc2d0152abe5ce950170a8a47c959f30bd48b5f0aacf29adbfd"],
        ["457567656e2042f6686d20766f6e2042617765726b",
         "9bc86e6d974ed21ba04604a94aa68de21677eb409ead070c0cd569b069ee19ba142aa4c1a9"],
    ],
}


def pattern(length: int) -> bytes:
    """Body bytes for the long records: byte i is i mod 251."""
    return bytes(index % 251 for index in range(length))


def held(device: str, written: str, mark: str) -> dict:
    return {"device": device * 16, "written": written, "sha256": hashlib.sha256(mark.encode()).hexdigest()}


def sessions() -> list[dict]:
    out = []
    for number in range(2):
        psk = hashlib.sha256(b"psk %d" % number).digest()
        init_e = hashlib.sha256(b"initiator %d" % number).digest()
        resp_e = hashlib.sha256(b"responder %d" % number).digest()
        initiator = w.Handshake(True, psk, ephemeral=init_e)
        responder = w.Handshake(False, psk, ephemeral=resp_e)
        message1 = initiator.write_message()
        responder.read_message(message1)
        message2 = responder.write_message()
        initiator.read_message(message2)
        sides = {"initiator": initiator.transport(), "responder": responder.transport()}
        records = []
        plan = [
            ("initiator", w.RECORD_INVENTORY, b'{"v":1,"copies":[]}', None),
            ("responder", w.RECORD_WANT, b'{"v":1,"want":[]}', None),
            ("initiator", w.RECORD_COPY, None, w.MAX_CHUNK - w.HEADER_BYTES),
            ("initiator", w.RECORD_COPY, None, w.MAX_CHUNK - w.HEADER_BYTES + 1),
            ("responder", w.RECORD_COPY, None, 150000),
            ("responder", w.RECORD_DONE, b"", None),
        ]
        for sender, kind, body, length in plan:
            data = body if body is not None else pattern(length or 0)
            frames = sides[sender].seal_record(kind, data)
            row: dict = {"from": sender, "kind": kind}
            if body is not None:
                row["body"] = body.hex()
                row["frames"] = frames.hex()
            else:
                row["pattern_length"] = length
                row["frames_length"] = len(frames)
                row["frames_sha256"] = hashlib.sha256(frames).hexdigest()
            records.append(row)
        out.append(
            {
                "psk": psk.hex(),
                "init_ephemeral": init_e.hex(),
                "resp_ephemeral": resp_e.hex(),
                "message1": message1.hex(),
                "message2": message2.hex(),
                "handshake_hash": initiator.handshake_hash.hex(),
                "records": records,
            }
        )
    return out


def main() -> None:
    vault_keys = [bytes(32), bytes(range(32)), hashlib.sha256(b"vault").digest()]
    prefixes = [b"", b"LPV2" + bytes(60), bytes(range(200))]
    sync_keys = [
        {"vault_key": key.hex(), "sealed_prefix": prefix.hex(), "sync_key": w.sync_key(key, prefix).hex()}
        for key, prefix in zip(vault_keys, prefixes)
    ]
    beacons = []
    for index, row in enumerate(sync_keys):
        nonce = hashlib.sha256(b"nonce %d" % index).digest()[:16]
        key = bytes.fromhex(row["sync_key"])
        beacons.append({"sync_key": row["sync_key"], "nonce": nonce.hex(), "tag": w.beacon_tag(key, nonce).hex()})

    t1, t2, t3 = "2026-12-01T10:00:00Z", "2026-12-01T11:00:00Z", "2026-12-01T12:00:00.250Z"
    wanted = [
        {"about": "a device this side lacks is wanted", "own": "a" * 16, "mine": [held("a", t1, "a1")],
         "theirs": [held("a", t1, "a1"), held("b", t1, "b1")], "want": ["b" * 16]},
        {"about": "a newer copy is wanted, an equal or older one is not", "own": "a" * 16,
         "mine": [held("b", t2, "b2"), held("c", t2, "c2"), held("d", t2, "d2")],
         "theirs": [held("b", t3, "b3"), held("c", t1, "c1"), held("d", t2, "d2")], "want": ["b" * 16]},
        {"about": "this device's own copy is never taken from another", "own": "a" * 16,
         "mine": [held("a", t1, "a1")], "theirs": [held("a", t3, "a3")], "want": []},
        {"about": "a later stamp with the same contents is not fetched again", "own": "a" * 16,
         "mine": [held("b", t1, "same")], "theirs": [held("b", t2, "same")], "want": []},
    ]
    good_inventory = {"v": 1, "copies": [held("b", t1, "b1"), held("c", t3, "c3")]}
    inventories = {
        "valid": [{"body": json.dumps(good_inventory), "copies": good_inventory["copies"]},
                  {"body": '{"v":1,"copies":[]}', "copies": []}],
        "invalid": [
            '{"v":2,"copies":[]}',
            '{"v":true,"copies":[]}',
            '{"copies":[]}',
            '{"v":1}',
            "[]",
            "not json",
            json.dumps({"v": 1, "copies": [held("b", t1, "x"), held("b", t2, "y")]}),
            json.dumps({"v": 1, "copies": [{**held("b", t1, "x"), "device": "BBBBBBBBBBBBBBBB"}]}),
            json.dumps({"v": 1, "copies": [{**held("b", t1, "x"), "device": "b" * 15}]}),
            json.dumps({"v": 1, "copies": [{**held("b", t1, "x"), "written": "yesterday"}]}),
            json.dumps({"v": 1, "copies": [{**held("b", t1, "x"), "sha256": "00"}]}),
            json.dumps({"v": 1, "copies": [{**held("b", t1, "x"), "written": 5}]}),
            json.dumps({"v": 1, "copies": [{**held("b", t1, "x"), "written": "2026-12-01T10:00:0\u0661Z"}]}),
        ],
    }
    offered = [held("b", t1, "b1"), held("c", t1, "c1")]
    wants = {
        "offered": offered,
        "valid": [{"body": '{"v":1,"want":["cccccccccccccccc","bbbbbbbbbbbbbbbb"]}',
                   "want": ["c" * 16, "b" * 16]},
                  {"body": '{"v":1,"want":[]}', "want": []}],
        "invalid": ['{"v":1,"want":["dddddddddddddddd"]}', '{"v":1,"want":["bbbbbbbbbbbbbbbb","bbbbbbbbbbbbbbbb"]}',
                    '{"v":1,"want":[5]}', '{"v":1,"want":"bbbbbbbbbbbbbbbb"}', '{"v":2,"want":[]}'],
    }
    data = {
        "about": "Sync over Wi-Fi protocol cases, generated by tools/make_wifi_sync_vectors.py. See docs/WIFI_SYNC.md.",
        "protocol_name": w.PROTOCOL_NAME.decode(),
        "prologue": w.PROLOGUE.hex(),
        "sync_key_info": w.SYNC_KEY_INFO.hex(),
        "max_chunk": w.MAX_CHUNK,
        "noise_reference": NOISE_REFERENCE,
        "sync_keys": sync_keys,
        "beacons": beacons,
        "sessions": sessions(),
        "wanted": wanted,
        "inventories": inventories,
        "wants": wants,
    }
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
