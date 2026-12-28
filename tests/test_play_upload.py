"""tools/play_upload.py: the Google Play API calls that put a bundle on a testing track."""

from __future__ import annotations

import base64
import functools
import json
import shutil
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
except ImportError:  # The Windows and macOS build environments do not ship cryptography for this script.
    rsa = None

import play_upload as pu  # noqa: E402

TOKEN_URI = "https://oauth2.example.test/token"
FILES = {
    "v1.32.0:password_app.py": 'APP_VERSION = "1.32.0"\n',
    "v1.32.0:android/app/build.gradle.kts": 'versionCode = 13112\nversionName = "1.32.0"\n',
}


def git(*command: str) -> str:
    return FILES[command[2]]


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@unittest.skipUnless(rsa, "cryptography is not installed")
class PlayUploadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.public = private.public_key()
        cls.key = {
            "type": "service_account",
            "client_email": "uploader@local-password.iam.gserviceaccount.example",
            "private_key_id": "test-key-id",
            "private_key": private.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            ).decode(),
            "token_uri": TOKEN_URI,
        }

    def setUp(self) -> None:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.aab = folder / "app-release.aab"
        self.aab.write_bytes(b"bundle bytes")
        for locale, notes in (("en-US", "Notes"), ("es-419", "Notas")):
            (folder / locale / "changelogs").mkdir(parents=True)
            (folder / locale / "changelogs/13112.txt").write_text(notes + "\n", encoding="utf-8")
        reader = patch.object(pu, "release_notes", functools.partial(pu.release_notes, root=folder))
        reader.start()
        self.addCleanup(reader.stop)
        self.calls: list[tuple[str, str, dict, bytes | None]] = []
        self.tracks = [{"track": "alpha", "releases": [{"versionCodes": ["13111"], "status": "completed"}]},
                       {"track": "production", "releases": []}]
        self.bundles: list[dict] = []
        self.commit_needs_flag = False
        self.uploaded_code = 13112

    def play(self, method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, bytes]:
        self.calls.append((method, url, headers, body))
        if url == TOKEN_URI:
            form = urllib.parse.parse_qs(body.decode())
            header, claims, signature = form["assertion"][0].split(".")
            self.public.verify(unb64(signature), f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
            self.claims = json.loads(unb64(claims))
            return 200, b'{"access_token": "test-token", "expires_in": 3600}'
        self.assertEqual(headers["Authorization"], "Bearer test-token")
        path = url.split("/applications/app.localpassword", 1)[1]
        if (method, path) == ("POST", "/edits"):
            return 200, b'{"id": "edit-1"}'
        if (method, path) == ("GET", "/edits/edit-1/tracks"):
            return 200, json.dumps({"tracks": self.tracks}).encode()
        if (method, path) == ("GET", "/edits/edit-1/bundles"):
            return 200, json.dumps({"bundles": self.bundles}).encode()
        if (method, path) == ("POST", "/edits/edit-1/bundles?uploadType=media"):
            self.assertEqual(headers["Content-Type"], "application/octet-stream")
            return 200, json.dumps({"versionCode": self.uploaded_code}).encode()
        if method == "PUT" and path.startswith("/edits/edit-1/tracks/"):
            return 200, body
        if (method, path) == ("POST", "/edits/edit-1:commit") and self.commit_needs_flag:
            return 400, json.dumps({"error": {"message": "Changes cannot be sent for review automatically. "
                                              "Please set the query parameter changesNotSentForReview to true."}}).encode()
        if (method, path) in (("POST", "/edits/edit-1:commit"), ("POST", "/edits/edit-1:commit?changesNotSentForReview=true")):
            return 200, b'{"id": "edit-1"}'
        if (method, path) == ("DELETE", "/edits/edit-1"):
            return 204, b""
        raise AssertionError((method, path))

    def run_upload(self, track: str = "alpha") -> str:
        return pu.upload("v1.32.0", self.aab, track, self.key, self.play, git, now=lambda: 1_800_000_000)

    def paths(self) -> list[str]:
        return [f"{m} {u.split('/applications/app.localpassword', 1)[-1]}" for m, u, _, _ in self.calls[1:]]

    def test_a_new_version_is_uploaded_and_put_on_the_track(self) -> None:
        message = self.run_upload()
        self.assertEqual(self.paths(), [
            "POST /edits", "GET /edits/edit-1/tracks", "GET /edits/edit-1/bundles",
            "POST /edits/edit-1/bundles?uploadType=media", "PUT /edits/edit-1/tracks/alpha", "POST /edits/edit-1:commit",
        ])
        self.assertEqual(self.claims["iss"], self.key["client_email"])
        self.assertEqual(self.claims["scope"], "https://www.googleapis.com/auth/androidpublisher")
        self.assertEqual(self.claims["aud"], TOKEN_URI)
        self.assertEqual(self.claims["exp"] - self.claims["iat"], 3600)
        self.assertEqual(self.calls[4][3], b"bundle bytes")
        release = json.loads(self.calls[5][3])["releases"]
        self.assertEqual(len(release), 1)
        self.assertEqual(release[0]["name"], "1.32.0")
        self.assertEqual(release[0]["versionCodes"], ["13112"])
        self.assertEqual(release[0]["status"], "completed")
        languages = {note["language"]: note["text"] for note in release[0]["releaseNotes"]}
        self.assertEqual(languages, {"en-US": "Notes", "es-419": "Notas"})
        self.assertIn("1.32.0 (13112) on the alpha track", message)

    def test_a_version_already_on_the_track_changes_nothing(self) -> None:
        self.tracks[0]["releases"] = [{"versionCodes": ["13112"], "status": "inProgress"}]
        message = self.run_upload()
        self.assertEqual(self.paths(), ["POST /edits", "GET /edits/edit-1/tracks", "DELETE /edits/edit-1"])
        self.assertIn("already has version code 13112", message)

    def test_a_bundle_uploaded_by_hand_is_reused(self) -> None:
        self.bundles = [{"versionCode": 13112}]
        self.run_upload()
        self.assertNotIn("POST /edits/edit-1/bundles?uploadType=media", self.paths())
        self.assertIn("PUT /edits/edit-1/tracks/alpha", self.paths())

    def test_play_asking_for_a_manual_review_request_is_reported(self) -> None:
        self.commit_needs_flag = True
        message = self.run_upload()
        self.assertEqual(self.paths()[-2:], ["POST /edits/edit-1:commit", "POST /edits/edit-1:commit?changesNotSentForReview=true"])
        self.assertIn("Send for review", message)

    def test_an_unknown_track_names_the_real_ones_and_discards_the_edit(self) -> None:
        with self.assertRaises(pu.PlayError) as caught:
            self.run_upload("beta-testers")
        self.assertIn("alpha, production", str(caught.exception))
        self.assertEqual(self.paths()[-1], "DELETE /edits/edit-1")

    def test_a_bundle_with_another_version_code_is_not_released(self) -> None:
        self.uploaded_code = 13111
        with self.assertRaises(pu.PlayError):
            self.run_upload()
        self.assertNotIn("PUT /edits/edit-1/tracks/alpha", self.paths())
        self.assertEqual(self.paths()[-1], "DELETE /edits/edit-1")

    def test_production_is_refused_before_signing_in(self) -> None:
        with self.assertRaises(pu.PlayError):
            self.run_upload("production")
        self.assertEqual(self.calls, [])

    def test_a_refused_sign_in_reports_google_reason_without_the_key(self) -> None:
        def refuse(method, url, headers, body):
            return 400, b'{"error": "invalid_grant", "error_description": "Invalid JWT Signature."}'

        with self.assertRaises(pu.PlayError) as caught:
            pu.upload("v1.32.0", self.aab, "alpha", self.key, refuse, git)
        self.assertIn("Invalid JWT Signature.", str(caught.exception))
        self.assertNotIn("PRIVATE KEY", str(caught.exception))


class ServiceAccountTests(unittest.TestCase):
    def test_missing_or_wrong_keys_are_explained_without_echoing_them(self) -> None:
        for text in (None, "", "not json", '{"type": "authorized_user"}', '["service_account"]'):
            with self.subTest(text=text), self.assertRaises(pu.PlayError) as caught:
                pu.service_account(text)
            if text:
                self.assertNotIn(text, str(caught.exception))

    def test_release_notes_need_english(self) -> None:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / "es-419/changelogs").mkdir(parents=True)
        (folder / "es-419/changelogs/13112.txt").write_text("Notas\n", encoding="utf-8")
        with self.assertRaises(pu.PlayError):
            pu.release_notes(13112, folder)
        (folder / "en-US/changelogs").mkdir(parents=True)
        (folder / "en-US/changelogs/13112.txt").write_text("Notes\n", encoding="utf-8")
        self.assertEqual(pu.release_notes(13112, folder),
                         [{"language": "en-US", "text": "Notes"}, {"language": "es-419", "text": "Notas"}])
        self.assertTrue(list(pu.CHANGELOGS.glob("en-US/changelogs/*.txt")), "the folder a release reads")


if __name__ == "__main__":
    unittest.main()
