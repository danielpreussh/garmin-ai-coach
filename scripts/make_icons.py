"""Regenerate the PWA icons (DP monogram) and the blurred unlock background.

Needs Pillow (not a runtime dependency; the PNG/WebP outputs are shipped in garmin_mcp/static):
    python scripts/make_icons.py --font /path/to/BarlowCondensed-BoldItalic.ttf --photo gefion.jpg
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

STATIC = Path(__file__).resolve().parents[1] / "garmin_mcp" / "static"
BRAND, BRAND_2, INK = (252, 76, 2), (255, 176, 32), (22, 7, 0)


def monogram(size: int, font_path: str, initials: str = "GAi") -> Image.Image:
    """Full-bleed square (iOS rounds the corners itself); letters stay inside the maskable safe zone."""
    scale = 4
    big = size * scale
    image = Image.new("RGB", (big, big))
    pixels = image.load()
    for y in range(big):
        for x in range(big):
            t = (x + y) / (2 * (big - 1))
            pixels[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(BRAND, BRAND_2))
    overlay = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(overlay).polygon(
        [(big * 0.68, 0), (big, 0), (big, big * 0.18), (big * 0.41, big), (big * 0.09, big)], fill=(255, 255, 255, 36)
    )
    image = Image.alpha_composite(image.convert("RGBA"), overlay)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(font_path, round(big * (0.5 if len(initials) <= 2 else 0.4)))
    box = draw.textbbox((0, 0), initials, font=font)
    width, height = box[2] - box[0], box[3] - box[1]
    draw.text(((big - width) / 2 - box[0], (big - height) / 2 - box[1]), initials, font=font, fill=INK)
    return image.convert("RGB").resize((size, size), Image.LANCZOS)


def unlock_background(photo: str) -> Image.Image:
    """Tiny, heavily blurred version: colour and mood only, nobody is recognisable."""
    image = Image.open(photo).convert("RGB")
    image.thumbnail((32, 32))
    image = image.resize((640, round(640 * image.height / image.width)), Image.BICUBIC)
    return image.filter(ImageFilter.GaussianBlur(28))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", required=True)
    parser.add_argument("--photo", help="photo for the blurred unlock background")
    args = parser.parse_args()
    icons = STATIC / "icons"
    icons.mkdir(parents=True, exist_ok=True)
    for name, size in (("apple-touch-icon.png", 180), ("icon-192.png", 192), ("icon-512.png", 512)):
        monogram(size, args.font).save(icons / name, optimize=True)
        print("wrote", icons / name)
    if args.photo:
        unlock_background(args.photo).save(STATIC / "unlock-bg.webp", "WEBP", quality=70)
        print("wrote", STATIC / "unlock-bg.webp")


if __name__ == "__main__":
    main()
