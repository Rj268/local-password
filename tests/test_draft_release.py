"""tools/draft_release.py: which files a release takes, and the checks it runs before drafting."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import draft_release as dr  # noqa: E402

COMMIT = "29b5d67bf975fd210fad4f7727122cd34f6f5436"
NOTES = "# Release notes\n\n## 1.32.0\n\nAvailable on GitHub.\n\n- Sync folder.\n\n## 1.31.10\n\n- Older.\n"


def report(folder: Path, name: str, **fields) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps({"version": "1.32.0", **fields}), encoding="utf-8")


class VersionAndNotesTests(unittest.TestCase):
    def test_only_plain_release_tags_are_accepted(self) -> None:
        self.assertEqual(dr.version_of("v1.32.0"), "1.32.0")
        for tag in ("1.32.0", "v1.32", "v1.32.0-rc1", "v1.32.0; rm -rf /", ""):
            with self.subTest(tag=tag), self.assertRaises(dr.ReleaseError):
                dr.version_of(tag)

    def test_notes_take_only_this_versions_section(self) -> None:
        self.assertEqual(dr.notes_section(NOTES, "1.32.0"), "Available on GitHub.\n\n- Sync folder.")
        self.assertEqual(dr.notes_section(NOTES, "1.31.10"), "- Older.")
        with self.assertRaises(dr.ReleaseError):
            dr.notes_section(NOTES.replace("## 1.32.0", "## Unreleased"), "1.32.0")

    def test_the_tag_must_hold_the_same_version_on_both_platforms(self) -> None:
        files = {
            "v1.32.0:password_app.py": 'APP_VERSION = "1.32.0"\n',
            "v1.32.0:android/app/build.gradle.kts": 'versionCode = 13112\nversionName = "1.32.0"\n',
        }
        git = lambda *command: files[command[2]]  # noqa: E731
        self.assertEqual(dr.tag_versions("v1.32.0", git), ("1.32.0", 13112))
        files["v1.32.0:android/app/build.gradle.kts"] = 'versionCode = 13112\nversionName = "1.31.10"\n'
        with self.assertRaises(dr.ReleaseError):
            dr.tag_versions("v1.32.0", git)

    def test_notes_name_the_version_code_and_how_to_check_a_file(self) -> None:
        text = dr.release_notes("1.32.0", 13112, "- Sync folder.")
        self.assertTrue(text.startswith("# Local Password 1.32.0\n\n- Sync folder.\n"))
        self.assertIn("version code is 13112", text)
        self.assertIn("--source-ref refs/tags/v1.32.0 --deny-self-hosted-runners", text)
        self.assertIn(dr.APK_CERT_SHA256, text)

    def test_repository_release_notes_have_a_section_for_the_current_version(self) -> None:
        app = (ROOT / "password_app.py").read_text(encoding="utf-8")
        version = app.split('APP_VERSION = "', 1)[1].split('"', 1)[0]
        dr.notes_section((ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8"), version)


class BuildRunTests(unittest.TestCase):
    def runs(self, *rows: tuple[str, int, str, str]):
        listed = [
            {"name": name, "databaseId": run_id, "headBranch": "v1.32.0", "status": status, "conclusion": conclusion}
            for name, run_id, status, conclusion in rows
        ]
        listed.append({"name": "Tests", "databaseId": 999, "headBranch": "main", "status": "completed", "conclusion": "success"})
        return lambda *command: json.dumps(listed)

    def test_newest_successful_run_of_each_build_is_used(self) -> None:
        gh = self.runs(
            ("Tests", 10, "completed", "failure"), ("Tests", 11, "completed", "success"),
            ("Build Linux Debian package", 12, "completed", "success"),
            ("Build macOS DMGs", 13, "completed", "success"),
            ("Build Intel Mac Monterey DMG", 14, "completed", "success"),
        )
        self.assertEqual(dr.tag_runs("v1.32.0", COMMIT, gh), {
            "Tests": 11, "Build Linux Debian package": 12, "Build macOS DMGs": 13, "Build Intel Mac Monterey DMG": 14,
        })

    def test_missing_failed_or_running_builds_stop_the_draft(self) -> None:
        gh = self.runs(
            ("Tests", 11, "completed", "success"),
            ("Build Linux Debian package", 12, "in_progress", ""),
            ("Build macOS DMGs", 13, "completed", "failure"),
        )
        with self.assertRaises(dr.ReleaseError) as caught:
            dr.tag_runs("v1.32.0", COMMIT, gh)
        message = str(caught.exception)
        self.assertIn("Build Linux Debian package: in_progress", message)
        self.assertIn("Build macOS DMGs: completed failure", message)
        self.assertIn("Build Intel Mac Monterey DMG: no run for v1.32.0", message)
        self.assertNotIn("Tests", message)


class DownloadedFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.downloads = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.downloads)
        for name, folder in dr.release_files("1.32.0").items():
            path = self.downloads / "41" / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        other = self.downloads / "42" / dr.OTHER_DEB_BUILD / "local-password_1.32.0_all.deb"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"other")

    def test_each_published_file_comes_from_its_own_build(self) -> None:
        for name, folder in dr.release_files("1.32.0").items():
            with self.subTest(name=name):
                self.assertEqual(dr.find_one(self.downloads, folder, name).read_bytes(), name.encode())
        self.assertEqual(dr.find_one(self.downloads, dr.OTHER_DEB_BUILD, "local-password_1.32.0_all.deb").read_bytes(), b"other")
        with self.assertRaises(dr.ReleaseError):
            dr.find_one(self.downloads, "LocalPassword-windows", "missing.zip")

    def test_reports_must_pass_and_match_the_version(self) -> None:
        report(self.downloads / "41" / "LocalPassword-macos15-arm64", "smoke-test.json", result="passed")
        report(self.downloads / "41" / "LocalPassword-macos15-arm64", "bundle-verification.json",
               private_file_scan="passed", bundle_signature_integrity="passed (ad-hoc, not notarized)")
        self.assertEqual(len(dr.check_reports(self.downloads, "1.32.0")), 2)
        report(self.downloads / "41" / "LocalPassword-macos12-x86_64", "smoke-test.json", result="failed")
        with self.assertRaises(dr.ReleaseError):
            dr.check_reports(self.downloads, "1.32.0")

    def test_a_report_for_another_version_is_refused(self) -> None:
        folder = self.downloads / "41" / "LocalPassword-macos15-arm64"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "smoke-test.json").write_text(json.dumps({"version": "1.31.10", "result": "passed"}), encoding="utf-8")
        with self.assertRaises(dr.ReleaseError):
            dr.check_reports(self.downloads, "1.32.0")

    def test_no_reports_at_all_is_refused(self) -> None:
        with self.assertRaises(dr.ReleaseError):
            dr.check_reports(self.downloads, "1.32.0")

    def test_checksums_use_the_sha256sum_format(self) -> None:
        folder = self.downloads / "41" / "LocalPassword-windows"
        sums = dr.write_sums(folder, ["LocalPassword-windows.zip"])
        digest = hashlib.sha256(b"LocalPassword-windows.zip").hexdigest()
        self.assertEqual(sums.read_text(encoding="utf-8"), f"{digest}  LocalPassword-windows.zip\n")

    def test_attestation_must_name_the_tag_commit(self) -> None:
        def gh(*command):
            self.assertIn("--source-ref", command)
            self.assertEqual(command[command.index("--source-ref") + 1], "refs/tags/v1.32.0")
            self.assertIn("--deny-self-hosted-runners", command)
            return json.dumps([{"verificationResult": {"signature": {"certificate": {"sourceRepositoryDigest": digest}}}}])

        path = self.downloads / "x.zip"
        digest = COMMIT
        dr.check_attestation(path, "v1.32.0", COMMIT, gh)
        digest = "0" * 40
        with self.assertRaises(dr.ReleaseError):
            dr.check_attestation(path, "v1.32.0", COMMIT, gh)


class AddApkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.apk = self.folder / "app-release.apk"
        self.apk.write_bytes(b"apk")
        self.uploaded: dict[str, str] = {}

    def gh(self, digest: str, draft: bool = True):
        def run(*command):
            if command[1] == "verify":
                return f"Signer #1 certificate SHA-256 digest: {digest}\n"
            if command[:3] == ("gh", "release", "view"):
                return "true\n" if draft else "false\n"
            if command[:3] == ("gh", "release", "download"):
                target = Path(command[command.index("--dir") + 1])
                (target / dr.SUMS).write_text("aa  LocalPassword-windows.zip\nbb  local-password_1.32.0_all.deb\n", encoding="utf-8")
                return ""
            if command[:3] == ("gh", "release", "upload"):
                self.assertIn("--clobber", command)
                for path in command[-2:]:
                    self.uploaded[Path(path).name] = Path(path).read_bytes().decode()
                return ""
            raise AssertionError(command)
        return run

    def test_a_correctly_signed_apk_is_attached_with_its_checksum(self) -> None:
        with patch.object(dr, "apksigner", return_value="apksigner"), contextlib.redirect_stdout(io.StringIO()):
            dr.add_apk("v1.32.0", self.apk, self.gh(dr.APK_CERT_SHA256))
        self.assertEqual(self.uploaded["LocalPassword-1.32.0-android.apk"], "apk")
        self.assertEqual(self.uploaded[dr.SUMS], (
            f"{hashlib.sha256(b'apk').hexdigest()}  LocalPassword-1.32.0-android.apk\n"
            "aa  LocalPassword-windows.zip\n"
            "bb  local-password_1.32.0_all.deb\n"
        ))

    def test_an_apk_signed_with_another_key_is_refused(self) -> None:
        with patch.object(dr, "apksigner", return_value="apksigner"), self.assertRaises(dr.ReleaseError):
            dr.add_apk("v1.32.0", self.apk, self.gh("0" * 64))
        self.assertEqual(self.uploaded, {})

    def test_a_published_release_is_left_alone(self) -> None:
        with patch.object(dr, "apksigner", return_value="apksigner"), self.assertRaises(dr.ReleaseError):
            dr.add_apk("v1.32.0", self.apk, self.gh(dr.APK_CERT_SHA256, draft=False))
        self.assertEqual(self.uploaded, {})


if __name__ == "__main__":
    unittest.main()
