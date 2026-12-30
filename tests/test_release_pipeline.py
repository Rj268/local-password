"""Release builds: pinned actions, hash-locked macOS requirements, and signed provenance for every download."""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    import yaml
except ImportError:  # The Windows and macOS build environments do not ship PyYAML; Linux CI runs these.
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import draft_release  # noqa: E402
import lock_build_requirements  # noqa: E402
import lock_conda_packages  # noqa: E402

WORKFLOWS = (
    {path.name: yaml.safe_load(path.read_text(encoding="utf-8")) for path in (ROOT / ".github/workflows").glob("*.yml")}
    if yaml
    else {}
)
ATTEST = "actions/attest@"
# Workflow file, job, and the release file that job must sign.
SIGNED_DOWNLOADS = {
    ("linux-deb.yml", "build"): "dist/*.deb",
    ("linux-appimage.yml", "build"): "dist/appimage/*.AppImage",
    ("macos-dmg.yml", "build"): "dist/macos-${{ matrix.architecture }}/*.dmg",
    ("macos-dmg.yml", "intel"): "dist/macos-x86_64/*macos15-x86_64.dmg",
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
        # The repository's own actions (./.github/actions) come with the same commit.
        for path in [*(ROOT / ".github/workflows").glob("*.yml"), *(ROOT / ".github/actions").glob("*/action.yml")]:
            for line in path.read_text(encoding="utf-8").splitlines():
                if "uses:" in line and "uses: ./.github/actions/" not in line:
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), line=line.strip()):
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

    def test_a_failed_command_fails_its_intel_mac_step(self):
        # micromamba-shell goes on after an error, so a failed build would pass if its last command works.
        for workflow in ("macos-dmg.yml", "macos-intel-monterey.yml"):
            steps = [step for job in WORKFLOWS[workflow]["jobs"].values() for step in job["steps"]
                     if step.get("shell", "").startswith("micromamba-shell")]
            self.assertEqual(len(steps), 3, workflow)
            for step in steps:
                with self.subTest(workflow=workflow, step=step["name"]):
                    self.assertTrue(step["run"].startswith("set -eo pipefail\n"))

    def test_unsigned_mac_builds_say_so_in_their_name(self) -> None:
        # Only tags and hand-started runs sign: the two conditions must stay the same.
        signed = "startsWith(github.ref, 'refs/tags/v') || github.event_name == 'workflow_dispatch'"
        for workflow, job in (("macos-dmg.yml", "build"), ("macos-dmg.yml", "intel"), ("macos-intel-monterey.yml", "build")):
            with self.subTest(workflow=workflow, job=job):
                self.assertTrue(WORKFLOWS[workflow]["jobs"][job]["environment"].startswith("${{ (" + signed + ")"))
                names = [s["with"]["name"] for s in steps(workflow, job)
                         if s.get("uses", "").startswith("actions/upload-artifact@")
                         and s["with"]["name"].startswith("LocalPassword-macos")]
                self.assertEqual(len(names), 1)
                self.assertTrue(names[0].endswith("${{ !(" + signed + ") && '-unsigned' || '' }}"))

    def test_only_signing_jobs_can_mint_tokens(self) -> None:
        for name, workflow in WORKFLOWS.items():
            for job, body in workflow["jobs"].items():
                with self.subTest(workflow=name, job=job):
                    signs = any(s.get("uses", "").startswith(ATTEST) for s in body["steps"])
                    self.assertEqual("id-token" in body.get("permissions", {}), signs)

    def test_draft_release_follows_the_tag_builds_from_main(self) -> None:
        on = triggers("draft-release.yml")
        self.assertEqual(set(on), {"workflow_run", "workflow_dispatch"})
        self.assertEqual(on["workflow_run"]["types"], ["completed"])
        build_names = {WORKFLOWS[name]["name"] for name in ("tests.yml", "linux-deb.yml", "linux-appimage.yml", "macos-dmg.yml", "macos-intel-monterey.yml")}
        self.assertEqual(set(on["workflow_run"]["workflows"]), build_names)
        self.assertEqual(set(draft_release.BUILDS), build_names)
        concurrency = WORKFLOWS["draft-release.yml"]["concurrency"]
        self.assertIs(concurrency["cancel-in-progress"], False)
        self.assertIn("github.event.workflow_run.head_branch", concurrency["group"])
        ready = WORKFLOWS["draft-release.yml"]["jobs"]["ready"]
        for condition in ("github.ref == 'refs/heads/main'", "workflow_run.event == 'push'", "workflow_run.conclusion == 'success'"):
            self.assertIn(condition, ready["if"])

    def test_signing_builds_refuse_a_tag_that_is_not_on_main(self) -> None:
        for workflow, job in (("macos-dmg.yml", "build"), ("macos-dmg.yml", "intel"), ("macos-intel-monterey.yml", "build")):
            with self.subTest(workflow=workflow, job=job):
                checkout, check = steps(workflow, job)[:2]
                self.assertTrue(checkout["uses"].startswith("actions/checkout@"))
                self.assertEqual(check["if"], "startsWith(github.ref, 'refs/tags/')")
                self.assertIn("git fetch --quiet origin main\n", check["run"])
                self.assertIn("git merge-base --is-ancestor HEAD FETCH_HEAD || {", check["run"])
                self.assertIn("exit 1;", check["run"])
        # The Android key signs the commit that was checked, even if the tag moves meanwhile.
        jobs = WORKFLOWS["draft-release.yml"]["jobs"]
        self.assertEqual(jobs["ready"]["outputs"]["commit"], "${{ steps.check.outputs.commit }}")
        sources = [s["with"]["ref"] for s in jobs["android"]["steps"] if "ref" in s.get("with", {})]
        self.assertEqual(sources, ["${{ needs.ready.outputs.commit }}"])
        self.assertIn('--commit "$COMMIT"', "".join(s.get("run", "") for s in jobs["draft"]["steps"]))

    def test_draft_release_keeps_the_signing_key_in_one_job(self) -> None:
        jobs = WORKFLOWS["draft-release.yml"]["jobs"]
        self.assertEqual(jobs["ready"]["permissions"], {"contents": "read", "actions": "read"})
        self.assertEqual(
            jobs["android"]["permissions"],
            {"contents": "read", "id-token": "write", "attestations": "write", "artifact-metadata": "write"},
        )
        self.assertEqual(jobs["draft"]["permissions"], {"contents": "write", "actions": "read", "attestations": "read"})
        self.assertEqual(jobs["play"]["permissions"], {"contents": "read"})
        self.assertEqual(jobs["android"]["environment"], "android-release")
        self.assertEqual(jobs["play"]["environment"], "android-release")
        self.assertEqual(jobs["draft"]["needs"], ["ready", "android", "walk"])
        self.assertEqual(jobs["play"]["needs"], ["ready", "draft"])
        signing_secrets = set(draft_release.SIGNING_SECRETS) | set(draft_release.UPLOAD_SIGNING_SECRETS)
        secrets = {"android": signing_secrets, "play": {"PLAY_SERVICE_ACCOUNT_JSON"}}
        for name, job in jobs.items():
            with self.subTest(job=name):
                self.assertEqual(set(re.findall(r"secrets\.(\w+)", yaml.safe_dump(job))), secrets.get(name, set()))
                for step in job["steps"]:
                    if step.get("uses", "").startswith("actions/checkout@"):
                        self.assertIs(step["with"]["persist-credentials"], False)
                    self.assertNotIn("${{ inputs.", step.get("run", ""))
        gradle = [s for s in jobs["android"]["steps"] if s.get("uses", "").startswith("gradle/actions/setup-gradle@")]
        self.assertIs(gradle[0]["with"]["cache-disabled"], True)
        signing = [s for s in jobs["android"]["steps"] if "signing-config" in s.get("run", "")]
        self.assertEqual(len(signing), 1)
        self.assertEqual(set(signing[0]["env"]), signing_secrets)
        self.assertIn("trap 'rm -f", signing[0]["run"])
        # Gradle never sees a signing secret in its environment.
        before_gradle = signing[0]["run"].split("./gradlew", 1)[0]
        for name in signing_secrets:
            self.assertIn(name, before_gradle.split("unset", 1)[1])
        # Play is only sent a bundle signed with the key it has on record.
        after_bundle = signing[0]["run"].split(":app:bundleRelease", 1)[1]
        self.assertIn("draft_release.py check-bundle", after_bundle)
        self.assertIn("check+=(--upload)", after_bundle)

    def test_android_builds_are_attested_and_the_gradle_wrapper_checked(self) -> None:
        android = steps("draft-release.yml", "android")
        attest = [s for s in android if s.get("uses", "").startswith(ATTEST)]
        self.assertEqual(len(attest), 1)
        for output in ("apk/release/app-release.apk", "bundle/release/app-release.aab"):
            self.assertIn(output, attest[0]["with"]["subject-path"])
        for workflow, job in (("draft-release.yml", "android"), ("tests.yml", "android")):
            with self.subTest(workflow=workflow):
                uses = [s.get("uses", "").split("@")[0] for s in steps(workflow, job)]
                self.assertLess(uses.index("gradle/actions/wrapper-validation"), uses.index("gradle/actions/setup-gradle"))
        wrapper = (ROOT / "android/gradle/wrapper/gradle-wrapper.properties").read_text(encoding="utf-8")
        self.assertRegex(wrapper, r"(?m)^distributionSha256Sum=[0-9a-f]{64}$")

    def test_the_shrunk_android_app_is_used_like_a_person_would_before_it_ships(self) -> None:
        # 1.36.0 to 1.40.0 crashed at the first save: only the unshrunk app had ever saved anything.
        for workflow, job, app in (
            ("tests.yml", "android-walk", '"$RUNNER_TEMP"/app/*.apk'),
            ("draft-release.yml", "walk", '"$RUNNER_TEMP/android/apk/release/app-release.apk"'),
        ):
            with self.subTest(workflow=workflow):
                self.assertEqual(WORKFLOWS[workflow]["jobs"][job]["needs"], "android")
                runs = " ".join(s.get("run", "") for s in steps(workflow, job))
                self.assertIn(f"tools/android_release_walk.py {app}", runs)
                built = " ".join(s.get("run", "") for s in steps(workflow, "android"))
                self.assertIn(":app:assembleRelease", built)
                self.assertIn("tools/check_android_app.py", built)
                for step in steps(workflow, job):
                    self.assertNotIn("continue-on-error", step)

    def test_windows_builds_bundle_the_pinned_msys2_packages(self) -> None:
        windows = steps("tests.yml", "desktop-windows")
        setup = [s for s in windows if s.get("uses", "").startswith("msys2/setup-msys2@")]
        self.assertEqual(len(setup), 1)
        self.assertNotIn("install", setup[0]["with"])
        runs = [s.get("run", "") for s in windows]
        install = next(i for i, run in enumerate(runs) if "msys2-packages.sh install" in run)
        build = next(i for i, run in enumerate(runs) if "packaging/windows/build.sh" in run)
        self.assertLess(install, build)
        listed = (ROOT / "packaging/windows/msys2-packages.txt").read_text(encoding="utf-8").split()
        for package in ("mingw-w64-ucrt-x86_64-gtk3", "mingw-w64-ucrt-x86_64-python", "mingw-w64-ucrt-x86_64-pyinstaller"):
            self.assertIn(package, listed)
        lock = ROOT / "packaging/windows/msys2-packages.lock"
        if lock.exists():
            pinned = [line.split() for line in lock.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
            names = {name.rsplit("-", 3)[0] for name, _sum in pinned}
            for name, digest in pinned:
                self.assertRegex(name, r"^mingw-w64-ucrt-x86_64-[\w.+-]+-[^-]+-\d+-any\.pkg\.tar\.(zst|xz)$")
                self.assertRegex(digest, r"^[0-9a-f]{64}$")
            for package in listed:
                if package.startswith("mingw-w64-"):
                    self.assertIn(package, names)
        self.assertIn("schedule", triggers("msys2-lock.yml"))

    def test_intel_mac_builds_bundle_the_pinned_conda_packages(self) -> None:
        for workflow, job in (("macos-dmg.yml", "intel"), ("macos-intel-monterey.yml", "build")):
            with self.subTest(workflow=workflow):
                setup = [s for s in steps(workflow, job) if s.get("uses", "").startswith("mamba-org/setup-micromamba@")]
                self.assertEqual([s["with"]["environment-file"] for s in setup], ["packaging/macos/intel-monterey.lock"])
                self.assertRegex(setup[0]["with"]["micromamba-version"], r"^\d")
                installs = [line for s in steps(workflow, job) for line in s.get("run", "").splitlines() if "pip install" in line]
                self.assertEqual(len(installs), 1)
                self.assertIn("--require-hashes", installs[0])
        lock = (ROOT / "packaging/macos/intel-monterey.lock").read_text(encoding="utf-8").splitlines()
        files = [line for line in lock if not line.startswith(("#", "@EXPLICIT"))]
        for line in files:
            self.assertRegex(line, r"^https://conda\.anaconda\.org/conda-forge/(osx-64|noarch)/[\w.+-]+\.(conda|tar\.bz2)#sha256:[0-9a-f]{64}$")
        names = {line.split("#")[0].rsplit("/", 1)[1].rsplit("-", 2)[0] for line in files}
        listed = yaml.safe_load((ROOT / "packaging/macos/intel-monterey.yml").read_text(encoding="utf-8"))["dependencies"]
        for package in listed:
            self.assertIn(re.split("[<>=]", package)[0], names)
        self.assertIn("schedule", triggers("conda-lock.yml"))
        # A new lock is built with, too.
        self.assertIn("packaging/macos/intel-monterey.*", triggers("macos-intel-monterey.yml")["push"]["paths"])
        self.assertIn("packaging/macos/**", triggers("macos-dmg.yml")["pull_request"]["paths"])

    def test_the_conda_lock_keeps_the_order_and_refuses_other_channels(self) -> None:
        package = {"name": "python", "url": lock_conda_packages.CHANNEL + "osx-64/python-3.12.16-0.conda", "sha256": "0" * 64}
        other = {"name": "cffi", "url": lock_conda_packages.CHANNEL + "osx-64/cffi-2.1.1-0.conda", "sha256": "1" * 64}
        lines = lock_conda_packages.lock_text([package, other]).splitlines()
        self.assertEqual(lines[2:], ["@EXPLICIT", f"{package['url']}#sha256:{'0' * 64}", f"{other['url']}#sha256:{'1' * 64}"])
        for broken in ({**package, "url": "https://example.com/python.conda"}, {**package, "sha256": ""}):
            with self.assertRaises(SystemExit):
                lock_conda_packages.lock_text([broken])

    def test_the_conda_lock_ignores_other_settings_and_says_why_it_failed(self) -> None:
        answers = [SimpleNamespace(returncode=0, stdout='{"actions": {"LINK": []}}'),
                   SimpleNamespace(returncode=1, stdout='{"log_history": [{"message": "No such package"}]}')]
        with mock.patch.dict(os.environ, {"CONDARC": "one", "MAMBARC": "two"}), \
                mock.patch.object(lock_conda_packages.subprocess, "run", side_effect=answers) as run:
            self.assertEqual(lock_conda_packages.resolve(), [])
            self.assertTrue(run.call_args.kwargs["env"].keys().isdisjoint({"CONDARC", "MAMBARC"}))
            with self.assertRaisesRegex(SystemExit, "No such package"):
                lock_conda_packages.resolve()

    def test_the_intel_mac_builds_take_pyinstaller_from_the_hash_lock(self) -> None:
        text = lock_build_requirements.pinned("macos", ["PyInstaller", "altgraph"])
        self.assertRegex(text, r"^PyInstaller==[\d.]+ \\\n    --hash=sha256:")
        self.assertRegex(text, r"\naltgraph==[\d.]+ \\\n    --hash=sha256:")
        self.assertEqual(text.count("=="), 2)
        self.assertTrue(text.endswith("\n"))
        with self.assertRaises(KeyError):
            lock_build_requirements.pinned("macos", ["not-listed"])

    def test_jobs_that_got_no_machine_are_started_again(self) -> None:
        macs = {name for name in WORKFLOWS if "pull_request" in triggers(name) or "push" in triggers(name)
                for job in WORKFLOWS[name]["jobs"].values() if "macos" in str(job.get("runs-on")) + str(job.get("strategy"))}
        self.assertEqual({WORKFLOWS[name]["name"] for name in macs} - {"iPhone store screenshots"},
                         set(triggers("retry-waiting-jobs.yml")["workflow_run"]["workflows"]))
        job = WORKFLOWS["retry-waiting-jobs.yml"]["jobs"]["retry"]
        self.assertEqual(job["permissions"], {"contents": "read", "actions": "write"})
        for condition in ("workflow_run.conclusion == 'failure'", "head_repository.full_name == github.repository",
                          "!startsWith(github.event.workflow_run.head_branch, 'v')"):
            self.assertIn(condition, job["if"])
        self.assertNotIn("ref", job["steps"][0]["with"], "it must run the default branch's copy")

    def test_draft_release_only_drafts(self) -> None:
        draft = [s for s in WORKFLOWS["draft-release.yml"]["jobs"]["draft"]["steps"] if "run" in s]
        self.assertEqual(len(draft), 1)
        self.assertIn('tools/draft_release.py draft "$TAG"', draft[0]["run"])
        self.assertIn("--apk", draft[0]["run"])
        script = (ROOT / "tools/draft_release.py").read_text(encoding="utf-8")
        self.assertIn('"--draft"', script)
        for publishing in ("release edit", "--draft=false", "--latest"):
            self.assertNotIn(publishing, script)

    def test_play_upload_stays_off_production_and_is_optional(self) -> None:
        step = [s for s in WORKFLOWS["draft-release.yml"]["jobs"]["play"]["steps"] if "run" in s][0]
        self.assertEqual(step["env"]["PLAY_TRACK"], "${{ vars.PLAY_TRACK || 'alpha' }}")
        self.assertIn('if [ -z "$PLAY_SERVICE_ACCOUNT_JSON" ]', step["run"])
        self.assertIn('--track "$PLAY_TRACK"', step["run"])
        script = (ROOT / "tools/play_upload.py").read_text(encoding="utf-8")
        self.assertIn('REFUSED_TRACKS = ("production",)', script)

    def test_play_pictures_run_only_by_hand_from_main(self) -> None:
        self.assertEqual(set(triggers("play-pictures.yml")), {"workflow_dispatch"})
        job = WORKFLOWS["play-pictures.yml"]["jobs"]["pictures"]
        self.assertEqual(job["if"], "github.ref == 'refs/heads/main'")
        self.assertEqual(job["environment"], "android-release")
        secrets = re.findall(r"secrets\.(\w+)", str(job))
        self.assertEqual(secrets, ["PLAY_SERVICE_ACCOUNT_JSON"])

    def test_build_requirements_are_pinned_with_hashes(self) -> None:
        for target, workflow, least in (("macos", "macos-dmg.yml", 12), ("appimage", "linux-appimage.yml", 10)):
            lock = f"packaging/{target}/build-requirements.txt"
            text = (ROOT / lock).read_text(encoding="utf-8")
            requirements = re.split(r"\n(?=\S)", "\n".join(line for line in text.splitlines() if not line.startswith("#")).strip())
            self.assertGreaterEqual(len(requirements), least)
            for requirement in requirements:
                with self.subTest(lock=lock, requirement=requirement.split()[0]):
                    self.assertRegex(requirement, r"^[A-Za-z0-9_.-]+==[\w.]+ \\")
                    self.assertRegex(requirement, r"--hash=sha256:[0-9a-f]{64}")
            install = [s["run"] for s in steps(workflow, "build") if "pip install" in s.get("run", "")]
            self.assertEqual(len(install), 1)
            self.assertIn(f"--require-hashes -r {lock}", install[0])

    def test_the_appimage_is_started_on_other_distributions(self) -> None:
        job = WORKFLOWS["linux-appimage.yml"]["jobs"]["distributions"]
        self.assertEqual(job["needs"], "build")
        images = {entry["image"].split(":")[0] for entry in job["strategy"]["matrix"]["include"]}
        self.assertEqual(images, {"debian", "fedora", "archlinux", "opensuse/tumbleweed"})
        run = "\n".join(s.get("run", "") for s in job["steps"])
        self.assertIn("--self-test", run)
        self.assertIn("check_browser_host.py", run)
        self.assertNotIn("permissions", job)
        # Built on the oldest supported Ubuntu, so it needs only that glibc.
        self.assertEqual(WORKFLOWS["linux-appimage.yml"]["jobs"]["build"]["runs-on"], "ubuntu-22.04")

    def test_dependabot_watches_every_pinned_ecosystem(self) -> None:
        config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
        watched = {(u["package-ecosystem"], u["directory"]): u for u in config["updates"]}
        self.assertEqual(set(watched), {
            ("github-actions", "/"), ("pip", "/packaging/macos"), ("pip", "/packaging/appimage"),
            ("gradle", "/android"), ("npm", "/extensions/e2e"),
        })
        for update in watched.values():
            self.assertEqual(update["schedule"]["interval"], "weekly")
            self.assertEqual(len(update["groups"]), 1)


# The newest release on GitHub Releases and its APK's version code.
PUBLISHED_VERSION = "1.40.1"
PUBLISHED_VERSION_CODE = 13118


class VersionTests(unittest.TestCase):
    def test_the_three_apps_share_one_version(self) -> None:
        gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        app = (ROOT / "password_app.py").read_text(encoding="utf-8")
        desktop = re.search(r'^APP_VERSION = "([^"]+)"$', app, re.M).group(1)
        android = re.search(r'versionName = "([^"]+)"', gradle).group(1)
        code = int(re.search(r"versionCode = (\d+)", gradle).group(1))
        project = (ROOT / "ios/App/LocalPassword.xcodeproj/project.pbxproj").read_text(encoding="utf-8")
        self.assertEqual(desktop, android)
        self.assertEqual({desktop}, set(re.findall(r"MARKETING_VERSION = ([^;]+);", project)))
        self.assertRegex(desktop, r"^\d+\.\d+\.\d+$")
        # Android refuses an update whose version code is not higher than the installed one.
        self.assertGreaterEqual(code, PUBLISHED_VERSION_CODE)
        if desktop != PUBLISHED_VERSION:
            self.assertGreater(code, PUBLISHED_VERSION_CODE)
