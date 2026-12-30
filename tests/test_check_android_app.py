"""The check that a built Android app fits the Android it runs on (tools/check_android_app.py)."""

import contextlib
import io
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import check_android_app


def dex(classes: dict[str, int], uses: list[tuple[str, str, tuple[str, ...], str]]) -> bytes:
    """A classes.dex with these classes (and how many methods each has) and these method calls."""
    names = {part for owner, name, parameters, returns in uses for part in (owner, name, returns, *parameters)}
    strings = sorted(names | set(classes) | {"V"})
    place = {text: index for index, text in enumerate(strings)}
    protos = sorted({(parameters, returns) for _, _, parameters, returns in uses})
    tables: list[bytes] = []
    at = 0x70 + 4 * len(strings) * 2 + 12 * len(protos) + 8 * len(uses) + 32 * len(classes)

    def add(piece: bytes) -> int:
        nonlocal at
        start = at
        piece += b"\0" * (-len(piece) % 4)
        tables.append(piece)
        at += len(piece)
        return start

    texts = [add(bytes([len(text)]) + text.encode() + b"\0") for text in strings]
    lists = {p: add(struct.pack("<I", len(p)) + b"".join(struct.pack("<H", place[t]) for t in p)) for p, _ in protos if p}
    sizes = {name: add(bytes([0, 0, count, 0])) if count else 0 for name, count in classes.items()}
    body = b"".join(struct.pack("<I", offset) for offset in texts)
    types_at = 0x70 + len(body)
    body += b"".join(struct.pack("<I", index) for index in range(len(strings)))  # Every string is also a type here.
    protos_at = 0x70 + len(body)
    body += b"".join(struct.pack("<3I", 0, place[returns], lists.get(parameters, 0)) for parameters, returns in protos)
    methods_at = 0x70 + len(body)
    for owner, name, parameters, returns in uses:
        body += struct.pack("<HHI", place[owner], protos.index((parameters, returns)), place[name])
    classes_at = 0x70 + len(body)
    for name in classes:
        body += struct.pack("<8I", place[name], 1, 0xFFFFFFFF, 0, 0xFFFFFFFF, 0, sizes[name], 0)
    counts = (len(strings), 0x70, len(strings), types_at, len(protos), protos_at, 0, 0, len(uses), methods_at, len(classes), classes_at)
    head = b"dex\n039\0" + b"\0" * 48 + struct.pack("<12I", *counts)
    return head + b"\0" * (0x70 - len(head)) + body + b"".join(tables)


def java_class(name: str, parent: str, methods: list[tuple[str, str]]) -> bytes:
    """A .class file with these methods."""
    texts = [name, parent, *(part for method in methods for part in method)]
    pool = b"".join(b"\x01" + struct.pack(">H", len(text)) + text.encode() for text in texts)
    pool += b"\x07" + struct.pack(">H", 1) + b"\x07" + struct.pack(">H", 2)
    own = len(texts) + 1
    out = struct.pack(">IHHH", 0xCAFEBABE, 0, 61, len(texts) + 3) + pool
    out += struct.pack(">4H", 1, own, own + 1 if parent else 0, 0) + struct.pack(">H", 0) + struct.pack(">H", len(methods))
    for index in range(len(methods)):
        out += struct.pack(">4H", 1, 3 + 2 * index, 4 + 2 * index, 0)
    return out + struct.pack(">H", 0)


class CheckAndroidAppTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.jar = self.folder / "android.jar"
        put = "(Ljava/lang/String;Ljava/lang/Object;)Lorg/json/JSONObject;"
        with zipfile.ZipFile(self.jar, "w") as jar:
            jar.writestr("java/lang/Object.class", java_class("java/lang/Object", "", [("toString", "()Ljava/lang/String;")]))
            jar.writestr("org/json/JSONObject.class", java_class("org/json/JSONObject", "java/lang/Object", [("put", put)]))
            jar.writestr("android/os/OutcomeReceiver.class", java_class("android/os/OutcomeReceiver", "java/lang/Object", []))

    def check(self, classes: dict[str, int], uses: list[tuple[str, str, tuple[str, ...], str]]) -> list[str]:
        with zipfile.ZipFile(self.jar) as jar:
            return check_android_app.problems([check_android_app.Dex(dex(classes, uses))], check_android_app.Android(jar))

    def test_a_call_android_has_is_fine(self) -> None:
        self.assertEqual(self.check({"Lapp/localpassword/Vault;": 3}, [
            ("Lorg/json/JSONObject;", "put", ("Ljava/lang/String;", "Ljava/lang/Object;"), "Lorg/json/JSONObject;"),
            ("Lorg/json/JSONObject;", "toString", (), "Ljava/lang/String;"),  # From the class above it.
            ("Lapp/localpassword/Vault;", "anything", (), "V"),
        ]), [])

    def test_the_crash_of_1_36_0_to_1_40_0_is_found(self) -> None:
        # R8 had swapped the parameters of the app's own copy and dropped what it returns.
        found = self.check({"Lorg/json/JSONObject;": 40}, [
            ("Lorg/json/JSONObject;", "put", ("Ljava/lang/Object;", "Ljava/lang/String;"), "V"),
        ])
        self.assertEqual(found, [
            "The app brings its own copy of Android's class org.json.JSONObject.",
            "The app uses org.json.JSONObject.put(Ljava/lang/Object;Ljava/lang/String;)V, which Android does not have.",
        ])

    def test_an_empty_stand_in_for_a_newer_class_is_fine(self) -> None:
        self.assertEqual(self.check({"Landroid/os/OutcomeReceiver;": 1}, [
            ("Landroid/os/OutcomeReceiver;", "<clinit>", (), "V"),
        ]), [])

    def test_an_app_without_code_is_refused(self) -> None:
        empty = self.folder / "empty.apk"
        with zipfile.ZipFile(empty, "w") as app:
            app.writestr("AndroidManifest.xml", "")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check_android_app.main([str(empty), str(self.jar)]), 2)

    def test_no_library_android_already_has_goes_into_the_app(self) -> None:
        for module in ("app", "vault"):
            text = (ROOT / f"android/{module}/build.gradle.kts").read_text(encoding="utf-8")
            for line in text.splitlines():
                if "org.json:json" in line:
                    with self.subTest(module=module):
                        self.assertRegex(line.strip(), r"^(compileOnly|testImplementation)\(")


if __name__ == "__main__":
    unittest.main()
