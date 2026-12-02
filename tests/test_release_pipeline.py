"""Release builds: pinned actions, hash-locked macOS requirements, and signed provenance for every download."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # The Windows and macOS build environments do not ship PyYAML; Linux CI runs these.
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    {path.name: yaml.safe_load(path.read_text(encoding="utf-8")) for path in (ROOT / ".github/workflows").glob("*.yml")}
    if yaml
    else {}
)
ATTEST = "actions/attest@"
# Workflow file, job, and the release file that job must sign.
SIGNED_DOWNLOADS = {
    ("linux-deb.yml", "build"): "dist/*.deb",
    ("macos-dmg.yml", "build"): "dist/macos-${{ matrix.architecture }}/*.dmg",
    ("macos-intel-monterey.yml", "build"): "dist/macos-x86_64/*macos12-x86_64.dmg",
    ("tests.yml", "desktop-windows"): "dist/windows/LocalPassword-windows.zip",
}


def steps(workflow: str, job: str) -> list[dict]:
    return WORKFLOWS[workflow]["jobs"][job]["steps"]


def triggers(workflow: str) -> dict:
    # PyYAML reads the bare key `on` as True.
    return WORKFLOWS[workflow].get("on") or WORKFLOWS[workflow][True]


@unittest.skipUnless(yaml, "PyYAML is not installed")
class ReleasePipelineTests(unittest.TestCase):
    def test_every_action_is_pinned_to_a_commit(self) -> None:
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if "uses:" in line:
                    with self.subTest(workflow=path.name, line=line.strip()):
                        self.assertRegex(line, r"uses: [\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*$")

    def test_workflows_default_to_read_only(self) -> None:
        for name, workflow in WORKFLOWS.items():
            with self.subTest(workflow=name):
                self.assertEqual(workflow["permissions"], {"contents": "read"})

    def test_release_builds_sign_what_they_upload(self) -> None:
        for (workflow, job), subject in SIGNED_DOWNLOADS.items():
            with self.subTest(workflow=workflow, job=job):
                attest = [s for s in steps(workflow, job) if s.get("uses", "").startswith(ATTEST)]
                self.assertEqual(len(attest), 1)
                self.assertEqual(attest[0]["with"]["subject-path"], subject)
                if "pull_request" in triggers(workflow):
                    self.assertIn("head.repo.full_name == github.repository", attest[0]["if"])
                uploads = [s for s in steps(workflow, job) if s.get("uses", "").startswith("actions/upload-artifact@")]
                self.assertTrue(any(subject in s["with"]["path"] for s in uploads))
                self.assertEqual(
                    WORKFLOWS[workflow]["jobs"][job]["permissions"],
                    {"contents": "read", "id-token": "write", "attestations": "write", "artifact-metadata": "write"},
                )
                self.assertIn("v*", triggers(workflow)["push"]["tags"])

    def test_only_signing_jobs_can_mint_tokens(self) -> None:
        for name, workflow in WORKFLOWS.items():
            for job, body in workflow["jobs"].items():
                with self.subTest(workflow=name, job=job):
                    signs = any(s.get("uses", "").startswith(ATTEST) for s in body["steps"])
                    self.assertEqual("id-token" in body.get("permissions", {}), signs)

    def test_draft_release_runs_by_hand_from_main_and_never_publishes(self) -> None:
        self.assertEqual(set(triggers("draft-release.yml")), {"workflow_dispatch"})
        job = WORKFLOWS["draft-release.yml"]["jobs"]["draft"]
        self.assertEqual(job["if"], "github.ref == 'refs/heads/main'")
        self.assertEqual(job["permissions"], {"contents": "write", "actions": "read", "attestations": "read"})
        checkout = [s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")]
        self.assertEqual(checkout[0]["with"]["persist-credentials"], False)
        runs = [s for s in job["steps"] if "run" in s]
        self.assertEqual(len(runs), 1)
        self.assertIn('tools/draft_release.py draft "$TAG"', runs[0]["run"])
        self.assertEqual(runs[0]["env"]["TAG"], "${{ inputs.tag }}")
        script = (ROOT / "tools/draft_release.py").read_text(encoding="utf-8")
        self.assertIn('"--draft"', script)
        self.assertNotIn("release edit", script)

    def test_macos_requirements_are_pinned_with_hashes(self) -> None:
        text = (ROOT / "packaging/macos/build-requirements.txt").read_text(encoding="utf-8")
        requirements = re.split(r"\n(?=\S)", "\n".join(line for line in text.splitlines() if not line.startswith("#")).strip())
        self.assertGreaterEqual(len(requirements), 13)
        for requirement in requirements:
            with self.subTest(requirement=requirement.split()[0]):
                self.assertRegex(requirement, r"^[A-Za-z0-9_.-]+==[\w.]+ \\")
                self.assertRegex(requirement, r"--hash=sha256:[0-9a-f]{64}")
        install = [s["run"] for s in steps("macos-dmg.yml", "build") if "pip install" in s.get("run", "")]
        self.assertEqual(len(install), 1)
        self.assertIn("--require-hashes -r packaging/macos/build-requirements.txt", install[0])

    def test_dependabot_watches_every_pinned_ecosystem(self) -> None:
        config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
        watched = {(u["package-ecosystem"], u["directory"]): u for u in config["updates"]}
        self.assertEqual(set(watched), {("github-actions", "/"), ("pip", "/packaging/macos"), ("gradle", "/android")})
        for update in watched.values():
            self.assertEqual(update["schedule"]["interval"], "weekly")
            self.assertEqual(len(update["groups"]), 1)


# The version code of the newest APK on GitHub Releases (1.31.10).
PUBLISHED_VERSION_CODE = 13111


class VersionTests(unittest.TestCase):
    def test_desktop_and_android_share_one_version(self) -> None:
        gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        app = (ROOT / "password_app.py").read_text(encoding="utf-8")
        desktop = re.search(r'^APP_VERSION = "([^"]+)"$', app, re.M).group(1)
        android = re.search(r'versionName = "([^"]+)"', gradle).group(1)
        code = int(re.search(r"versionCode = (\d+)", gradle).group(1))
        self.assertEqual(desktop, android)
        self.assertRegex(desktop, r"^\d+\.\d+\.\d+$")
        # Android refuses an update whose version code is not higher than the installed one.
        self.assertGreaterEqual(code, PUBLISHED_VERSION_CODE)
        if desktop != "1.31.10":
            self.assertGreater(code, PUBLISHED_VERSION_CODE)
