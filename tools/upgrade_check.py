#!/usr/bin/env python3
"""Check that data written by an earlier release opens in this one, and the reverse.

Unpack an earlier release without installing it, for example:

    dpkg -x local-password_1.31.10_all.deb old && OLD=old/usr/share/local-password

    python3 tools/upgrade_check.py make "$OLD"       # rewrite tests/fixtures/upgrade/ with that release
    python3 tools/upgrade_check.py rollback "$OLD"   # save with this code, then open with that release

`make` stores what that release wrote; tests/test_upgrade_path.py opens it with the current code.
`rollback` is the release-day check that going back one version keeps the vault readable.
All data is synthetic.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "upgrade"
PASSPHRASE = "upgrade check passphrase"
RECOVERY = "alpha bravo charlie delta echo foxtrot golf hotel"
ENTRIES = [
    {
        "name": "Email",
        "password": "old-release password 1",
        "username": "someone@example.com",
        "url": "https://mail.example.com",
        "notes": "Synthetic entry written by an earlier release.",
        "category": "Email",
        "favorite": True,
        "created": "2026-01-02T03:04:05Z",
        "modified": "2026-02-03T04:05:06Z",
        "last_used": "2026-03-04T05:06:07Z",
        "history": [{"password": "older password 0", "replaced_at": "2026-02-03T04:05:06Z"}],
        "extras": {"totp": "JBSWY3DPEHPK3PXP"},
    },
    {
        "name": "Router",
        "password": "old-release password 2",
        "category": "Home",
        "archived": True,
        "created": "2026-01-05T00:00:00Z",
        "modified": "2026-01-05T00:00:00Z",
    },
]

# Runs inside the earlier release's folder, so only its own modules import.
OLD_SIDE = r"""
import json, os, sys
from pathlib import Path
import password_app as app

job = json.load(sys.stdin)
def entry(raw):
    history = tuple(app.PasswordRevision(**item) for item in raw.get("history", ()))
    return app.SavedPassword(**{**raw, "history": history})

if job["action"] == "make":
    material = app.new_vault_key(job["passphrase"], job["recovery"])
    app.write_vault(material, [entry(raw) for raw in job["entries"]])
    prefs = app.Preferences(
        clipboard_clear_seconds=app.CLIPBOARD_CLEAR_OPTIONS[-1][0],
        auto_lock_seconds=app.AUTO_LOCK_OPTIONS[-1][0],
        confirm_before_reveal=True,
        lock_on_open=True,
    )
    app.store_preferences(prefs)
    app.store_appearance_mode(app.THEME_DARK)
    app.store_onboarding_done()
    print(json.dumps({"version": app.APP_VERSION, "preferences": prefs.__dict__, "appearance": app.THEME_DARK}))
else:
    found = {}
    for label in ("passphrase", "recovery"):
        material, items = app.open_vault(job[label])
        found[label] = [item.name for item in items]
    print(json.dumps({
        "version": app.APP_VERSION,
        "opened": found,
        "preferences": app.load_preferences().__dict__,
        "appearance": app.load_appearance_mode(),
        "onboarding_done": app.load_onboarding_done(),
    }))
"""


def run_release(release: Path, data: Path, job: dict) -> dict:
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env.update(XDG_DATA_HOME=str(data), HOME=str(data), PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(
        [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(release)!r})\n{OLD_SIDE}"],
        input=json.dumps(job), capture_output=True, text=True, env=env, cwd=release, check=False,
    )
    if result.returncode:
        raise SystemExit(f"The release at {release} failed:\n{result.stderr}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def make(release: Path) -> None:
    with tempfile.TemporaryDirectory() as temp:
        data = Path(temp)
        made = run_release(release, data, {"action": "make", "passphrase": PASSPHRASE, "recovery": RECOVERY, "entries": ENTRIES})
        shutil.rmtree(FIXTURE, ignore_errors=True)
        shutil.copytree(data / "local-password", FIXTURE / "local-password")
    manifest = {
        "written_by": made["version"],
        "passphrase": PASSPHRASE,
        "recovery_key": RECOVERY,
        "entries": ENTRIES,
        "preferences": made["preferences"],
        "appearance": made["appearance"],
    }
    (FIXTURE / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {FIXTURE.relative_to(ROOT)} with {made['version']}.")


def this_checkout(version: str) -> str:
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False)
    return f"this checkout ({version}, {commit.stdout.strip() or 'no git'})"


def rollback(release: Path) -> None:
    sys.path.insert(0, str(ROOT))
    import password_app as app
    from vault_model import SavedPassword

    manifest = json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as temp:
        data = Path(temp)
        shutil.copytree(FIXTURE / "local-password", data / "local-password")
        os.environ["XDG_DATA_HOME"] = str(data)
        material, items = app.open_vault(manifest["passphrase"])
        items.append(SavedPassword(name="Added by this version", password="new-release password"))
        app.write_vault(material, items)
        app.store_preferences(app.load_preferences())
        opened = run_release(release, data, {"action": "open", "passphrase": manifest["passphrase"], "recovery": manifest["recovery_key"]})
    expected = [item.name for item in items]
    problems = [label for label, names in opened["opened"].items() if names != expected]
    if opened["preferences"] != manifest["preferences"]:
        problems.append("preferences")
    if opened["appearance"] != manifest["appearance"] or not opened["onboarding_done"]:
        problems.append("appearance or onboarding")
    if problems:
        raise SystemExit(f"{opened['version']} could not read what {this_checkout(app.APP_VERSION)} saved: {', '.join(problems)}")
    print(f"{opened['version']} opened the vault {this_checkout(app.APP_VERSION)} saved, with the passphrase and the recovery key, "
          f"and kept its {len(expected)} entries and every setting.")


def main(argv: list[str]) -> None:
    if len(argv) != 3 or argv[1] not in ("make", "rollback"):
        raise SystemExit(__doc__)
    release = Path(argv[2]).resolve()
    if not (release / "password_app.py").is_file():
        raise SystemExit(f"{release} does not contain password_app.py.")
    (make if argv[1] == "make" else rollback)(release)


if __name__ == "__main__":
    main(sys.argv)
