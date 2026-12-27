"""THIRD_PARTY_NOTICES.txt for the desktop builds, and the Android notices asset."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import third_party_notices as notices  # noqa: E402

PACMAN_INFO = """Name            : mingw-w64-ucrt-x86_64-gtk3
Version         : 3.24.49-1
Description     : GObject-based multi-platform GUI toolkit (v3) (mingw-w64)
URL             : https://www.gtk.org/
Licenses        : spdx:LGPL-2.1-or-later

Name            : mingw-w64-ucrt-x86_64-openssl
Version         : 3.5.1-1
URL             : https://www.openssl.org
Licenses        : spdx:Apache-2.0

Name            : bash
Version         : 5.2.037-2
Licenses        : spdx:GPL-3.0-or-later
"""


class NoticesToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def test_msys2_packages_of_the_environment_carry_their_licence_files(self) -> None:
        prefix = self.folder / "ucrt64"
        (prefix / "share/licenses/gtk3").mkdir(parents=True)
        (prefix / "share/licenses/gtk3/COPYING").write_text("GNU LESSER GENERAL PUBLIC LICENSE", encoding="utf-8")
        found = notices.msys2_packages(prefix, PACMAN_INFO.replace("\n", "\r\n"))
        self.assertEqual([c.name for c in found], ["mingw-w64-ucrt-x86_64-gtk3", "mingw-w64-ucrt-x86_64-openssl"])
        gtk, openssl = found
        self.assertEqual((gtk.version, gtk.license, gtk.source), ("3.24.49-1", "spdx:LGPL-2.1-or-later", "https://www.gtk.org/"))
        self.assertEqual([path.name for path in gtk.files], ["COPYING"])
        self.assertEqual(openssl.files, [])
        text = notices.render([("MSYS2 packages", found)])
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", text)
        self.assertIn("(No licence file was installed with this package.)", text)

    def test_homebrew_formulae_include_their_dependencies(self) -> None:
        kegs = {name: self.folder / name for name in ("gtk+3", "glib")}
        for keg in kegs.values():
            keg.mkdir()
        (kegs["glib"] / "COPYING").write_text("glib licence", encoding="utf-8")
        (kegs["glib"] / "README").write_text("not a licence", encoding="utf-8")
        calls = []

        def runner(command: list[str]) -> str:
            calls.append(command)
            if command[1] == "deps":
                return "glib\n"
            if command[1] == "info":
                return json.dumps({"formulae": [
                    {"full_name": "glib", "license": "LGPL-2.1-or-later", "homepage": "https://gitlab.gnome.org/GNOME/glib",
                     "installed": [{"version": "2.86.0"}]},
                    {"full_name": "gtk+3", "license": "LGPL-2.0-or-later", "homepage": "https://gtk.org/",
                     "installed": [{"version": "3.24.49"}]},
                ]})
            return str(kegs[command[2]])

        found = notices.homebrew_formulae(["gtk+3"], runner)
        self.assertEqual([(c.name, c.version) for c in found], [("glib", "2.86.0"), ("gtk+3", "3.24.49")])
        self.assertEqual([path.name for path in found[0].files], ["COPYING"])
        self.assertEqual(calls[0], ["brew", "deps", "--installed", "--union", "gtk+3"])

    def test_the_build_environment_lists_python_and_its_packages(self) -> None:
        out = self.folder / "THIRD_PARTY_NOTICES.txt"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(notices.main([str(out)]), 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("Python runtime", text)
        self.assertIn("MIT License (LICENSE)", text)
        self.assertIn("CC BY 3.0 US", text)
        self.assertIn("common_words.LICENSE.txt", text)


class BuildsShipNoticesTests(unittest.TestCase):
    def test_windows_and_macos_builds_write_and_bundle_the_notices(self) -> None:
        windows = (ROOT / "packaging/windows/build.sh").read_text(encoding="utf-8")
        self.assertIn("tools/third_party_notices.py", windows)
        self.assertIn("--pacman-info", windows)
        self.assertIn('test -s "$DEST/THIRD_PARTY_NOTICES.txt"', windows)
        macos = (ROOT / "packaging/macos/build.sh").read_text(encoding="utf-8")
        self.assertIn("tools/third_party_notices.py", macos)
        self.assertIn("--homebrew", macos)
        self.assertIn("THIRD_PARTY_NOTICES.txt", (ROOT / "packaging/macos/LocalPassword.spec").read_text(encoding="utf-8"))

    def test_android_notices_name_every_library_the_app_ships(self) -> None:
        text = (ROOT / "android/app/src/main/assets/third_party_notices.txt").read_text(encoding="utf-8")
        gradle = "\n".join((ROOT / f"android/{module}/build.gradle.kts").read_text(encoding="utf-8") for module in ("app", "vault"))
        shipped = re.findall(r'^\s*implementation\((?:platform\()?"([\w.-]+):([\w.-]+)', gradle, re.M)
        self.assertGreater(len(shipped), 5)
        for group, artifact in shipped:
            with self.subTest(library=f"{group}:{artifact}"):
                self.assertIn(f"{group}:{artifact}", text)
        for licence in ("Apache License", "Version 2.0", "Bouncy Castle", "Public Domain", "CC BY 3.0", "Mozilla Public License"):
            self.assertIn(licence, text)
        self.assertIn((ROOT / "common_words.LICENSE.txt").read_text(encoding="utf-8"), text)

    def test_the_common_words_and_their_notice_ship_in_every_build(self) -> None:
        for name in ("common_words.txt", "common_words.LICENSE.txt"):
            with self.subTest(name=name):
                self.assertEqual((ROOT / name).read_bytes(),
                                 (ROOT / "android/vault/src/main/resources" / name).read_bytes())
                for build in ("packaging/build-deb.sh", "packaging/linux/verify-package.py", "packaging/windows/build.sh",
                              "packaging/macos/LocalPassword.spec", "packaging/appimage/LocalPassword.spec",
                              "extensions/build_native_host.py", "ios/LocalPasswordKit/Package.swift"):
                    self.assertIn(name, (ROOT / build).read_text(encoding="utf-8"), build)


if __name__ == "__main__":
    unittest.main()
