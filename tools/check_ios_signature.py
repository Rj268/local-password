"""Check that a built iPhone app still holds the entitlements it needs (macOS only).

    python3 tools/check_ios_signature.py LocalPassword.xcarchive
    python3 tools/check_ios_signature.py --distribution LocalPassword.ipa

Without them the app installs and opens, but AutoFill never appears and the app and its
extension cannot share the vault, so the TestFlight build stops here instead. An .ipa ready for
App Store Connect must also belong to the team and must not be a development build.
"""

from __future__ import annotations

import argparse
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TEAM = ROOT / "packaging/macos/apple-team-id.txt"
# Path inside the .app, bundle ID, entitlements in the project.
PARTS = (
    ("", "app.localpassword", "LocalPassword.entitlements"),
    ("PlugIns/AutoFill.appex", "app.localpassword.autofill", "AutoFill.entitlements"),
)


def problems(
    signed: dict[str, Any], expected: dict[str, Any], bundle_id: str, team: str, distribution: bool
) -> list[str]:
    """What is wrong with the entitlements [signed] into one bundle."""
    found = [
        f"{bundle_id}: {key} is {signed.get(key)!r}, not {value!r}"
        for key, value in expected.items() if signed.get(key) != value
    ]
    if distribution:
        if signed.get("application-identifier") != f"{team}.{bundle_id}":
            found.append(f"{bundle_id}: application-identifier is {signed.get('application-identifier')!r}")
        if signed.get("get-task-allow"):
            found.append(f"{bundle_id}: this is a development build (get-task-allow)")
    return found


def signed_entitlements(bundle: Path) -> dict[str, Any]:
    output = subprocess.run(
        ["codesign", "-d", "--entitlements", "-", "--xml", str(bundle)], check=True, stdout=subprocess.PIPE
    ).stdout
    return plistlib.loads(output) if output.strip() else {}


def check(app: Path, distribution: bool) -> list[str]:
    team = TEAM.read_text(encoding="utf-8").strip()
    found = []
    for inside, bundle_id, name in PARTS:
        expected = plistlib.loads((ROOT / "ios/App/Entitlements" / name).read_bytes())
        signed = signed_entitlements(app / inside)
        print(f"{bundle_id}: {', '.join(sorted(signed)) or 'no entitlements'}")
        found += problems(signed, expected, bundle_id, team, distribution)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--distribution", action="store_true", help="also check the team and that it is not a development build")
    parser.add_argument("build", type=Path, help="an .xcarchive, .ipa or .app")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as unpacked:
        app: Path = args.build
        if app.suffix == ".xcarchive":
            app = app / "Products/Applications/LocalPassword.app"
        elif app.suffix == ".ipa":
            subprocess.run(["ditto", "-x", "-k", str(app), unpacked], check=True)
            app = Path(unpacked) / "Payload/LocalPassword.app"
        found = check(app, args.distribution)
    for problem in found:
        print(problem, file=sys.stderr)
    if not found:
        print("The app and its AutoFill extension have the entitlements they need.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
