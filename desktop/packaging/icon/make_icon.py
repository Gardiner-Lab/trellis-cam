#!/usr/bin/env python3
"""Rebuild the app icon files from trellis-cam.png (needs Pillow: pip install pillow).

    python packaging/icon/make_icon.py

trellis-cam.png is trellis-cam.svg drawn at 1024 x 1024 with a transparent background (any
browser or Inkscape can do that). This script writes trellis-cam.icns (macOS) and
trellis-cam.ico (Windows) next to it; Linux uses the PNG as it is.
"""
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent


def main() -> None:
    png = Image.open(HERE / "trellis-cam.png").convert("RGBA")
    if png.size != (1024, 1024):
        raise SystemExit(f"trellis-cam.png must be 1024 x 1024, it is {png.size[0]} x {png.size[1]}")
    png.save(HERE / "trellis-cam.icns", sizes=[(s, s) for s in (16, 32, 64, 128, 256, 512, 1024)])
    # Windows shows no tile margin of its own: crop the transparent border so the tile fills the icon.
    tight = png.crop(png.getbbox())
    side = max(tight.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(tight, ((side - tight.width) // 2, (side - tight.height) // 2))
    square.save(HERE / "trellis-cam.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    print("wrote trellis-cam.icns and trellis-cam.ico")


if __name__ == "__main__":
    main()
