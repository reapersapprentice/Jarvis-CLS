"""Generate the Jarvis CLS app icon as a 1024x1024 PNG.

Usage: python packaging/icon.py <out.png>
Pure Pillow, no network. Design: dark rounded square, concentric accent rings,
and a bold "J" — legible down to 16px.
"""
import sys

from PIL import Image, ImageDraw, ImageFont

_FONTS = [
    "/System/Library/Fonts/SFNSRounded.ttf",
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
]


def _font(size: int):
    for p in _FONTS:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return None


def build(out: str) -> None:
    s = 1024
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([48, 48, s - 48, s - 48], radius=210, fill=(12, 17, 26, 255))
    cx = cy = s // 2
    d.ellipse([cx - 372, cy - 372, cx + 372, cy + 372], outline=(37, 99, 235, 255), width=30)
    d.ellipse([cx - 300, cy - 300, cx + 300, cy + 300], outline=(56, 189, 248, 255), width=13)
    d.ellipse([cx - 232, cy - 232, cx + 232, cy + 232], outline=(34, 211, 238, 160), width=7)
    font = _font(520)
    if font is not None:
        d.text((cx, cy + 8), "J", font=font, fill=(56, 189, 248, 255), anchor="mm")
    else:  # no usable font: a solid core so the mark still reads
        d.ellipse([cx - 90, cy - 90, cx + 90, cy + 90], fill=(56, 189, 248, 255))
    img.save(out)


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "icon_1024.png")
