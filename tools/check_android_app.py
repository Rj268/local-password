#!/usr/bin/env python3
"""Checks that a built Android app fits the Android it runs on.

    python3 tools/check_android_app.py APP.apk ANDROID.jar

ANDROID.jar is in the Android SDK (platforms/android-37.1/android.jar) and holds everything
an app may use. The check fails when

- the app brings a class Android has too. Android always uses its own, but R8 takes the copy
  for the app's own class and may change its methods and the calls to them; or
- the app calls something in an Android class that is not there.

Both mean a crash (NoSuchMethodError) as soon as that code runs. From 1.36.0 to 1.40.0 the app
brought a copy of org.json, and saving anything closed the app on every phone.
"""

from __future__ import annotations

import struct
import sys
import zipfile

NONE = 0xFFFFFFFF
# The compiler writes the types of each call into these methods, so their signatures vary.
ANY_SIGNATURE = {"java/lang/invoke/MethodHandle", "java/lang/invoke/VarHandle"}


def plain(descriptor: str) -> str:
    """Lorg/json/JSONObject; as org/json/JSONObject."""
    return descriptor[1:-1] if descriptor.startswith("L") else descriptor


class Dex:
    """A classes.dex file: the classes it defines, and every method and field its code refers to."""

    def __init__(self, data: bytes) -> None:
        if data[:4] != b"dex\n":
            raise ValueError("not a dex file")
        self.data = data
        tables = struct.unpack_from("<12I", data, 0x38)
        strings, strings_at, types, types_at, _, self.protos_at, fields, fields_at, methods, methods_at, classes, classes_at = tables
        self.strings = [self._string(offset) for offset in struct.unpack_from(f"<{strings}I", data, strings_at)]
        self.types = [self.strings[index] for index in struct.unpack_from(f"<{types}I", data, types_at)]
        self.uses: list[tuple[str, str]] = []
        for index in range(methods):
            owner, proto, name = struct.unpack_from("<HHI", data, methods_at + index * 8)
            self.uses.append((plain(self.types[owner]), self.strings[name] + self._signature(proto)))
        for index in range(fields):
            owner, kind, name = struct.unpack_from("<HHI", data, fields_at + index * 8)
            self.uses.append((plain(self.types[owner]), f"{self.strings[name]}:{self.types[kind]}"))
        # Each class, and how many methods and fields it has.
        self.classes: dict[str, int] = {}
        for index in range(classes):
            line = struct.unpack_from("<8I", data, classes_at + index * 32)
            self.classes[plain(self.types[line[0]])] = self._size(line[6])

    def _string(self, offset: int) -> str:
        while self.data[offset] & 0x80:  # Its length, which the zero byte at its end makes unnecessary.
            offset += 1
        return self.data[offset + 1 : self.data.index(0, offset + 1)].decode("utf-8", "replace")

    def _signature(self, proto: int) -> str:
        _, returns, parameters_at = struct.unpack_from("<3I", self.data, self.protos_at + proto * 12)
        parameters: tuple[int, ...] = ()
        if parameters_at:
            (count,) = struct.unpack_from("<I", self.data, parameters_at)
            parameters = struct.unpack_from(f"<{count}H", self.data, parameters_at + 4)
        return f"({''.join(self.types[index] for index in parameters)}){self.types[returns]}"

    def _size(self, offset: int) -> int:
        """How many fields and methods a class has: the first four numbers at its data."""
        total = 0
        for _ in range(4 if offset else 0):
            value = shift = 0
            while True:
                byte = self.data[offset]
                offset += 1
                value |= (byte & 0x7F) << shift
                shift += 7
                if not byte & 0x80:
                    break
            total += value
        return total


class Android:
    """What an app may use, from the SDK's android.jar."""

    def __init__(self, jar: zipfile.ZipFile) -> None:
        self.jar = jar
        self.names = {name.removesuffix(".class") for name in jar.namelist() if name.endswith(".class")}
        self.read: dict[str, tuple[set[str], list[str]]] = {}

    def has(self, name: str, member: str) -> bool:
        """Whether this class, or one it extends or implements, has the member."""
        # Every interface can be asked for what java.lang.Object has.
        waiting, seen = ["java/lang/Object", name], set()
        while waiting:
            current = waiting.pop()
            if current in seen or current not in self.names:
                continue
            seen.add(current)
            if current not in self.read:
                self.read[current] = self._class(self.jar.read(current + ".class"))
            members, above = self.read[current]
            if member in members:
                return True
            waiting += above
        return False

    @staticmethod
    def _class(data: bytes) -> tuple[set[str], list[str]]:
        """The members of a .class file and the classes above it."""
        (count,) = struct.unpack_from(">H", data, 8)
        at, index = 10, 1
        texts: dict[int, str] = {}
        links: dict[int, int] = {}
        sizes = {3: 4, 4: 4, 5: 8, 6: 8, 7: 2, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4, 15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
        while index < count:
            tag = data[at]
            if tag == 1:
                (length,) = struct.unpack_from(">H", data, at + 1)
                texts[index] = data[at + 3 : at + 3 + length].decode("utf-8", "replace")
                at += 3 + length
            else:
                if tag == 7:
                    (links[index],) = struct.unpack_from(">H", data, at + 1)
                at += 1 + sizes[tag]
            index += 2 if tag in (5, 6) else 1  # A long or double takes two places.
        _, _, parent, interfaces = struct.unpack_from(">4H", data, at)
        above = ([parent] if parent else []) + list(struct.unpack_from(f">{interfaces}H", data, at + 8))
        at += 8 + 2 * interfaces
        members = set()
        for separator in (":", ""):  # First the fields, then the methods.
            (total,) = struct.unpack_from(">H", data, at)
            at += 2
            for _ in range(total):
                _, name, kind, attributes = struct.unpack_from(">4H", data, at)
                members.add(texts[name] + separator + texts[kind])
                at += 8
                for _ in range(attributes):
                    (length,) = struct.unpack_from(">I", data, at + 2)
                    at += 6 + length
        return members, [texts[links[entry]] for entry in above]


def problems(dexes: list[Dex], android: Android) -> list[str]:
    copies: set[str] = set()
    placeholders: set[str] = set()
    for dex in dexes:
        for name, size in dex.classes.items():
            if name in android.names:
                # For a class newer than the oldest supported Android, R8 adds an empty one that only
                # says so. Android uses its own where it has it, and no call is changed.
                (placeholders if size <= 1 else copies).add(name)
    found = [f"The app brings its own copy of Android's class {name.replace('/', '.')}." for name in sorted(copies)]
    for owner, member in sorted({use for dex in dexes for use in dex.uses}):
        if owner not in android.names or owner in ANY_SIGNATURE or (owner in placeholders and member == "<clinit>()V"):
            continue
        if not android.has(owner, member):
            found.append(f"The app uses {owner.replace('/', '.')}.{member}, which Android does not have.")
    return found


def main(arguments: list[str]) -> int:
    if len(arguments) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    with zipfile.ZipFile(arguments[0]) as app:
        dexes = [Dex(app.read(name)) for name in app.namelist() if name.startswith("classes") and name.endswith(".dex")]
    if not dexes:
        print(f"{arguments[0]} has no code in it.", file=sys.stderr)
        return 2
    with zipfile.ZipFile(arguments[1]) as jar:
        found = problems(dexes, Android(jar))
    for line in found:
        print(line)
    if found:
        print(f"{len(found)} problems. The app would crash where it uses these; see the start of tools/check_android_app.py.")
        return 1
    print(f"The app fits Android: {sum(len(dex.classes) for dex in dexes)} classes, none of Android's own, and no missing call.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
