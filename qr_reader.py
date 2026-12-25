"""Reads QR codes from a picture, with no other library and nothing sent anywhere.

The desktop app uses it for the picture or screenshot of a code that a website shows when
two-factor sign-in is turned on (docs/WEBSITE_CODES.md). Phones use their camera and the
reader that comes with the system or the app instead.

The input is a grey picture: one byte per pixel, row after row. Reading a picture someone else
made is a classic place for memory bugs, so this is plain Python on purpose. The steps follow
ISO/IEC 18004: find the three corner squares, work out the grid, sample it, undo the mask,
repair errors with Reed-Solomon, then read the text.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator
from itertools import combinations
from operator import lt

# Pictures larger than this are refused before any work is done.
MAX_PIXELS = 60_000_000
# How many possible corner squares to combine, and how many combinations to try, per picture.
_MAX_CORNERS = 14
_MAX_TRIES = 60

Point = tuple[float, float]
Corner = tuple[float, float, float]  # The middle of a corner square and its module size.

# Per version 1 to 40, for error correction levels L, M, Q and H: the repair codewords in one
# block, and the number of blocks.
_REPAIR = {
    "L": (7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28,
          28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "M": (10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26,
          26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
    "Q": (13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26, 30,
          28, 30, 30, 30, 30, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "H": (17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26, 28,
          30, 24, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
}
_BLOCKS = {
    "L": (1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8,
          8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25),
    "M": (1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16,
          17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49),
    "Q": (1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21, 20,
          23, 23, 25, 27, 29, 34, 34, 35, 38, 40, 43, 45, 48, 51, 53, 56, 59, 62, 65, 68),
    "H": (1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25, 25,
          25, 34, 30, 32, 35, 37, 40, 42, 45, 48, 51, 54, 57, 60, 63, 66, 70, 74, 77, 81),
}
_LEVELS = {1: "L", 0: "M", 3: "Q", 2: "H"}
_ALPHANUMERIC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
_MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


class _NotReadable(Exception):
    """This guess at a QR code did not work out; the next one may."""


def _format_code(data: int) -> int:
    rest = data << 10
    for shift in range(4, -1, -1):
        if rest >> (shift + 10) & 1:
            rest ^= 0x537 << shift
    return (data << 10 | rest) ^ 0x5412


_FORMATS = {_format_code(data): data for data in range(32)}

# Powers and logarithms in the field GF(256) that QR codes repair errors in.
_POWER = [1] * 512
for _index in range(1, 512):
    _next = _POWER[_index - 1] << 1
    _POWER[_index] = _next ^ 0x11D if _next & 0x100 else _next
_LOG = [0] * 256
for _index in range(255):
    _LOG[_POWER[_index]] = _index


def _times(a: int, b: int) -> int:
    return _POWER[_LOG[a] + _LOG[b]] if a and b else 0


def _repaired(block: list[int], repair: int) -> list[int]:
    """[block]'s data codewords after fixing what its [repair] codewords allow."""
    size = len(block)

    def syndromes(words: list[int]) -> list[int]:
        found = []
        for power in range(repair):
            value = 0
            for word in words:
                value = (_POWER[_LOG[value] + power] if value else 0) ^ word
            found.append(value)
        return found

    signs = syndromes(block)
    if not any(signs):
        return block[:-repair]
    # Berlekamp-Massey: the polynomial whose roots say where the errors are (lowest power first).
    locator, previous, length, gap, scale = [1], [1], 0, 1, 1
    for step in range(repair):
        delta = signs[step]
        for index in range(1, length + 1):
            if index < len(locator):
                delta ^= _times(locator[index], signs[step - index])
        if not delta:
            gap += 1
            continue
        factor = _POWER[_LOG[delta] - _LOG[scale] + 255]
        shifted = [0] * gap + [_times(factor, value) for value in previous]
        longest = max(len(locator), len(shifted))
        updated = [(locator[i] if i < len(locator) else 0) ^ (shifted[i] if i < len(shifted) else 0)
                   for i in range(longest)]
        if 2 * length <= step:
            previous, scale, length, gap = locator, delta, step + 1 - length, 1
        else:
            gap += 1
        locator = updated
    if 2 * length > repair:
        raise _NotReadable

    def at(polynomial: list[int], log: int) -> int:
        value = 0
        for index, factor in enumerate(polynomial):
            if factor:
                value ^= _POWER[(_LOG[factor] + log * index) % 255]
        return value

    places = [place for place in range(size) if at(locator, 255 - place) == 0]
    if len(places) != length:
        raise _NotReadable
    evaluator = [0] * repair
    for i, sign in enumerate(signs):
        for j, factor in enumerate(locator):
            if i + j < repair:
                evaluator[i + j] ^= _times(sign, factor)
    slope = [factor if index % 2 == 0 else 0 for index, factor in enumerate(locator[1:])]
    fixed = list(block)
    for place in places:
        inverse = 255 - place
        below = at(slope, inverse)
        if not below:
            raise _NotReadable
        above = at(evaluator, inverse)
        if above:
            fixed[size - 1 - place] ^= _POWER[(_LOG[above] - _LOG[below] + place) % 255]
    if any(syndromes(fixed)):
        raise _NotReadable
    return fixed[:-repair]


