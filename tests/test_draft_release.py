"""tools/draft_release.py: which files a release takes, and the checks it runs before drafting."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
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

    def test_notes_accept_keep_a_changelog_headings(self) -> None:
        dated = NOTES.replace("## 1.32.0", "## [1.32.0] - 2026-12-02").replace("## 1.31.10", "## [1.31.10]")
        self.assertEqual(dr.notes_section(dated, "1.32.0"), "Available on GitHub.\n\n- Sync folder.")
        self.assertEqual(dr.notes_section(dated, "1.31.10"), "- Older.")
        with self.assertRaises(dr.ReleaseError):
            dr.notes_section(dated.replace("## [1.32.0] - 2026-12-02", "## [Unreleased]"), "1.32.0")
        with self.assertRaises(dr.ReleaseError):
            dr.notes_section(dated, "1.32")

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

    def assert_grouped(self, body: str, level: str) -> None:
        import re

        groups = re.findall(rf"^{level} (.+)$", body, re.M)
        self.assertEqual(groups[0], "Highlights")
        self.assertLessEqual(set(groups[1:]), {"New", "Security", "Fixes", "For developers"})
        highlights = body.split(f"{level} Highlights", 1)[1].split(f"\n{level} ", 1)[0]
        self.assertIn(highlights.count("\n- "), range(3, 6))
        self.assertNotRegex(body.split(f"{level} ", 1)[0], r"(?m)^- ", "bullets belong under a group")

    def test_unreleased_notes_open_with_highlights_then_groups(self) -> None:
        import re

        notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
        unreleased = notes.split("## [Unreleased]", 1)[1].split("\n## [", 1)[0]
        releases = re.split(r"^### (\S+)\n", unreleased, flags=re.M)[1:]
        for version, body in zip(releases[::2], releases[1::2]):
            with self.subTest(version=version):
                self.assert_grouped(body, "####")

    def test_the_current_release_opens_with_highlights_then_groups(self) -> None:
        app = (ROOT / "password_app.py").read_text(encoding="utf-8")
        version = app.split('APP_VERSION = "', 1)[1].split('"', 1)[0]
        section = dr.notes_section((ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8"), version)
        self.assert_grouped("\n" + section, "###")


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
            ("Build Linux AppImage", 15, "completed", "success"),
            ("Build macOS DMGs", 13, "completed", "success"),
            ("Build Intel Mac Monterey DMG", 14, "completed", "success"),
        )
        self.assertEqual(dr.tag_runs("v1.32.0", COMMIT, gh), {
            "Tests": 11, "Build Linux Debian package": 12, "Build Linux AppImage": 15,
            "Build macOS DMGs": 13, "Build Intel Mac Monterey DMG": 14,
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


class ReadyTests(unittest.TestCase):
    def gh(self, release: str = "missing", builds: str = "success", tag_exists: bool = True, merged: bool = True):
        def run(*command):
            if command[:2] == ("git", "merge-base"):
                self.assertEqual(command[2:], (COMMIT, "origin/main"))
                return (COMMIT if merged else "0" * 40) + "\n"
            if command[:2] == ("git", "rev-parse"):
                self.assertEqual(command[-1], "refs/tags/v1.32.0^{commit}")
                if not tag_exists:
                    raise dr.ReleaseError("git rev-parse --verify failed: fatal: Needed a single revision")
                return COMMIT + "\n"
            if command[:3] == ("gh", "run", "list"):
                return json.dumps([
                    {"name": name, "databaseId": 1, "headBranch": "v1.32.0", "status": "completed", "conclusion": builds}
                    for name in dr.BUILDS
                ])
            if command[:3] == ("gh", "release", "view"):
                if release == "missing":
                    raise dr.ReleaseError("gh release view failed: release not found")
                if release == "offline":
                    raise dr.ReleaseError("gh release view failed: error connecting to api.github.com")
                return '{"tagName": "v1.32.0"}'
            if command[:3] == ("git", "show", "v1.32.0:password_app.py"):
                return 'APP_VERSION = "1.32.0"\n'
            if command[:3] == ("git", "show", "v1.32.0:android/app/build.gradle.kts"):
                return 'versionCode = 13112\nversionName = "1.32.0"\n'
            if command[:3] == ("git", "show", "v1.32.0:RELEASE_NOTES.md"):
                return NOTES
            raise AssertionError(command)
        return run

    def quietly(self, call):
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            result = call()
        return result, printed.getvalue()

    def test_a_tag_whose_builds_passed_and_has_no_release_is_ready(self) -> None:
        for automatic in (False, True):
            with self.subTest(automatic=automatic):
                self.assertEqual(self.quietly(lambda: dr.ready("v1.32.0", automatic, self.gh()))[0], COMMIT)

    def test_the_workflow_gets_the_commit_that_was_checked(self) -> None:
        output = Path(tempfile.mkdtemp()) / "output"
        self.addCleanup(shutil.rmtree, output.parent)
        with patch.object(dr, "ready", return_value=COMMIT):
            dr.main(["ready", "v1.32.0", "--github-output", str(output)])
        self.assertEqual(output.read_text(encoding="utf-8"), f"ready=true\ntag=v1.32.0\ncommit={COMMIT}\n")
        output.unlink()
        with patch.object(dr, "ready", return_value=""):
            dr.main(["ready", "v1.32.0", "--automatic", "--github-output", str(output)])
        self.assertEqual(output.read_text(encoding="utf-8"), "ready=false\n")

    def test_a_tag_that_is_not_on_main_always_fails(self) -> None:
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out)
        gh = self.gh(merged=False)
        for automatic in (False, True):
            for call in (lambda: dr.ready("v1.32.0", automatic, gh), lambda: dr.draft("v1.32.0", out, True, None, automatic, gh)):
                with self.subTest(automatic=automatic), self.assertRaises(dr.ReleaseError) as caught:
                    call()
                self.assertIn("not on main", str(caught.exception))
                self.assertNotIsInstance(caught.exception, dr.NotReady)
        self.assertEqual(list(out.iterdir()), [])

    def test_a_tag_that_moved_after_the_android_build_is_refused(self) -> None:
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out)
        with self.assertRaises(dr.ReleaseError) as caught:
            dr.draft("v1.32.0", out, True, gh=self.gh(), built_from="f" * 40)
        self.assertIn("built from fffffff", str(caught.exception))
        self.assertEqual(list(out.iterdir()), [])

    def test_automatic_runs_wait_quietly(self) -> None:
        cases = {
            "already released": ("v1.32.0", self.gh(release="published")),
            "builds failed": ("v1.32.0", self.gh(builds="failure")),
            "no such tag": ("v1.32.0", self.gh(tag_exists=False)),
            "a branch, not a tag": ("main", self.gh()),
        }
        for case, (tag, gh) in cases.items():
            with self.subTest(case=case):
                ready, printed = self.quietly(lambda: dr.ready(tag, True, gh))
                self.assertEqual(ready, "")
                self.assertTrue(printed.startswith("Not drafting: "))
                with self.assertRaises(dr.NotReady):
                    dr.ready(tag, False, gh)

    def test_an_unexpected_error_fails_even_when_automatic(self) -> None:
        with self.assertRaises(dr.ReleaseError) as caught:
            dr.ready("v1.32.0", True, self.gh(release="offline"))
        self.assertNotIsInstance(caught.exception, dr.NotReady)

    def test_an_automatic_draft_skips_a_release_that_already_exists(self) -> None:
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out)
        result, printed = self.quietly(lambda: dr.draft("v1.32.0", out, True, automatic=True, gh=self.gh(release="draft")))
        self.assertIsNone(result)
        self.assertIn("already exists", printed)
        with self.assertRaises(dr.ReleaseError):
            dr.draft("v1.32.0", out, True, gh=self.gh(release="draft"))
        self.assertEqual(list(out.iterdir()), [])


class SigningConfigTests(unittest.TestCase):
    SECRETS = {
        "ANDROID_KEYSTORE_BASE64": "a2V5c3RvcmUgYnl0ZXM=\n",
        "ANDROID_KEYSTORE_PASSWORD": r"p@ss=w:rd\x y #!",
        "ANDROID_KEY_ALIAS": "localpassword",
        "ANDROID_KEY_PASSWORD": "second secret",
    }

    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.keystore = self.folder / "release.keystore"
        self.properties = self.folder / "keystore.properties"

    def test_values_are_escaped_for_java_properties(self) -> None:
        self.assertEqual(dr.properties_value("plain-Text_1.2"), "plain-Text_1.2")
        self.assertEqual(dr.properties_value(r"a\b=c:d #!"), r"a\\b\=c\:d\ \#\!")
        self.assertEqual(dr.properties_value(" lead\ttab\nline"), r"\ lead\ttab\nline")
        self.assertEqual(dr.properties_value("é🔒"), r"\u00E9\uD83D\uDD12")

    def test_the_keystore_and_properties_are_written_privately(self) -> None:
        dr.signing_config(self.keystore, self.properties, self.SECRETS)
        self.assertEqual(self.keystore.read_bytes(), b"keystore bytes")
        self.assertEqual(self.properties.read_text(encoding="ascii").splitlines(), [
            f"storeFile={dr.properties_value(str(self.keystore.resolve()))}",
            r"storePassword=p@ss\=w\:rd\\x\ y\ \#\!",
            "keyAlias=localpassword",
            r"keyPassword=second\ secret",
        ])
        if os.name == "posix":
            for path in (self.keystore, self.properties):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_missing_secrets_are_named_without_their_values(self) -> None:
        secrets = {**self.SECRETS, "ANDROID_KEY_ALIAS": "", "ANDROID_KEY_PASSWORD": ""}
        del secrets["ANDROID_KEYSTORE_BASE64"]
        with self.assertRaises(dr.ReleaseError) as caught:
            dr.signing_config(self.keystore, self.properties, secrets)
        message = str(caught.exception)
        for name in ("ANDROID_KEYSTORE_BASE64", "ANDROID_KEY_ALIAS", "ANDROID_KEY_PASSWORD"):
            self.assertIn(name, message)
        self.assertNotIn(self.SECRETS["ANDROID_KEYSTORE_PASSWORD"], message)
        self.assertFalse(self.keystore.exists() or self.properties.exists())

    def test_the_upload_key_comes_from_its_own_secrets(self) -> None:
        upload = {name.replace("ANDROID_", "ANDROID_UPLOAD_", 1): value for name, value in self.SECRETS.items()}
        self.assertEqual(set(upload), set(dr.UPLOAD_SIGNING_SECRETS))
        dr.signing_config(self.keystore, self.properties, {**upload, "ANDROID_UPLOAD_KEY_ALIAS": "upload"},
                          secrets=dr.UPLOAD_SIGNING_SECRETS)
        self.assertIn("keyAlias=upload", self.properties.read_text(encoding="ascii").splitlines())
        with self.assertRaises(dr.ReleaseError) as caught:
            dr.signing_config(self.keystore, self.properties, self.SECRETS, secrets=dr.UPLOAD_SIGNING_SECRETS)
        self.assertIn("ANDROID_UPLOAD_KEYSTORE_BASE64", str(caught.exception))

    def test_a_keystore_that_is_not_base64_is_refused(self) -> None:
        for value in ("abc", "!!!!"):
            with self.subTest(value=value), self.assertRaises(dr.ReleaseError):
                dr.signing_config(self.keystore, self.properties, {**self.SECRETS, "ANDROID_KEYSTORE_BASE64": value})
        self.assertFalse(self.properties.exists())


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
        self.assertEqual(sums.read_bytes(), f"{digest}  LocalPassword-windows.zip\n".encode())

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


class CheckBundleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.aab = self.folder / "app-release.aab"
        self.aab.write_bytes(b"aab")

    @staticmethod
    def keytool(digest: str):
        fingerprint = ":".join(digest[i:i + 2] for i in range(0, 64, 2)).upper()

        def run(*command):
            assert command[:3] == ("keytool", "-printcert", "-jarfile"), command
            return f"Signer #1:\n\nCertificate fingerprints:\n\t SHA1: 00:11\n\t SHA256: {fingerprint}\n"
        return run

    def test_the_bundle_must_carry_the_key_play_expects(self) -> None:
        self.assertEqual(dr.check_bundle(self.aab, True, self.keytool(dr.UPLOAD_CERT_SHA256)), "upload key")
        self.assertEqual(dr.check_bundle(self.aab, False, self.keytool(dr.APK_CERT_SHA256)), "release key")
        with self.assertRaises(dr.ReleaseError):
            dr.check_bundle(self.aab, True, self.keytool(dr.APK_CERT_SHA256))
        with self.assertRaises(dr.ReleaseError):
            dr.check_bundle(self.aab, False, self.keytool(dr.UPLOAD_CERT_SHA256))

    def test_an_unsigned_or_missing_bundle_is_refused(self) -> None:
        with self.assertRaises(dr.ReleaseError):
            dr.check_bundle(self.aab, True, lambda *command: "Not a signed jar file\n")
        with self.assertRaises(dr.ReleaseError):
            dr.check_bundle(self.folder / "missing.aab", True, self.keytool(dr.UPLOAD_CERT_SHA256))

    def test_a_path_relative_to_the_callers_folder_reaches_keytool_whole(self) -> None:
        # The workflow runs from tag/android and passes app/build/...; keytool runs from the
        # repository root, so it must be given the full path (the 1.36.0 draft failed on this).
        seen = []
        check = self.keytool(dr.UPLOAD_CERT_SHA256)

        def keytool(*command):
            seen.append(Path(command[-1]))
            return check(*command)
        previous = Path.cwd()
        os.chdir(self.folder)
        self.addCleanup(os.chdir, previous)
        self.assertEqual(dr.check_bundle(Path("app-release.aab"), True, keytool), "upload key")
        self.assertTrue(seen[0].is_absolute())
        self.assertEqual(seen[0], self.aab.resolve())

    def test_the_upload_key_is_not_the_release_key(self) -> None:
        self.assertRegex(dr.UPLOAD_CERT_SHA256, r"^[0-9a-f]{64}$")
        self.assertNotEqual(dr.UPLOAD_CERT_SHA256, dr.APK_CERT_SHA256)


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
