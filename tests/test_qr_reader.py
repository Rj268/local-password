"""The QR code reader: every kind of code a website or Google Authenticator shows, and damaged pictures."""

from __future__ import annotations

import json
import math
import random
import unittest
from pathlib import Path

import qr_reader

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "qr_codes.json").read_text(encoding="utf-8"))["codes"]
LINK = next(code for code in FIXTURES if code["text"].startswith("otpauth://") and code["level"] == "M")


def modules(code: dict) -> list[list[bool]]:
    size = code["version"] * 4 + 17
    return [[bool(int(row, 16) >> (size - 1 - column) & 1) for column in range(size)] for row in code["rows"]]


def picture(grid: list[list[bool]], scale: float = 4, *, angle: float = 0, dark: int = 20, light: int = 235,
            lean: float = 0, room: int = 5) -> tuple[bytes, int, int]:
    """The code drawn on a light page: turned by [angle] degrees and leaning away by [lean]."""
    size = len(grid)
    side = int((size + 2 * room) * scale * (1.5 if angle % 90 else 1))
    turn = math.radians(angle)
    pixels = bytearray()
    for y in range(side):
        for x in range(side):
            u, v = (x + 0.5 - side / 2) / scale, (y + 0.5 - side / 2) / scale
            depth = 1 - lean * v / size
            u, v = u / depth, v / depth
            column = u * math.cos(turn) + v * math.sin(turn) + size / 2
            row = -u * math.sin(turn) + v * math.cos(turn) + size / 2
            inside = 0 <= column < size and 0 <= row < size
            pixels.append(dark if inside and grid[int(row)][int(column)] else light)
    return bytes(pixels), side, side


class ReadingTests(unittest.TestCase):
    def test_every_kind_of_code(self) -> None:
        for code in FIXTURES:
            with self.subTest(version=code["version"], level=code["level"]):
                self.assertEqual(qr_reader.read_codes(*picture(modules(code), 3)), [code["text"]])

    def test_sizes_and_turns(self) -> None:
        grid = modules(LINK)
        for scale, angle in ((2, 0), (2.6, 0), (7.3, 0), (4, 90), (4, 180), (4, 270), (5, 12), (5, 45), (5, 200)):
            with self.subTest(scale=scale, angle=angle):
                self.assertEqual(qr_reader.read_codes(*picture(grid, scale, angle=angle)), [LINK["text"]])

    def test_a_photo_taken_from_an_angle(self) -> None:
        large = next(code for code in FIXTURES if code["version"] == 22)
        for code, lean in ((LINK, 0.25), (large, 0.12)):
            with self.subTest(version=code["version"]):
                self.assertEqual(qr_reader.read_codes(*picture(modules(code), 6, angle=7, lean=lean)), [code["text"]])

    def test_light_on_dark_and_mirrored(self) -> None:
        grid = modules(LINK)
        self.assertEqual(qr_reader.read_codes(*picture(grid, dark=230, light=25)), [LINK["text"]])
        self.assertEqual(qr_reader.read_codes(*picture([row[::-1] for row in grid])), [LINK["text"]])

    def test_a_shadow_across_the_picture(self) -> None:
        grey, width, height = picture(modules(LINK), 6)
        shaded = bytes(value * (30 + 70 * (index % width) // width) // 100 for index, value in enumerate(grey))
        self.assertEqual(qr_reader.read_codes(shaded, width, height), [LINK["text"]])

    def test_damage_within_what_the_code_repairs(self) -> None:
        code = next(one for one in FIXTURES if one["level"] == "H" and one["version"] > 2)
        grid = modules(code)
        middle = len(grid) // 2
        for row in range(middle - 4, middle + 4):
            for column in range(middle - 4, middle + 4):
                grid[row][column] = False
        self.assertEqual(qr_reader.read_codes(*picture(grid)), [code["text"]])

    def test_a_code_in_a_large_screenshot_and_in_colour(self) -> None:
        small, side, _height = picture(modules(LINK), 3)
        width, height, channels = 1920, 1080, 3
        rows = [bytearray(b"\xf0\xf0\xf0" * width) for _row in range(height)]
        for y in range(side):
            for x in range(side):
                # Dark green on white: the green channel alone still tells them apart.
                shade = (0, 90, 40) if small[y * side + x] < 128 else (255, 255, 255)
                rows[300 + y][(700 + x) * 3:(700 + x) * 3 + 3] = bytes(shade)
        pixels = b"".join(bytes(row) + b"\0\0" for row in rows)
        self.assertEqual(
            qr_reader.read_pixels(pixels, width, height, width * channels + 2, channels), [LINK["text"]]
        )

    def test_two_codes_in_one_picture(self) -> None:
        first, side, height = picture(modules(LINK))
        other = next(code for code in FIXTURES if code["version"] == LINK["version"] and code is not LINK) \
            if any(code["version"] == LINK["version"] and code is not LINK for code in FIXTURES) else FIXTURES[0]
        second, second_side, second_height = picture(modules(other))
        rows = []
        for y in range(max(height, second_height)):
            for grey, width, tall in ((first, side, height), (second, second_side, second_height)):
                rows.append(grey[y * width:(y + 1) * width] if y < tall else b"\xeb" * width)
        found = qr_reader.read_codes(b"".join(rows), side + second_side, max(height, second_height))
        self.assertEqual(set(found), {LINK["text"], other["text"]})


class RefusingTests(unittest.TestCase):
    def test_pictures_without_a_code(self) -> None:
        chance = random.Random(4)
        self.assertEqual(qr_reader.read_codes(b"\xff" * 40000, 200, 200), [])
        self.assertEqual(qr_reader.read_codes(bytes(40000), 200, 200), [])
        self.assertEqual(qr_reader.read_codes(bytes(chance.randrange(256) for _ in range(40000)), 200, 200), [])

    def test_a_code_damaged_beyond_repair_is_not_guessed_at(self) -> None:
        chance = random.Random(5)
        grid = modules(LINK)
        for row in range(9, len(grid) - 9):
            for column in range(9, len(grid) - 9):
                grid[row][column] = chance.random() < 0.5
        self.assertEqual(qr_reader.read_codes(*picture(grid)), [])

    def test_any_wrong_modules_never_crash(self) -> None:
        chance = random.Random(6)
        for code in FIXTURES[:4]:
            for share in (0.02, 0.1, 0.3):
                grid = [[one ^ (chance.random() < share) for one in row] for row in modules(code)]
                self.assertIn(qr_reader.read_codes(*picture(grid, 3)), ([], [code["text"]]))

    def test_sizes_that_do_not_fit_are_refused(self) -> None:
        self.assertEqual(qr_reader.read_codes(b"", 0, 0), [])
        self.assertEqual(qr_reader.read_codes(b"\0" * 10, 100, 100), [])
        self.assertEqual(qr_reader.read_pixels(b"\0" * 10, 100_000, 100_000, 300_000, 3), [])
        self.assertEqual(qr_reader.read_pixels(b"\0" * 100, 5, 5, 5, 1), [])


if __name__ == "__main__":
    unittest.main()
