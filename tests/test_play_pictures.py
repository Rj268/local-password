"""tools/play_pictures.py: the Google Play API calls that replace the store pictures."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import play_pictures as pp  # noqa: E402

KEY = {"token_uri": "https://oauth2.example.test/token"}


class PlayPicturesTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.gradle = folder / "build.gradle.kts"
        self.gradle.write_text('        versionName = "1.39.0"\n', encoding="utf-8")
        self.root = folder / "listings"
        for language in ("en-US", "es-419"):
            phone = self.root / language / "images/phoneScreenshots"
            phone.mkdir(parents=True)
            for number in (1, 2, 10):
                (phone / f"{number}.png").write_bytes(f"{language} {number}".encode())
            (phone.parent / "featureGraphic.png").write_bytes(f"{language} graphic".encode())
            (phone.parent / "icon.png").write_bytes(b"icon")
        # What Play shows now: the same graphics, older phone pictures.
        self.live = {
            (language, "featureGraphic"): [f"{language} graphic".encode()] for language in ("en-US", "es-419")
        } | {(language, "phoneScreenshots"): [b"old"] for language in ("en-US", "es-419")}
        self.languages = ["en-US", "es-419"]
        self.errors: dict[str, tuple[int, str]] = {}
        self.calls: list[str] = []
        patcher = mock.patch.object(pp, "access_token", return_value="test-token")
        self.sign_in = patcher.start()
        self.addCleanup(patcher.stop)

    def play(self, method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, bytes]:
        self.assertEqual(headers["Authorization"], "Bearer test-token")
        path = url.split("/applications/app.localpassword", 1)[1]
        self.calls.append(f"{method} {path}")
        if f"{method} {path}" in self.errors:
            status, message = self.errors[f"{method} {path}"]
            return status, json.dumps({"error": {"message": message}}).encode()
        if (method, path) == ("POST", "/edits"):
            return 200, b'{"id": "e1"}'
        if (method, path) == ("DELETE", "/edits/e1") or path.startswith("/edits/e1:commit?"):
            return 200, b""
        if (method, path) == ("GET", "/edits/e1/listings"):
            return 200, json.dumps({"listings": [{"language": name} for name in self.languages]}).encode()
        language, kind = path.removeprefix("/edits/e1/listings/").removesuffix("?uploadType=media").split("/")
        if method == "GET":
            images = [{"sha256": hashlib.sha256(data).hexdigest()} for data in self.live.get((language, kind), [])]
            return 200, json.dumps({"images": images}).encode()
        if method == "DELETE":
            self.live[language, kind] = []
            return 204, b""
        self.assertIn("/upload/androidpublisher/", url)
        self.assertEqual(headers["Content-Type"], "image/png")
        self.live[language, kind].append(body)
        return 200, b"{}"

    def run_upload(self, published: str = "v1.39.0") -> str:
        return pp.upload(published, KEY, self.play, self.root, self.gradle, now=lambda: 1_800_000_000)

    def test_only_changed_sets_are_replaced_in_listing_order(self) -> None:
        message = self.run_upload()
        for language in ("en-US", "es-419"):
            self.assertEqual(self.live[language, "phoneScreenshots"],
                             [f"{language} {number}".encode() for number in (1, 2, 10)])
        self.assertFalse([call for call in self.calls if "featureGraphic" in call and not call.startswith("GET")])
        self.assertFalse([call for call in self.calls if "icon" in call or "tracks" in call])
        self.assertEqual(self.calls[-1], "POST /edits/e1:commit?changesInReviewBehavior=ERROR_IF_IN_REVIEW")
        self.assertIn("en-US phoneScreenshots (3), es-419 phoneScreenshots (3)", message)

    def test_a_second_run_changes_nothing(self) -> None:
        self.run_upload()
        self.calls.clear()
        self.assertIn("nothing changed", self.run_upload())
        self.assertEqual(self.calls[-1], "DELETE /edits/e1")
        self.assertFalse([call for call in self.calls if "commit" in call])

    def test_pictures_of_an_unpublished_version_are_refused_before_signing_in(self) -> None:
        for published in ("v1.38.0", ""):
            with self.subTest(published=published), self.assertRaisesRegex(pp.PlayError, "Publish 1.39.0 first"):
                self.run_upload(published)
        self.sign_in.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_a_missing_permission_names_it_and_discards_the_edit(self) -> None:
        self.errors["DELETE /edits/e1/listings/en-US/phoneScreenshots"] = (403, "The caller does not have permission")
        with self.assertRaisesRegex(pp.PlayError, "Manage store presence"):
            self.run_upload()
        self.assertEqual(self.calls[-1], "DELETE /edits/e1")

    def test_a_review_under_way_is_left_alone(self) -> None:
        self.errors["POST /edits/e1:commit?changesInReviewBehavior=ERROR_IF_IN_REVIEW"] = (400, "Changes are in review.")
        with self.assertRaisesRegex(pp.PlayError, "Nothing changed on Play"):
            self.run_upload()
        self.assertEqual(self.calls[-1], "DELETE /edits/e1")

    def test_play_asking_for_a_manual_review_request_is_reported(self) -> None:
        commit = "POST /edits/e1:commit?changesInReviewBehavior=ERROR_IF_IN_REVIEW"
        self.errors[commit] = (400, "Please set the query parameter changesNotSentForReview to true.")
        self.assertIn("Send for review", self.run_upload())
        self.assertEqual(self.calls[-1], f"{commit}&changesNotSentForReview=true")

    def test_a_language_missing_from_the_listing_stops_it(self) -> None:
        self.languages = ["en-US"]
        with self.assertRaisesRegex(pp.PlayError, "no es-419 translation"):
            self.run_upload()
        self.assertEqual(self.calls[-1], "DELETE /edits/e1")

    def test_more_pictures_than_play_takes_are_refused(self) -> None:
        for number in range(11, 18):
            (self.root / "en-US/images/phoneScreenshots" / f"{number}.png").write_bytes(b"x")
        with self.assertRaisesRegex(pp.PlayError, "at most 8"):
            self.run_upload()
        self.assertEqual(self.calls, [])


class CheckoutTests(unittest.TestCase):
    def test_the_real_pictures_are_all_found(self) -> None:
        kinds = (*pp.SCREENSHOTS, "featureGraphic")
        self.assertEqual({key: len(files) for key, files in pp.pictures().items()},
                         {(language, kind): 1 if kind == "featureGraphic" else 6
                          for language in ("en-US", "es-419") for kind in kinds})
        self.assertRegex(pp.checkout_version(), r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