def _alignment_places(version: int) -> list[int]:
    """Where the small alignment squares are centred, along each side."""
    if version == 1:
        return []
    count = version // 7 + 2
    step = 26 if version == 32 else (version * 4 + count * 2 + 1) // (count * 2 - 2) * 2
    return [6] + [version * 4 + 10 - step * index for index in range(count - 2, -1, -1)]


def _data_places(version: int) -> Iterator[Point]:
    """Every module that holds data, in reading order, as (column, row)."""
    size = version * 4 + 17
    taken = [[False] * size for _row in range(size)]

    def take(columns: Iterable[int], rows: Iterable[int]) -> None:
        columns = list(columns)
        for row in rows:
            for column in columns:
                taken[row][column] = True

    take(range(9), range(9))
    take(range(size - 8, size), range(9))
    take(range(9), range(size - 8, size))
    take([6], range(size))
    take(range(size), [6])
    places = _alignment_places(version)
    for row in places:
        for column in places:
            if (row, column) not in ((6, 6), (6, size - 7), (size - 7, 6)):
                take(range(column - 2, column + 3), range(row - 2, row + 3))
    if version >= 7:
        take(range(size - 11, size - 8), range(6))
        take(range(6), range(size - 11, size - 8))
    upward = True
    right = size - 1
    while right > 0:
        if right == 6:
            right = 5
        for step in range(size):
            row = size - 1 - step if upward else step
            for column in (right, right - 1):
                if not taken[row][column]:
                    yield column, row
        upward = not upward
        right -= 2


def _read_grid(grid: list[list[bool]]) -> str:
    """The text of a QR code from its modules, True for dark."""
    size = len(grid)
    version = (size - 17) // 4
    first = [(8, row) for row in (0, 1, 2, 3, 4, 5, 7, 8)] + [(column, 8) for column in (7, 5, 4, 3, 2, 1, 0)]
    second = [(size - 1 - index, 8) for index in range(8)] + [(8, size - 7 + index) for index in range(7)]
    best = (16, 0)
    for places in (first, second):
        value = sum(grid[row][column] << index for index, (column, row) in enumerate(places))
        for code, data in _FORMATS.items():
            best = min(best, ((value ^ code).bit_count(), data))
    if best[0] > 3:
        raise _NotReadable
    level, mask = _LEVELS[best[1] >> 3], _MASKS[best[1] & 7]
    words: list[int] = []
    value = count = 0
    for column, row in _data_places(version):
        column, row = int(column), int(row)
        value = value << 1 | (grid[row][column] ^ mask(column, row))
        count += 1
        if count == 8:
            words.append(value)
            value = count = 0
    repair, blocks = _REPAIR[level][version - 1], _BLOCKS[level][version - 1]
    short = len(words) // blocks - repair
    longer = len(words) % blocks
    if short < 1:
        raise _NotReadable
    lengths = [short + (index >= blocks - longer) for index in range(blocks)]
    parts: list[list[int]] = [[] for _block in range(blocks)]
    source = iter(words)
    for index in range(short + 1):
        for part, length in zip(parts, lengths):
            if index < length:
                part.append(next(source))
    for _index in range(repair):
        for part in parts:
            part.append(next(source))
    return _read_text([word for part in parts for word in _repaired(part, repair)], version)


