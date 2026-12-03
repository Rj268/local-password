"""Optional check for a newer release. The only desktop module that contacts GitHub.

It asks GitHub's public API for the latest release tag, compares it with this
version, and nothing more: it never downloads or installs anything, and it
builds the release-page link itself instead of trusting one from the reply.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta

from i18n import _

REPOSITORY = "Rj268/local-password"
LATEST_RELEASE_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASE_PAGE_URL = f"https://github.com/{REPOSITORY}/releases/tag/v{{version}}"
UPDATE_TIMEOUT_SECONDS = 15.0
UPDATE_USER_AGENT = "LocalPassword"
AUTOMATIC_CHECK_INTERVAL = timedelta(days=7)
MAX_REPLY_BYTES = 512 * 1024
_VERSION = re.compile(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})")


def parse_version(text: str) -> tuple[int, int, int] | None:
    """`1.32.0` or `v1.32.0` as numbers; anything else is None."""
    match = _VERSION.fullmatch(text.strip()) if isinstance(text, str) else None
    if not match:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


@dataclass(frozen=True)
class UpdateResult:
    latest: str
    newer: bool

    @property
    def page_url(self) -> str:
        return RELEASE_PAGE_URL.format(version=self.latest)


def fetch_latest_tag(*, timeout: float = UPDATE_TIMEOUT_SECONDS, user_agent: str = UPDATE_USER_AGENT) -> str:
    """Tag name of the newest published release. Sends no cookies, account, or vault data."""
    request = urllib.request.Request(
        LATEST_RELEASE_URL,
        headers={"User-Agent": user_agent, "Accept": "application/vnd.github+json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_REPLY_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ValueError(_("GitHub did not answer the update check ({code}).").format(code=exc.code)) from exc
    except urllib.error.URLError as exc:
        raise ValueError(_("Could not reach GitHub. Check the network and try again.")) from exc
    except TimeoutError as exc:
        raise ValueError(_("The update check timed out. Try again.")) from exc
    if len(body) > MAX_REPLY_BYTES:
        raise ValueError(_("GitHub's reply to the update check was not understood."))
    try:
        tag = json.loads(body.decode("utf-8")).get("tag_name")
    except (UnicodeDecodeError, ValueError, AttributeError) as exc:
        raise ValueError(_("GitHub's reply to the update check was not understood.")) from exc
    if not isinstance(tag, str):
        raise ValueError(_("GitHub's reply to the update check was not understood."))
    return tag


def check_for_update(current: str, *, fetch=fetch_latest_tag) -> UpdateResult:
    """Compare the latest release with `current`. Raises ValueError with a message to show."""
    latest = parse_version(fetch())
    mine = parse_version(current)
    if latest is None or mine is None:
        raise ValueError(_("GitHub's reply to the update check was not understood."))
    return UpdateResult(latest=".".join(map(str, latest)), newer=latest > mine)


def automatic_check_due(enabled: bool, last_checked: str, today: date) -> bool:
    """True when weekly checks are on and a week has passed, or the clock went back."""
    if not enabled:
        return False
    try:
        last = date.fromisoformat(last_checked)
    except (TypeError, ValueError):
        return True
    return last > today or today - last >= AUTOMATIC_CHECK_INTERVAL
