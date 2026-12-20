#!/usr/bin/env python3
"""Generate Sheafworks application icons for macOS, Windows, and runtime use."""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
ICON_SVG = ASSETS / "icon-source.svg"  # vector master; keep its geometry in step with MARK below
ICON_PNG = ASSETS / "icon.png"
ICON_ICO = ASSETS / "icon.ico"
ICON_ICNS = ASSETS / "icon.icns"

MASTER = 1024
SUPERSAMPLE = 4  # draw 4x larger, then downsample, for smooth anti-aliased edges

# Geometry in the SVG's 100x100 viewBox (see assets/icon-source.svg).
TILE_RADIUS = 22.5
TILE_TOP, TILE_BOTTOM = (0x34, 0x3B, 0x44), (0x15, 0x19, 0x1E)
RIM = (255, 255, 255, round(0.12 * 255))
STEEL_STOPS = ((0.0, (0xF1, 0xF4, 0xF7)), (0.55, (0xB9, 0xC2, 0xCB)), (1.0, (0x7D, 0x88, 0x93)))
STEEL_AXIS = ((28, 14), (72, 88))
RODS = (((33, 84), (42, 18)), ((50, 86), (50, 16)), ((67, 84), (58, 18)))
ROD_WIDTH = 10
BAND = (28, 45, 72, 58)
BAND_RADIUS = 3
BAND_COLOR = (0xF5, 0xC4, 0x00, 255)
RIVETS = ((36, 51.5), (64, 51.5))
RIVET_RADIUS = 2.2
RIVET_COLOR = (0x1B, 0x20, 0x26, 255)


def _lerp(a: tuple[int, ...], b: tuple[int, ...], t: float) -> tuple[int, ...]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _steel_at(t: float) -> tuple[int, ...]:
    """Colour of the steel gradient at position ``t`` (0..1) along STEEL_AXIS."""
    t = min(max(t, 0.0), 1.0)
    for (t0, c0), (t1, c1) in zip(STEEL_STOPS, STEEL_STOPS[1:]):
        if t <= t1:
            return _lerp(c0, c1, (t - t0) / (t1 - t0))
    return STEEL_STOPS[-1][1]


def _gradient(size: int, colour_at) -> Image.Image:
    """An RGBA image where each pixel's colour is ``colour_at(x, y)`` in viewBox units (via a 256px lookup)."""
    small = 256
    image = Image.new("RGBA", (small, small))
    pixels = image.load()
    for y in range(small):
        for x in range(small):
            pixels[x, y] = (*colour_at((x + 0.5) * 100 / small, (y + 0.5) * 100 / small), 255)
    return image.resize((size, size), Image.Resampling.BICUBIC)


def render_logo(size: int = MASTER) -> Image.Image:
    """Pure: the Sheafworks app icon as a ``size`` square RGBA image."""
    big = size * SUPERSAMPLE
    unit = big / 100

    def box(x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
        return (x0 * unit, y0 * unit, x1 * unit, y1 * unit)

    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))

    # Graphite tile with a faint light rim.
    tile_mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(tile_mask).rounded_rectangle(box(0, 0, 100, 100), radius=TILE_RADIUS * unit, fill=255)
    tile = _gradient(big, lambda _x, y: _lerp(TILE_TOP, TILE_BOTTOM, y / 100))
    canvas.paste(tile, (0, 0), tile_mask)
    # Drawn on its own layer: a translucent outline drawn in place would replace, not blend.
    rim = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle(
        box(0.75, 0.75, 99.25, 99.25), radius=TILE_RADIUS * unit, outline=RIM, width=round(1.5 * unit)
    )
    canvas.alpha_composite(rim)

    # Three steel rods with round caps.
    (ax, ay), (bx, by) = STEEL_AXIS
    length2 = (bx - ax) ** 2 + (by - ay) ** 2
    steel = _gradient(big, lambda x, y: _steel_at(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / length2))
    rod_mask = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(rod_mask)
    cap = ROD_WIDTH / 2
    for start, end in RODS:
        draw.line([start[0] * unit, start[1] * unit, end[0] * unit, end[1] * unit], fill=255, width=round(ROD_WIDTH * unit))
        for cx, cy in (start, end):
            draw.ellipse(box(cx - cap, cy - cap, cx + cap, cy + cap), fill=255)
    canvas.paste(steel, (0, 0), rod_mask)

    # Signal-yellow band with two rivets.
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(box(*BAND), radius=BAND_RADIUS * unit, fill=BAND_COLOR)
    for cx, cy in RIVETS:
        draw.ellipse(box(cx - RIVET_RADIUS, cy - RIVET_RADIUS, cx + RIVET_RADIUS, cy + RIVET_RADIUS), fill=RIVET_COLOR)

    return canvas.resize((size, size), Image.Resampling.LANCZOS)


def load_master_icon() -> Image.Image:
    return render_logo(MASTER)


def _fit_square(image: Image.Image, size: int) -> Image.Image:
    return image.resize((size, size), Image.Resampling.LANCZOS)


def write_png() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    master = load_master_icon()
    _fit_square(master, 1024).save(ICON_PNG, format="PNG")


def write_ico() -> None:
    master = load_master_icon()
    image = _fit_square(master, 256)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    image.save(ICON_ICO, format="ICO", sizes=sizes)


def write_icns() -> None:
    if platform.system() != "Darwin":
        # No iconutil off macOS: Pillow writes a valid .icns from the same master.
        master = load_master_icon()
        sizes = (16, 32, 64, 128, 256, 512)
        master.save(ICON_ICNS, format="ICNS", append_images=[_fit_square(master, size) for size in sizes])
        return

    master = load_master_icon()
    iconset = ASSETS / "icon.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir(parents=True)

    mappings = {
        "icon_16x16.png": 16,
        "icon_16x16@2x.png": 32,
        "icon_32x32.png": 32,
        "icon_32x32@2x.png": 64,
        "icon_128x128.png": 128,
        "icon_128x128@2x.png": 256,
        "icon_256x256.png": 256,
        "icon_256x256@2x.png": 512,
        "icon_512x512.png": 512,
        "icon_512x512@2x.png": 1024,
    }
    for filename, size in mappings.items():
        _fit_square(master, size).save(iconset / filename, format="PNG")

    result = subprocess.run(
        ["iconutil", "-c", "icns", str(iconset), "-o", str(ICON_ICNS)],
        capture_output=True,
        text=True,
    )
    shutil.rmtree(iconset, ignore_errors=True)
    if result.returncode != 0:
        print(f"Warning: could not create .icns: {result.stderr.strip() or 'iconutil failed'}")
        return


def main() -> int:
    write_png()
    write_ico()
    write_icns()
    print(f"Generated {ICON_PNG}")
    print(f"Generated {ICON_ICO}")
    if ICON_ICNS.exists():
        print(f"Generated {ICON_ICNS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
