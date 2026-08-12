"""Generate PNG sizes, ico, icns from icon_source.svg."""
import subprocess
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent
ICONS = ASSETS / "icons"
SOURCE = ASSETS / "icon_source.svg"
SIZES = [16, 32, 64, 128, 256, 512]
ICONS.mkdir(parents=True, exist_ok=True)


def main():
    if not SOURCE.exists():
        print("icon_source.svg not found", file=sys.stderr)
        return
    try:
        import cairosvg
    except ImportError:
        print("cairosvg not installed; pip install cairosvg", file=sys.stderr)
        return
    for size in SIZES:
        out = ICONS / f"jarvis_{size}.png"
        cairosvg.svg2png(url=str(SOURCE), write_to=str(out), output_width=size, output_height=size)
        print("Wrote", out)
    (ICONS / "jarvis.png").write_bytes((ICONS / "jarvis_64.png").read_bytes())
    (ICONS / "jarvis@2x.png").write_bytes((ICONS / "jarvis_128.png").read_bytes())
    try:
        from PIL import Image
        im_256 = Image.open(ICONS / "jarvis_256.png")
        im_256.save(ICONS / "jarvis.ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
        print("Wrote jarvis.ico")
    except ImportError:
        print("Pillow not installed; skip ico", file=sys.stderr)
    if sys.platform == "darwin":
        import shutil
        iconset = ICONS / "jarvis.iconset"
        if iconset.exists():
            shutil.rmtree(iconset)
        iconset.mkdir(parents=True)
        for s in [16, 32, 64, 128, 256, 512]:
            src = ICONS / f"jarvis_{s}.png"
            dst = iconset / f"icon_{s}x{s}.png"
            if src.exists():
                shutil.copy(src, dst)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ICONS / "jarvis.icns")], check=False)
        print("Wrote jarvis.icns (if iconutil available)")


if __name__ == "__main__":
    main()
