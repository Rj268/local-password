"""Make the website's logo and icons, and the Play icon, from the official artwork.

Usage: python3 tools/make_site_icons.py

Reads packaging/branding/app-icon.png (the artwork the apps and store
listings use) and writes into site/:

  logo.webp             512 x 512  hero image (shown at 256 px)
  logo.png              512 x 512  its fallback, and the manifest's large icon
  logo-64.png            64 x 64   header mark (shown at 32 px)
  favicon.ico            16, 32 and 48 px
  favicon-32.png         32 x 32
  apple-touch-icon.png  180 x 180  on white, which iOS rounds off
  icon-192.png          192 x 192  web app manifest

and the Google Play listing icon, android/fastlane/metadata/android/en-US/
images/icon.png (512 x 512, 32-bit PNG). Play rounds its corners off with a
larger radius than the tile's own, so the tile fills the icon.

The artwork is cropped to its green tile (the source has a transparent margin
with a few faint stray pixels in it) and scaled down evenly, so the tile keeps
its square shape.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "packaging/branding/app-icon.png"
SITE = ROOT / "site"
PLAY_ICON = ROOT / "android/fastlane/metadata/android/en-US/images/icon.png"
# Pixels fainter than this are speckle in the source's margin, not artwork.
FAINT = 24


def tile() -> Image.Image:
    image = Image.open(SOURCE).convert("RGBA")
    alpha = image.getchannel("A")
    left, top, right, bottom = alpha.point(lambda v: 255 if v >= 128 else 0).getbbox()
    side = max(right - left, bottom - top)
    cx, cy = (left + right) / 2, (top + bottom) / 2
    box = (round(cx - side / 2), round(cy - side / 2), round(cx + side / 2), round(cy + side / 2))
    cropped = image.crop(box)
    cropped.putalpha(cropped.getchannel("A").point(lambda v: 0 if v < FAINT else v))
    return cropped


def scaled(source: Image.Image, size: int) -> Image.Image:
    return source.resize((size, size), Image.Resampling.LANCZOS)


def save_png(image: Image.Image, name: str) -> None:
    image.save(SITE / name, optimize=True)


def main() -> None:
    art = tile()
    save_png(scaled(art, 512), "logo.png")
    scaled(art, 512).save(SITE / "logo.webp", quality=90, method=6)
    save_png(scaled(art, 64), "logo-64.png")
    save_png(scaled(art, 32), "favicon-32.png")
    save_png(scaled(art, 192), "icon-192.png")
    scaled(art, 256).save(SITE / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    touch = Image.new("RGBA", (180, 180), (255, 255, 255, 255))
    touch.alpha_composite(scaled(art, 180))
    save_png(touch.convert("RGB"), "apple-touch-icon.png")
    for name in ("logo.webp", "logo.png", "logo-64.png", "favicon-32.png", "favicon.ico", "apple-touch-icon.png", "icon-192.png"):
        print(f"site/{name}: {(SITE / name).stat().st_size:,} bytes")
    scaled(art, 512).save(PLAY_ICON, optimize=True)
    print(f"{PLAY_ICON.relative_to(ROOT)}: {PLAY_ICON.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
