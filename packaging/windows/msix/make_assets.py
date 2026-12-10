#!/usr/bin/env python3
"""Write the Microsoft Store package's tile and logo images from the app icon.

Run from the repository root after the artwork changes:
python3 packaging/windows/msix/make_assets.py
The images are committed, so building the package does not need Pillow.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "packaging" / "branding" / "app-icon.png"
ASSETS = Path(__file__).resolve().parent / "Assets"
# The file names AppxManifest.xml.in refers to, and the exact size Windows expects for each.
SIZES = {
    "StoreLogo.png": 50,
    "Square44x44Logo.png": 44,
    "Square150x150Logo.png": 150,
}


def main() -> None:
    art = Image.open(SOURCE).convert("RGBA")
    ASSETS.mkdir(exist_ok=True)
    for name, size in SIZES.items():
        art.resize((size, size), Image.LANCZOS).save(ASSETS / name, optimize=True)
        print(f"Wrote {ASSETS / name} ({size}x{size})")


if __name__ == "__main__":
    main()