def _read_text(words: list[int], version: int) -> str:
    bits = int.from_bytes(bytes(words), "big")
    left = len(words) * 8

    def take(count: int) -> int:
        nonlocal left
        if count > left:
            raise _NotReadable
        left -= count
        return bits >> left & ((1 << count) - 1)

    size = 0 if version < 10 else 1 if version < 27 else 2
    text: list[str] = []
    raw = bytearray()

    def flush() -> None:
        if raw:
            try:
                text.append(raw.decode("utf-8"))
            except UnicodeDecodeError:
                text.append(raw.decode("latin-1"))
            raw.clear()

    while left >= 4:
        mode = take(4)
        if mode == 0:
            break
        if mode == 4:
            raw += bytes(take(8) for _index in range(take((8, 16, 16)[size])))
            continue
        flush()
        if mode == 1:
            count = take((10, 12, 14)[size])
            while count:
                digits = min(count, 3)
                value = take((4, 7, 10)[digits - 1])
                if value >= 10 ** digits:
                    raise _NotReadable
                text.append(f"{value:0{digits}d}")
                count -= digits
        elif mode == 2:
            count = take((9, 11, 13)[size])
            while count >= 2:
                value = take(11)
                if value >= 45 * 45:
                    raise _NotReadable
                text.append(_ALPHANUMERIC[value // 45] + _ALPHANUMERIC[value % 45])
                count -= 2
            if count:
                value = take(6)
                if value >= 45:
                    raise _NotReadable
                text.append(_ALPHANUMERIC[value])
        elif mode == 7:
            # Which character set follows. Text is read as UTF-8 first, so the number is not needed.
            if not take(1):
                take(7)
            elif not take(1):
                take(14)
            else:
                take(22)
        elif mode == 3:
            take(16)  # One part of a text spread over several codes; each part is read alone.
        else:
            raise _NotReadable  # Kanji and the shop-label modes: never a sign-in code.
    flush()
    return "".join(text)


class _Picture:
    """A picture as dark (1) and light (0) pixels, row after row."""

    def __init__(self, dark: bytes, width: int, height: int) -> None:
        self.dark, self.width, self.height = dark, width, height
        self._columns: dict[int, bytes] = {}

    def row(self, y: int) -> bytes:
        return self.dark[y * self.width:(y + 1) * self.width]

    def column(self, x: int) -> bytes:
        if x not in self._columns:
            self._columns[x] = self.dark[x::self.width]
        return self._columns[x]

    def is_dark(self, x: float, y: float) -> bool:
        column, row = int(x), int(y)
        if not (0 <= column < self.width and 0 <= row < self.height):
            return False
        return bool(self.dark[row * self.width + column])


# Dark, light, dark, light, dark. The light before the first is found by the search itself.
_CORNER = re.compile(rb"(?=(?<!\x01)(\x01+)(\x00+)(\x01+)(\x00+)(\x01+))\x01+")


def _corner_like(runs: Iterable[int]) -> float:
    """The module size when [runs] has a corner square's 1:1:3:1:1 widths, else 0."""
    a, b, c, d, e = runs
    module = (a + b + c + d + e) / 7
    loose = max(module * 0.6, 1.0 if module < 3 else 0.0)
    if all(abs(run - module) <= loose for run in (a, b, d, e)) and abs(c - 3 * module) <= 1.5 * module:
        return module
    return 0.0


def _through(line: bytes, place: int) -> tuple[float, float] | None:
    """The middle and module size of the corner square that [place] on [line] is in the middle of."""
    if not (0 <= place < len(line)) or not line[place]:
        return None
    # rfind and find give -1 at the picture's edge, which the arithmetic below allows for.
    def back(end: int, value: bytes) -> int:
        return line.rfind(value, 0, max(end, 0)) + 1

    def ahead(start: int, value: bytes) -> int:
        found = line.find(value, start)
        return len(line) if found < 0 else found

    c0 = back(place, b"\x00")
    b0 = back(c0, b"\x01")
    a0 = back(b0, b"\x00")
    c1 = ahead(place, b"\x00")
    d1 = ahead(c1, b"\x01")
    e1 = ahead(d1, b"\x00")
    module = _corner_like((b0 - a0, c0 - b0, c1 - c0, d1 - c1, e1 - d1))
    return ((c0 + c1) / 2, module) if module else None


def _corners(picture: _Picture) -> list[Corner]:
    """Likely corner squares as (x, y, module size), most often seen first."""
    found: list[list[float]] = []
    step = max(1, min(picture.width, picture.height) // 700)
    for y in range(step // 2, picture.height, step):
        for match in _CORNER.finditer(picture.row(y)):
            runs = [match.end(index) - match.start(index) for index in range(1, 6)]
            if not _corner_like(runs):
                continue
            x = (match.start(3) + match.end(3)) / 2
            down = _through(picture.column(int(x)), y)
            if down is None:
                continue
            across = _through(picture.row(int(down[0])), int(x))
            if across is None:
                continue
            x, y_middle, module = across[0], down[0], (across[1] + down[1]) / 2
            if max(across[1], down[1]) > 2 * min(across[1], down[1]):
                continue
            for known in found:
                if abs(known[0] - x) <= 2 * module and abs(known[1] - y_middle) <= 2 * module:
                    seen = known[3]
                    known[0] = (known[0] * seen + x) / (seen + 1)
                    known[1] = (known[1] * seen + y_middle) / (seen + 1)
                    known[2] = (known[2] * seen + module) / (seen + 1)
                    known[3] += 1
                    break
            else:
                found.append([x, y_middle, module, 1])
    # A real corner square is crossed by about as many rows as its middle is tall.
    found.sort(key=lambda one: -min(one[3] * step / (3 * one[2]), 1.0) * 1000 - one[3])
    return [(one[0], one[1], one[2]) for one in found[:_MAX_CORNERS]]


def _groups(corners: list[Corner]) -> list[tuple[Corner, Corner, Corner]]:
    """Threes of corner squares that could belong together, best first: top left, top right, bottom left."""
    ranked = []
    for three in combinations(corners, 3):
        sizes = [one[2] for one in three]
        if max(sizes) > 1.8 * min(sizes):
            continue
        # The top left one is opposite the longest side.
        sides = [math.dist(three[(i + 1) % 3][:2], three[(i + 2) % 3][:2]) for i in range(3)]
        corner = sides.index(max(sides))
        origin, one, two = three[corner], three[(corner + 1) % 3], three[(corner + 2) % 3]
        a, b = sides[(corner + 2) % 3], sides[(corner + 1) % 3]
        module = sum(sizes) / 3
        if min(a, b) < 10 * module or max(a, b) > 1.6 * min(a, b):
            continue
        turn = (one[0] - origin[0]) * (two[1] - origin[1]) - (one[1] - origin[1]) * (two[0] - origin[0])
        if turn < 0:
            one, two = two, one
        square = abs(math.hypot(a, b) - max(sides)) / max(sides) + abs(a - b) / max(a, b)
        ranked.append((square + (max(sizes) - min(sizes)) / module, origin, one, two))
    ranked.sort(key=lambda one: one[0])
    return [(one[1], one[2], one[3]) for one in ranked[:_MAX_TRIES]]


def _projection(points: list[Point], targets: list[Point]):
    """The mapping that takes four [points] (module coordinates) to four [targets] (pixels)."""
    rows: list[list[float]] = []
    for (u, v), (x, y) in zip(points, targets):
        rows.append([u, v, 1, 0, 0, 0, -u * x, -v * x, x])
        rows.append([0, 0, 0, u, v, 1, -u * y, -v * y, y])
    for index in range(8):
        pivot = max(range(index, 8), key=lambda row: abs(rows[row][index]))
        if abs(rows[pivot][index]) < 1e-9:
            raise _NotReadable
        rows[index], rows[pivot] = rows[pivot], rows[index]
        head = rows[index][index]
        rows[index] = [value / head for value in rows[index]]
        for row in range(8):
            if row != index and rows[row][index]:
                factor = rows[row][index]
                rows[row] = [a - factor * b for a, b in zip(rows[row], rows[index])]
    a, b, c, d, e, f, g, h = (row[8] for row in rows)

    def place(u: float, v: float) -> Point:
        depth = g * u + h * v + 1
        if abs(depth) < 1e-9:
            raise _NotReadable
        return (a * u + b * v + c) / depth, (d * u + e * v + f) / depth

    return place


_SQUARE = [(u, v, max(abs(u), abs(v)) != 1) for u in range(-2, 3) for v in range(-2, 3)]


def _wrong_at(picture: _Picture, place, u: float, v: float) -> int:
    """How many of the 25 modules around (u, v) do not look like an alignment square's."""
    return sum(picture.is_dark(*place(u + du, v + dv)) != dark for du, dv, dark in _SQUARE)


def _alignments(picture: _Picture, place, middle: float, reach: int) -> list[Point]:
    """Where the bottom right alignment square may be, in [place]'s modules, best first."""
    likely = []
    for across in range(-reach * 3, reach * 3 + 1):
        for down in range(-reach * 3, reach * 3 + 1):
            u, v = middle + across / 3, middle + down / 3
            if (picture.is_dark(*place(u, v)) and not picture.is_dark(*place(u + 1, v))
                    and not picture.is_dark(*place(u, v - 1)) and picture.is_dark(*place(u - 2, v))):
                wrong = _wrong_at(picture, place, u, v)
                if wrong <= 4:
                    likely.append((wrong + math.hypot(across, down) / (reach * 9), u, v))
    likely.sort()
    spots: list[Point] = []
    for score, u, v in likely:
        if any(math.dist((u, v), spot) < 2 for spot in spots):
            continue
        # The middle of every place that fits as well, so the grid is not pulled to one side.
        fits = [(u + across / 6, v + down / 6) for across in range(-4, 5) for down in range(-4, 5)
                if _wrong_at(picture, place, u + across / 6, v + down / 6) <= int(score)]
        spots.append((sum(one[0] for one in fits) / len(fits), sum(one[1] for one in fits) / len(fits))
                     if fits else (u, v))
        if len(spots) == 12:
            break
    return spots


def _mismatch(picture: _Picture, place, version: int) -> float:
    """The share of wrong modules among those that are the same in every code: a quick first check."""
    size = version * 4 + 17
    wrong = count = 0
    for index in range(8, size - 8):
        dark = index % 2 == 0
        wrong += picture.is_dark(*place(index + 0.5, 6.5)) != dark
        wrong += picture.is_dark(*place(6.5, index + 0.5)) != dark
        count += 2
    places = _alignment_places(version)
    for row in places:
        for column in places:
            if (row, column) not in ((6, 6), (6, size - 7), (size - 7, 6)):
                wrong += _wrong_at(picture, place, column + 0.5, row + 0.5)
                count += 25
    return wrong / count


def _sampled(picture: _Picture, place, size: int) -> list[list[bool]]:
    grid = []
    for row in range(size):
        line = []
        for column in range(size):
            votes = 0
            for du, dv in ((0.5, 0.5), (0.3, 0.5), (0.7, 0.5), (0.5, 0.3), (0.5, 0.7)):
                votes += picture.is_dark(*place(column + du, row + dv))
            line.append(votes >= 3)
        grid.append(line)
    return grid


def _counted_size(picture: _Picture, one: Corner, two: Corner, inside: Corner) -> int:
    """The modules along a side, from the dotted line between the corner squares [one] and [two]."""
    length = math.dist(one[:2], two[:2])
    along = ((two[0] - one[0]) / length, (two[1] - one[1]) / length)
    depth = math.dist(one[:2], inside[:2])
    down = ((inside[0] - one[0]) / depth, (inside[1] - one[1]) / depth)
    start = [one[axis] + 3 * one[2] * (along[axis] + down[axis]) for axis in (0, 1)]
    end = [two[axis] + 3 * two[2] * (down[axis] - along[axis]) for axis in (0, 1)]
    steps = max(1, int(math.dist(start, end)))
    changes, last = 0, True
    for step in range(steps + 1):
        dark = picture.is_dark(start[0] + (end[0] - start[0]) * step / steps,
                               start[1] + (end[1] - start[1]) * step / steps)
        changes += dark != last
        last = dark
    return changes + 13


def _read_group(picture: _Picture, *corners: Corner) -> str | None:
    # A line across a tilted square is longer than its side, so the module sizes are corrected first.
    side = math.dist(corners[0][:2], corners[1][:2])
    tilt = max(abs(corners[1][0] - corners[0][0]), abs(corners[1][1] - corners[0][1])) / side
    origin, right, below = ((x, y, module * tilt) for x, y, module in corners)
    module = (origin[2] + right[2] + below[2]) / 3
    guess = (side + math.dist(origin[:2], below[:2])) / 2 / module + 7
    counted = [_counted_size(picture, origin, right, below), _counted_size(picture, origin, below, right)]
    versions: list[int] = []
    for size in (*counted, guess, guess - 4, guess + 4):
        version = round((size - 17) / 4)
        if 1 <= version <= 40 and version not in versions and abs(size - guess) <= max(8, guess * 0.3):
            versions.append(version)
    opposite = (right[0] + below[0] - origin[0], right[1] + below[1] - origin[1])
    for version in versions:
        size = version * 4 + 17
        far, middle = size - 3.5, size - 6.5
        known = [origin[:2], right[:2], below[:2]]
        flat = _projection([(3.5, 3.5), (far, 3.5), (3.5, far), (far, far)], [*known, opposite])
        # The bottom right alignment square shows how the picture leans. The more it leans, the
        # farther from its flat place the square is, so the search widens only when needed.
        for reach in (2, 5, max(8, size // 7), 0) if version > 1 else (0,):
            places = [flat]
            if reach:
                places = [_projection([(3.5, 3.5), (far, 3.5), (3.5, far), (middle, middle)], [*known, flat(*spot)])
                          for spot in _alignments(picture, flat, middle, reach)]
            ranked = sorted(((_mismatch(picture, place, version), index) for index, place in enumerate(places)))
            for wrong, index in ranked[:2]:
                if wrong > 0.25:
                    break
                grid = _sampled(picture, places[index], size)
                for turned in (grid, [list(line) for line in zip(*grid)]):  # The second reads a mirrored code.
                    try:
                        return _read_grid(turned)
                    except _NotReadable:
                        continue
    return None


def _shrunk(grey: bytes, width: int, height: int, factor: int) -> tuple[bytes, int, int]:
    """The picture with every [factor] by [factor] square averaged into one pixel."""
    across, down = width // factor, height // factor
    rows = []
    for y in range(down):
        sums = [0] * across
        for line in range(factor):
            start = (y * factor + line) * width
            for shift in range(factor):
                sums = list(map(int.__add__, sums, grey[start + shift:start + across * factor:factor]))
        rows.append(bytes(value // (factor * factor) for value in sums))
    return b"".join(rows), across, down


def _middle_grey(grey: bytes) -> int:
    """The level that best splits the picture into dark and light (Otsu's method)."""
    sample = grey[:: max(1, len(grey) // 200_000)]
    counts = [sample.count(level) for level in range(256)]
    total, whole = len(sample), sum(level * count for level, count in enumerate(counts))
    below = weight = 0
    best = (-1.0, 127)
    for level, count in enumerate(counts):
        weight += count
        below += level * count
        if not weight or weight == total:
            continue
        apart = below / weight - (whole - below) / (total - weight)
        best = max(best, (weight * (total - weight) * apart * apart, level))
    return best[1]


def _with_level(grey: bytes, level: int) -> bytes:
    return grey.translate(bytes(value <= level for value in range(256)))


def _with_local_level(grey: bytes, width: int, height: int) -> bytes:
    """Dark where a pixel is darker than its neighbourhood: for photos with shadows or glare."""
    block = max(8, min(width, height) // 24)
    small, across, down = _shrunk(grey, width, height, block) if min(width, height) >= block else (b"", 0, 0)
    if across < 3 or down < 3:
        return _with_level(grey, _middle_grey(grey))
    rows: list[bytes] = []
    for y in range(height):
        middle = min(y // block, down - 1)
        lines = [small[line * across:(line + 1) * across]
                 for line in range(max(0, middle - 1), min(down, middle + 2))]
        level = []
        if y % block == 0 or not rows:
            sums = [sum(values) for values in zip(*lines)]
            for x in range(across):
                near = sums[max(0, x - 1):x + 2]
                level.append(max(0, sum(near) // (len(near) * len(lines)) - 6))
            wide = b"".join(bytes([value]) * block for value in level)
            wide = (wide + wide[-1:] * width)[:width]
        rows.append(bytes(map(lt, grey[y * width:(y + 1) * width], wide)))
    return b"".join(rows)


def _read_dark(dark: bytes, width: int, height: int) -> list[str]:
    picture = _Picture(dark, width, height)
    texts: list[str] = []
    used: set[Corner] = set()
    for group in _groups(_corners(picture)):
        if used & set(group):
            continue
        try:
            text = _read_group(picture, *group)
        except _NotReadable:
            text = None
        if text is not None:
            used |= set(group)
            if text and text not in texts:
                texts.append(text)
    return texts


def read_codes(grey: bytes, width: int, height: int) -> list[str]:
    """The text of every QR code in a grey picture, or an empty list."""
    if width < 21 or height < 21 or width * height > MAX_PIXELS or len(grey) != width * height:
        return []
    sizes = [(grey, width, height)]
    smaller = max(width, height) // 1100
    if smaller >= 2:
        sizes.insert(0, _shrunk(grey, width, height, smaller))
    for pixels, across, down in sizes:
        level = _middle_grey(pixels)
        plain = _with_level(pixels, level)
        inverted = plain.translate(bytes([1, 0]) + bytes(254))
        for dark in (plain, inverted):
            texts = _read_dark(dark, across, down)
            if texts:
                return texts
        texts = _read_dark(_with_local_level(pixels, across, down), across, down)
        if texts:
            return texts
    return []


def read_pixels(pixels: bytes, width: int, height: int, stride: int, channels: int) -> list[str]:
    """The text of every QR code in a colour picture: [channels] bytes per pixel, [stride] per row.

    Each colour is tried on its own, so a code printed in a colour is found too.
    """
    if channels < 3 or width < 1 or height < 1 or width * height > MAX_PIXELS or stride < width * channels:
        return []
    for channel in (1, 0, 2):
        grey = b"".join(pixels[row * stride + channel:row * stride + width * channels:channels]
                        for row in range(height))
        texts = read_codes(grey, width, height)
        if texts:
            return texts
    return []
