#!/usr/bin/env python3
"""Upload the store pictures in this checkout to the Google Play listing.

    play_pictures.py --published v1.39.0

Sends the screenshots and the feature graphic in
android/fastlane/metadata/android/*/images/ for each language, and only the sets
that differ from what Play has. The listing's text, icon and releases are not
touched. --published is the newest release on GitHub: when this checkout is
another version, nothing is sent, so the listing never shows a design people
cannot download yet.

Signs in like play_upload.py, with a service account that also has Manage store
presence. If Play is reviewing other changes, it stops: by default Google would
cancel that review and start again.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from play_upload import (  # noqa: E402
    API,
    NOT_SENT_FOR_REVIEW,
    ROOT,
    UPLOAD_API,
    Http,
    Play,
    PlayError,
    access_token,
    request,
    service_account,
)

LISTINGS = ROOT / "android/fastlane/metadata/android"
GRADLE = ROOT / "android/app/build.gradle.kts"
SCREENSHOTS = ("phoneScreenshots", "sevenInchScreenshots", "tenInchScreenshots")
MOST_SCREENSHOTS = 8  # Play's limit for each kind and language
# Google's default cancels a review that is under way; this makes the commit fail instead.
KEEP_REVIEW = "changesInReviewBehavior=ERROR_IF_IN_REVIEW"


def checkout_version(gradle: Path = GRADLE) -> str:
    match = re.search(r'^\s*versionName = "([^"]+)"', gradle.read_text(encoding="utf-8"), re.MULTILINE)
    if match is None:
        raise PlayError(f"{gradle.name} has no versionName.")
    return match[1]


def pictures(root: Path = LISTINGS) -> dict[tuple[str, str], list[Path]]:
    """Every (language, kind) set in the checkout, in the order the listing shows it."""
    found: dict[tuple[str, str], list[Path]] = {}
    for images in sorted(root.glob("*/images")):
        language = images.parent.name
        for kind in SCREENSHOTS:
            files = sorted((images / kind).glob("*.png"), key=lambda path: int(path.stem))
            if len(files) > MOST_SCREENSHOTS:
                raise PlayError(f"{language} has {len(files)} {kind}; Play takes at most {MOST_SCREENSHOTS}.")
            if files:
                found[language, kind] = files
        graphic = images / "featureGraphic.png"
        if graphic.is_file():
            found[language, "featureGraphic"] = [graphic]
    if not found:
        raise PlayError(f"No pictures in {root}.")
    return found


def upload(published: str, key: dict, http: Http = request, root: Path = LISTINGS, gradle: Path = GRADLE,
           now=time.time) -> str:
    version = checkout_version(gradle)
    if published.removeprefix("v") != version:
        raise PlayError(f"These pictures are for {version}, but the newest release on GitHub is "
                        f"{published or 'missing'}. Publish {version} first.")
    wanted = pictures(root)
    play = Play(access_token(key, http, int(now())), http)
    edit = play.call("POST", f"{API}/edits", {})["id"]
    try:
        listed = {item.get("language") for item in play.call("GET", f"{API}/edits/{edit}/listings").get("listings", [])}
        missing = sorted({language for language, _ in wanted} - listed)
        if missing:
            # Google ignores pictures for a language the listing does not have.
            raise PlayError(f"The Play listing has no {', '.join(missing)} translation. Add it in Play Console first.")
        changed = []
        for (language, kind), files in wanted.items():
            place = f"edits/{edit}/listings/{language}/{kind}"
            data = [path.read_bytes() for path in files]
            current = [image.get("sha256") for image in play.call("GET", f"{API}/{place}").get("images", [])]
            if current == [hashlib.sha256(picture).hexdigest() for picture in data]:
                continue
            play.call("DELETE", f"{API}/{place}")
            for picture in data:
                play.call("POST", f"{UPLOAD_API}/{place}?uploadType=media", upload=picture, content_type="image/png")
            changed.append(f"{language} {kind} ({len(files)})")
        if not changed:
            play.call("DELETE", f"{API}/edits/{edit}")
            return "Google Play already has these pictures; nothing changed."
        summary = f"Sent to Google Play: {', '.join(changed)}."
        try:
            play.call("POST", f"{API}/edits/{edit}:commit?{KEEP_REVIEW}")
        except PlayError as exc:
            if NOT_SENT_FOR_REVIEW not in str(exc):
                raise
            play.call("POST", f"{API}/edits/{edit}:commit?{KEEP_REVIEW}&{NOT_SENT_FOR_REVIEW}=true")
            return f"{summary} Open Publishing overview in Play Console and press Send for review."
    except Exception as exc:
        # An edit that is not committed changes nothing on Play.
        try:
            play.call("DELETE", f"{API}/edits/{edit}")
        except PlayError:
            pass
        if isinstance(exc, PlayError) and "(HTTP 403)" in str(exc):
            raise PlayError(f"{exc} In Play Console, give the service account Manage store presence "
                            "for Local Password.") from exc
        if isinstance(exc, PlayError) and ":commit" in str(exc):
            raise PlayError(f"{exc} Nothing changed on Play. If it is still reviewing something, "
                            "wait for that to finish, then run this again.") from exc
        raise
    return f"{summary} Google reviews them before they show."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--published", required=True, help="Tag of the newest release on GitHub")
    args = parser.parse_args(argv)
    try:
        print(upload(args.published, service_account(os.environ.get("PLAY_SERVICE_ACCOUNT_JSON"))))
    except PlayError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
