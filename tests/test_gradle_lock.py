"""The Android build accepts only the plugin and library files listed with their SHA-256."""

from __future__ import annotations

import hashlib
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import lock_gradle_packages  # noqa: E402

LISTED = lock_gradle_packages.METADATA.read_text(encoding="utf-8")
SPACE = "{https://schema.gradle.org/dependency-verification}"


class GradleLockTests(unittest.TestCase):
    def test_every_file_has_a_sum_and_only_documentation_is_exempt(self) -> None:
        root = ET.fromstring(LISTED)
        self.assertEqual(root.findtext(f"{SPACE}configuration/{SPACE}verify-metadata"), "true")
        exempt = [trust.attrib["file"] for trust in root.iter(f"{SPACE}trust")]
        self.assertEqual(exempt, [".*-javadoc[.]jar", ".*-sources[.]jar"])
        artifacts = list(root.iter(f"{SPACE}artifact"))
        self.assertGreater(len(artifacts), 500)
        for artifact in artifacts:
            self.assertEqual([child.tag for child in artifact], [f"{SPACE}sha256"], artifact.attrib["name"])
            self.assertRegex(artifact[0].attrib["value"], r"^[0-9a-f]{64}$")
        self.assertEqual(len(lock_gradle_packages.files(LISTED)), len(artifacts))

    def test_the_plugins_in_the_build_file_are_listed(self) -> None:
        listed = {(group, version) for group, _name, version, _file in lock_gradle_packages.files(LISTED)}
        build = (ROOT / "android/build.gradle.kts").read_text(encoding="utf-8")
        plugins = lock_gradle_packages.re.findall(r'id\("([\w.]+)"\) version "([^"]+)"', build)
        self.assertGreater(len(plugins), 2)
        for plugin in plugins:
            self.assertIn(plugin, listed, "run python3 tools/lock_gradle_packages.py")

    def test_aapt2_is_listed_for_every_system(self) -> None:
        entry = LISTED[LISTED.index('<component group="com.android.tools.build" name="aapt2" '):]
        entry = entry[:entry.index("</component>")]
        for system in ("linux", "osx", "windows"):
            self.assertIn(f"-{system}.jar", entry)
        # A build on one system lists only its own; the others are downloaded.
        one = lock_gradle_packages.re.sub(r' *<artifact name="aapt2-[\w.-]+-(osx|windows)\.jar">.*?</artifact>\n', "", LISTED,
                                          flags=lock_gradle_packages.re.S)
        asked: list[str] = []

        def fetch(url: str) -> bytes:
            asked.append(url)
            return url.encode()

        text = lock_gradle_packages.with_every_system(one, fetch)
        self.assertEqual([url.rsplit("-", 1)[1] for url in asked], ["osx.jar", "windows.jar"])
        for url in asked:
            self.assertTrue(url.startswith("https://dl.google.com/"))
            self.assertIn(hashlib.sha256(url.encode()).hexdigest(), text)
        self.assertEqual(lock_gradle_packages.with_every_system(LISTED, fetch), LISTED)

    def test_a_file_that_changed_under_the_same_version_is_named(self) -> None:
        (group, name, version, file), digest = next(iter(lock_gradle_packages.files(LISTED).items()))
        other = LISTED.replace(digest, "0" * 64, 1)
        self.assertEqual(lock_gradle_packages.changed_files(LISTED, other), [f"{group}:{name}:{version}:{file}"])
        newer = other.replace(f'name="{name}" version="{version}"', f'name="{name}" version="999"', 1)
        self.assertEqual(lock_gradle_packages.changed_files(LISTED, newer), [])


if __name__ == "__main__":
    unittest.main()
