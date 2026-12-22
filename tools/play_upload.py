#!/usr/bin/env python3
"""Upload a signed app bundle to a Google Play testing track.

    play_upload.py v1.32.0 app-release.aab [--track alpha]

Signs in with the service account key in PLAY_SERVICE_ACCOUNT_JSON, uploads
the bundle unless Play already has that version code, and puts it on the
track with the release notes from android/fastlane/metadata/android/*/
changelogs/VERSION_CODE.txt. If the track already has that version code it
changes nothing. It refuses the production track: promoting a release stays a
step in Play Console.

Needs ``git`` and the ``cryptography`` package.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from collections.abc import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from draft_release import ReleaseError, tag_versions, version_of  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "app.localpassword"
API = f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/{PACKAGE}"
UPLOAD_API = f"https://androidpublisher.googleapis.com/upload/androidpublisher/v3/applications/{PACKAGE}"
SCOPE = "https://www.googleapis.com/auth/androidpublisher"
CHANGELOGS = ROOT / "android/fastlane/metadata/android"
REFUSED_TRACKS = ("production",)
NOT_SENT_FOR_REVIEW = "changesNotSentForReview"

Http = Callable[[str, str, dict, "bytes | None"], "tuple[int, bytes]"]


class PlayError(Exception):
    pass


def request(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=600) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def service_account(text: str | None) -> dict:
    if not text:
        raise PlayError("Add the PLAY_SERVICE_ACCOUNT_JSON secret to the android-release environment.")
    try:
        key = json.loads(text)
    except ValueError:
        key = None
    if not isinstance(key, dict) or key.get("type") != "service_account" or not all(
        key.get(field) for field in ("client_email", "private_key", "token_uri")
    ):
        raise PlayError("PLAY_SERVICE_ACCOUNT_JSON is not a Google service account JSON key.")
    return key


def assertion(key: dict, now: int) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    header = {"alg": "RS256", "typ": "JWT", "kid": key.get("private_key_id", "")}
    claims = {"iss": key["client_email"], "scope": SCOPE, "aud": key["token_uri"], "iat": now, "exp": now + 3600}
    signing_input = f"{b64url(json.dumps(header).encode())}.{b64url(json.dumps(claims).encode())}".encode()
    private_key = serialization.load_pem_private_key(key["private_key"].encode(), password=None)
    if not isinstance(private_key, rsa.RSAPrivateKey):
        raise PlayError("PLAY_SERVICE_ACCOUNT_JSON does not hold an RSA private key.")
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input.decode()}.{b64url(signature)}"


def access_token(key: dict, http: Http, now: int) -> str:
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": assertion(key, now),
    }).encode()
    status, data = http("POST", key["token_uri"], {"Content-Type": "application/x-www-form-urlencoded"}, body)
    reply = parse(data)
    if status != 200 or "access_token" not in reply:
        reason = reply.get("error_description") or reply.get("error") or f"HTTP {status}"
        raise PlayError(f"Google refused the service account sign-in: {reason}.")
    return reply["access_token"]


def parse(data: bytes) -> dict:
    try:
        reply = json.loads(data or b"{}")
    except ValueError:
        return {}
    return reply if isinstance(reply, dict) else {}


class Play:
    def __init__(self, token: str, http: Http) -> None:
        self.token = token
        self.http = http

    def call(self, method: str, url: str, payload: dict | None = None, upload: bytes | None = None,
             content_type: str = "application/octet-stream") -> dict:
        headers = {"Authorization": f"Bearer {self.token}"}
        body = None
        if upload is not None:
            headers["Content-Type"] = content_type
            body = upload
        elif payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        status, data = self.http(method, url, headers, body)
        reply = parse(data)
        if not 200 <= status < 300:
            message = reply.get("error", {}).get("message") if isinstance(reply.get("error"), dict) else None
            where = url.split(f"/applications/{PACKAGE}", 1)[-1] or "/"
            raise PlayError(f"{method} {where} failed (HTTP {status}): {message or 'no details'}")
        return reply


def release_notes(version_code: int, root: Path = CHANGELOGS) -> list[dict]:
    notes = [
        {"language": path.parent.parent.name, "text": path.read_text(encoding="utf-8").strip()}
        for path in sorted(root.glob(f"*/changelogs/{version_code}.txt"))
    ]
    if not any(note["language"] == "en-US" for note in notes):
        raise PlayError(f"Add android/fastlane/metadata/android/en-US/changelogs/{version_code}.txt first.")
    return notes


def upload(tag: str, aab: Path, track: str, key: dict, http: Http = request, git=None, now=time.time) -> str:
    version = version_of(tag)
    if track in REFUSED_TRACKS:
        raise PlayError("Releases reach production only from Play Console, after the closed test.")
    if not aab.is_file():
        raise PlayError(f"{aab} does not exist.")
    _, version_code = tag_versions(tag) if git is None else tag_versions(tag, git)
    notes = release_notes(version_code)
    play = Play(access_token(key, http, int(now())), http)
    edit = play.call("POST", f"{API}/edits", {})["id"]
    try:
        tracks = play.call("GET", f"{API}/edits/{edit}/tracks").get("tracks", [])
        current = next((t for t in tracks if t.get("track") == track), None)
        if current is None:
            names = ", ".join(t.get("track", "?") for t in tracks) or "none"
            raise PlayError(f"Play has no track {track!r}. Its tracks are: {names}.")
        if any(str(version_code) in r.get("versionCodes", []) for r in current.get("releases", [])):
            play.call("DELETE", f"{API}/edits/{edit}")
            return f"The {track} track already has version code {version_code}; nothing changed."
        bundles = play.call("GET", f"{API}/edits/{edit}/bundles").get("bundles", [])
        if not any(b.get("versionCode") == version_code for b in bundles):
            uploaded = play.call("POST", f"{UPLOAD_API}/edits/{edit}/bundles?uploadType=media", upload=aab.read_bytes())
            if uploaded.get("versionCode") != version_code:
                raise PlayError(f"The bundle has version code {uploaded.get('versionCode')}, not {version_code}.")
        play.call("PUT", f"{API}/edits/{edit}/tracks/{track}", {
            "track": track,
            "releases": [{"name": version, "versionCodes": [str(version_code)], "status": "completed", "releaseNotes": notes}],
        })
        try:
            play.call("POST", f"{API}/edits/{edit}:commit")
        except PlayError as exc:
            if NOT_SENT_FOR_REVIEW not in str(exc):
                raise
            play.call("POST", f"{API}/edits/{edit}:commit?{NOT_SENT_FOR_REVIEW}=true")
            return (f"Put {version} ({version_code}) on the {track} track, but Play did not send it for review. "
                    "Open Publishing overview in Play Console and press Send for review.")
    except Exception:
        try:
            play.call("DELETE", f"{API}/edits/{edit}")
        except PlayError:
            pass
        raise
    return f"Put {version} ({version_code}) on the {track} track. Play reviews it before testers get it."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tag")
    parser.add_argument("aab", type=Path)
    parser.add_argument("--track", default="alpha", help="Play testing track (default: alpha, the closed track)")
    args = parser.parse_args(argv)
    try:
        key = service_account(os.environ.get("PLAY_SERVICE_ACCOUNT_JSON"))
        print(upload(args.tag, args.aab, args.track, key))
    except (PlayError, ReleaseError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
