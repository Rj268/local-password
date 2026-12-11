"""Which website may use which passkey: the WebAuthn rp_id check. No I/O.

A passkey belongs to one site, its rp_id. A page may use it only when the rp_id
is the page's own host, or a parent domain of it that is not a public suffix:
accounts.example.co.uk may use example.co.uk but never co.uk, and one GitHub
Pages site can never use another's. Browsers make this check themselves; Local
Password makes it again before signing anything, because the request reaches
it from a browser extension or another app. The rules are the HTML standard's
"is a registrable domain suffix of or is equal to", with the Public Suffix List
in public_suffixes.txt (see tools/update_public_suffixes.py). Android has the
same rules in PasskeySites.kt, and passkey_site_vectors.json pins them for both.

Hosts are compared as lower-case ASCII, so internationalised names must already
be in their xn-- form, as browsers report them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PORT = re.compile(r"[0-9]{1,5}")


@dataclass(frozen=True)
class SuffixRules:
    """The Public Suffix List as three sets of rules."""

    plain: frozenset[str] = field(default_factory=frozenset)
    wildcard: frozenset[str] = field(default_factory=frozenset)
    exception: frozenset[str] = field(default_factory=frozenset)


def parse_rules(text: str) -> SuffixRules:
    """Rules from public_suffixes.txt: one per line, # comments, *. wildcards, ! exceptions."""
    plain: set[str] = set()
    wildcard: set[str] = set()
    exception: set[str] = set()
    for line in text.splitlines():
        rule = line.strip().lower()
        if not rule or rule.startswith("#"):
            continue
        if rule.startswith("!"):
            exception.add(rule[1:])
        elif rule.startswith("*."):
            wildcard.add(rule[2:])
        else:
            plain.add(rule)
    return SuffixRules(frozenset(plain), frozenset(wildcard), frozenset(exception))


def is_domain(host: str) -> bool:
    """A lower-case ASCII domain name, not an IP address."""
    if not host or len(host) > 253 or host.endswith("."):
        return False
    labels = host.split(".")
    if not all(_LABEL.fullmatch(label) for label in labels):
        return False
    return not labels[-1].isdigit()


def public_suffix(host: str, rules: SuffixRules) -> str:
    """The public suffix of a domain, by the Public Suffix List algorithm.

    An exception rule wins; otherwise the longest matching rule; otherwise the
    last label (the list's default rule "*").
    """
    labels = host.split(".")
    for start in range(len(labels)):
        if ".".join(labels[start:]) in rules.exception:
            return ".".join(labels[start + 1:])
    for start in range(len(labels)):
        candidate = ".".join(labels[start:])
        if candidate in rules.plain or (start + 1 < len(labels) and ".".join(labels[start + 1:]) in rules.wildcard):
            return candidate
    return labels[-1]


@dataclass(frozen=True)
class Origin:
    scheme: str
    host: str
    port: int | None


def parse_origin(origin: str) -> Origin | None:
    """scheme://host[:port] with nothing after it; None for anything else."""
    scheme, separator, rest = origin.partition("://")
    if not separator or scheme not in ("https", "http"):
        return None
    host, colon, port = rest.partition(":")
    if colon and not _PORT.fullmatch(port):
        return None
    if colon and not 0 < int(port) < 65536:
        return None
    if not is_domain(host):
        return None
    return Origin(scheme, host, int(port) if colon else None)


def is_secure(origin: Origin) -> bool:
    """https, or http on localhost for testing, as browsers allow."""
    return origin.scheme == "https" or origin.host == "localhost"


def rp_id_allowed(rp_id: str, origin: str, rules: SuffixRules) -> bool:
    """True when a page at origin may create or use passkeys for rp_id."""
    parsed = parse_origin(origin)
    if parsed is None or not is_secure(parsed) or not is_domain(rp_id):
        return False
    host = parsed.host
    if rp_id == host:
        return True
    if not host.endswith("." + rp_id):
        return False
    if public_suffix(rp_id, rules) == rp_id:
        return False
    host_suffix = public_suffix(host, rules)
    return not (host_suffix == rp_id or host_suffix.endswith("." + rp_id))


def default_rp_id(origin: str) -> str | None:
    """The rp_id a site gets when it names none: its own host."""
    parsed = parse_origin(origin)
    if parsed is None or not is_secure(parsed):
        return None
    return parsed.host
