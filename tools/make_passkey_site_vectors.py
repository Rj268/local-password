#!/usr/bin/env python3
"""Regenerate android/vault/src/test/resources/passkey_site_vectors.json.

tests/test_passkey_sites.py and PasskeySitesTest.kt both check these cases
against the real public_suffixes.txt, so the computer and Android agree on which
website may use which passkey. Every expected answer is written here by hand;
the script refuses to write the file if passkey_sites.py disagrees with one.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import passkey_sites  # noqa: E402

OUT = ROOT / "android/vault/src/test/resources/passkey_site_vectors.json"

PUBLIC_SUFFIXES = [
    ("example.com", "com", "an ordinary .com name"),
    ("a.b.example.co.uk", "co.uk", "a two-label suffix"),
    ("alice.github.io", "github.io", "a suffix from the private part of the list"),
    ("bar.ck", "bar.ck", "a wildcard rule: *.ck"),
    ("a.bar.ck", "bar.ck", "under a wildcard"),
    ("www.ck", "ck", "an exception rule: !www.ck"),
    ("a.www.ck", "ck", "under an exception"),
    ("city.kawasaki.jp", "kawasaki.jp", "an exception under a wildcard"),
    ("x.y.kawasaki.jp", "y.kawasaki.jp", "the wildcard beside it"),
    ("shop.xn--55qx5d.cn", "xn--55qx5d.cn", "an internationalised rule in xn-- form"),
    ("a.b.unknowntld", "unknowntld", "an unknown ending: the default rule"),
    ("localhost", "localhost", "a single label"),
]

ALLOWED = [
    ("https://example.com", "example.com", True, "the page's own host"),
    ("https://login.example.com", "example.com", True, "a parent domain"),
    ("https://login.example.com:8443", "example.com", True, "a port does not matter"),
    ("https://example.com", "login.example.com", False, "a child domain"),
    ("https://example.com", "com", False, "a top-level domain"),
    ("https://accounts.example.co.uk", "example.co.uk", True, "a parent under a two-label suffix"),
    ("https://accounts.example.co.uk", "co.uk", False, "a two-label public suffix"),
    ("https://alice.github.io", "alice.github.io", True, "a GitHub Pages site's own host"),
    ("https://alice.github.io", "github.io", False, "a private public suffix"),
    ("https://bob.github.io", "alice.github.io", False, "another GitHub Pages site"),
    ("https://evil-example.com", "example.com", False, "not at a dot"),
    ("https://example.com.evil.com", "example.com", False, "a lookalike in front of another domain"),
    ("https://a.bar.ck", "bar.ck", False, "a public suffix by wildcard"),
    ("https://a.www.ck", "www.ck", True, "not a public suffix because of an exception"),
    ("https://shop.city.kawasaki.jp", "city.kawasaki.jp", True, "an exception under a wildcard"),
    ("https://a.b.unknowntld", "b.unknowntld", True, "an unknown ending"),
    ("https://a.b.unknowntld", "unknowntld", False, "an unknown ending itself"),
    ("https://xn--bcher-kva.example", "xn--bcher-kva.example", True, "an internationalised host in xn-- form"),
    ("http://example.com", "example.com", False, "plain http"),
    ("http://localhost:3000", "localhost", True, "http on localhost, for testing"),
    ("https://localhost", "localhost", True, "https on localhost"),
    ("http://login.localhost", "localhost", False, "http on another host"),
    ("https://127.0.0.1", "127.0.0.1", False, "an IP address"),
    ("https://[::1]", "::1", False, "an IPv6 address"),
    ("https://Example.com", "example.com", False, "an origin not in lower case"),
    ("https://example.com", "Example.com", False, "an rp_id not in lower case"),
    ("https://example.com/", "example.com", False, "an origin with a path"),
    ("https://user@example.com", "example.com", False, "an origin with a user name"),
    ("https://example.com.", "example.com", False, "a trailing dot"),
    ("https://example.com:0", "example.com", False, "port 0"),
    ("https://example.com:99999", "example.com", False, "a port that does not exist"),
    ("https://example.com:", "example.com", False, "an empty port"),
    ("ftp://example.com", "example.com", False, "another scheme"),
    ("example.com", "example.com", False, "no scheme"),
    ("https://example.com", "", False, "an empty rp_id"),
    ("https://bücher.example", "bücher.example", False, "an internationalised name not in xn-- form"),
    ("android:apk-key-hash:abc", "example.com", False, "an app, not a website"),
]

DEFAULT_RP_IDS = [
    ("https://login.example.com:8443", "login.example.com"),
    ("http://localhost:3000", "localhost"),
    ("http://example.com", None),
    ("https://127.0.0.1", None),
]


def main() -> int:
    rules = passkey_sites.parse_rules((ROOT / "public_suffixes.txt").read_text(encoding="utf-8"))
    wrong = []
    for host, suffix, note in PUBLIC_SUFFIXES:
        if passkey_sites.public_suffix(host, rules) != suffix:
            wrong.append(f"public suffix of {host}: {passkey_sites.public_suffix(host, rules)}, expected {suffix} ({note})")
    for origin, rp_id, allowed, note in ALLOWED:
        if passkey_sites.rp_id_allowed(rp_id, origin, rules) != allowed:
            wrong.append(f"{origin} with {rp_id!r}: expected {allowed} ({note})")
    for origin, expected in DEFAULT_RP_IDS:
        if passkey_sites.default_rp_id(origin) != expected:
            wrong.append(f"default rp_id of {origin}: expected {expected}")
    if wrong:
        print("\n".join(wrong), file=sys.stderr)
        return 1
    vectors = {
        "public_suffix": [{"host": host, "suffix": suffix, "note": note} for host, suffix, note in PUBLIC_SUFFIXES],
        "allowed": [{"origin": origin, "rp_id": rp_id, "allowed": allowed, "note": note}
                    for origin, rp_id, allowed, note in ALLOWED],
        "default_rp_id": [{"origin": origin, "rp_id": rp_id} for origin, rp_id in DEFAULT_RP_IDS],
    }
    OUT.write_text(json.dumps(vectors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(PUBLIC_SUFFIXES)} suffixes, {len(ALLOWED)} site checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
