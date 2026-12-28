#!/usr/bin/env python3
"""Make the desktop and Android app icons from the official artwork.

Reads packaging/branding/app-icon.png and writes packaging/windows/local-password.png
(every desktop package uses it), packaging/windows/local-password.ico and Android's
ic_launcher_fg.png. The website and Google Play icons come from tools/make_site_icons.py,
the Microsoft Store tiles from packaging/windows/msix/make_assets.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

try:
    from PIL import Image
except ModuleNotFoundError as exc:  # pragma: no cover - environment setup
    if exc.name not in ("PIL", "Pillow"):
        raise
    sys.stderr.write(
        "Pillow is required to regenerate icons.\n"
        "On MSYS2 UCRT64, install it with:\n"
        "  pacman -S --needed mingw-w64-ucrt-x86_64-python-pillow\n"
        "Or skip regeneration and use the committed icon files.\n"
    )
    raise SystemExit(1) from exc

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = ROOT / "packaging" / "branding" / "app-icon.png"
PNG = HERE / "local-password.png"
ICO = HERE / "local-password.ico"
ANDROID_FOREGROUND = ROOT / "android" / "app" / "src" / "main" / "res" / "drawable-nodpi" / "ic_launcher_fg.png"

ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
# The adaptive icon's foreground layer is 108dp: 432 px on the sharpest screens.
ANDROID_FOREGROUND_SIZE = 432


def load_master() -> Image.Image:
    image = Image.open(SOURCE).convert("RGBA")
    # Normalize to a square master so every export stays centered.
    side = max(image.size)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    x = (side - image.width) // 2
    y = (side - image.height) // 2
    canvas.paste(image, (x, y), image)
    return canvas


def resize(image: Image.Image, size: int) -> Image.Image:
    return image.resize((size, size), Image.Resampling.LANCZOS)


def adaptive_foreground(master: Image.Image, size: int = ANDROID_FOREGROUND_SIZE) -> Image.Image:
    """Place the full icon inside the adaptive safe zone on a transparent canvas."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # Safe zone ~66/108 of the canvas; use ~72% so the squircle fills nicely.
    inner = int(round(size * 0.72))
    icon = resize(master, inner)
    x = (size - inner) // 2
    y = (size - inner) // 2
    canvas.paste(icon, (x, y), icon)
    return canvas


def write_icons() -> tuple[Path, ...]:
    master = load_master()
    resize(master, 256).save(PNG, format="PNG")
    images = [resize(master, size) for size in ICO_SIZES]
    images[-1].save(ICO, format="ICO", sizes=[(size, size) for size in ICO_SIZES], append_images=images[:-1])
    adaptive_foreground(master).save(ANDROID_FOREGROUND, format="PNG")
    return PNG, ICO, ANDROID_FOREGROUND


if __name__ == "__main__":
    for path in write_icons():
        print(path.relative_to(ROOT).as_posix())
