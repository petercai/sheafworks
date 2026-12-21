"""Material-style line icons drawn with Pillow (no bundled icon files needed).

Each icon is drawn on a 24-unit grid at 4x resolution and downsampled for
anti-aliasing, then wrapped in a ``CTkImage`` with light and dark variants.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

import customtkinter as ctk
from PIL import Image, ImageDraw

from sheafworks.ui.theme import TEXT_MUTED, Color

SUPERSAMPLE = 4
Point = tuple[float, float]
Painter = Callable[[ImageDraw.ImageDraw, Callable[[float], float], str, int], None]


def _line(draw, s, color, width, points: list[Point]) -> None:
    draw.line([(s(x), s(y)) for x, y in points], fill=color, width=width, joint="curve")


def _dot(draw, s, color, x: float, y: float, r: float) -> None:
    draw.ellipse((s(x - r), s(y - r), s(x + r), s(y + r)), fill=color)


def _play(draw, s, color, width) -> None:
    draw.polygon([(s(8), s(5)), (s(19), s(12)), (s(8), s(19))], fill=color)


def _folder(draw, s, color, width) -> None:
    _line(draw, s, color, width, [(3, 6), (9, 6), (11, 8), (21, 8), (21, 19), (3, 19), (3, 6)])


def _more(draw, s, color, width) -> None:
    for y in (5, 12, 19):
        _dot(draw, s, color, 12, y, 1.9)


def _plus(draw, s, color, width) -> None:
    _line(draw, s, color, width, [(12, 5), (12, 19)])
    _line(draw, s, color, width, [(5, 12), (19, 12)])


def _search(draw, s, color, width) -> None:
    draw.ellipse((s(4), s(4), s(17), s(17)), outline=color, width=width)
    _line(draw, s, color, width, [(15.5, 15.5), (21, 21)])


def _layers(draw, s, color, width) -> None:
    _line(draw, s, color, width, [(12, 3), (22, 8), (12, 13), (2, 8), (12, 3)])
    _line(draw, s, color, width, [(2, 16), (12, 21), (22, 16)])


def _browser(draw, s, color, width) -> None:
    draw.ellipse((s(3), s(3), s(21), s(21)), outline=color, width=width)
    draw.ellipse((s(8.5), s(8.5), s(15.5), s(15.5)), outline=color, width=width)


def _portable(draw, s, color, width) -> None:
    draw.rounded_rectangle((s(7), s(2), s(17), s(16)), radius=s(2), outline=color, width=width)
    _line(draw, s, color, width, [(10, 16), (10, 21), (14, 21), (14, 16)])


def _refresh(draw, s, color, width) -> None:
    draw.arc((s(3.5), s(3.5), s(20.5), s(20.5)), start=-20, end=290, fill=color, width=width)
    draw.polygon([(s(21.5), s(3)), (s(21.5), s(10)), (s(14.5), s(10))], fill=color)


def _info(draw, s, color, width) -> None:
    draw.ellipse((s(3), s(3), s(21), s(21)), outline=color, width=width)
    _line(draw, s, color, width, [(12, 11), (12, 16.5)])
    _dot(draw, s, color, 12, 7.8, 1.4)


def _pin(draw, s, color, width) -> None:
    draw.polygon([(s(9), s(3)), (s(15), s(3)), (s(14), s(10)), (s(18), s(13)), (s(6), s(13)), (s(10), s(10))], fill=color)
    _line(draw, s, color, width, [(12, 13), (12, 21)])


PAINTERS: dict[str, Painter] = {
    "play": _play,
    "folder": _folder,
    "more": _more,
    "plus": _plus,
    "search": _search,
    "layers": _layers,
    "browser": _browser,
    "portable": _portable,
    "refresh": _refresh,
    "info": _info,
    "pin": _pin,
}


def _render(name: str, color: str, size: int) -> Image.Image:
    canvas = size * SUPERSAMPLE
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    scale = canvas / 24
    PAINTERS[name](draw, lambda value: value * scale, color, max(1, round(2 * scale)))
    return image.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=128)
def icon(name: str, color: Color = TEXT_MUTED, size: int = 20) -> ctk.CTkImage:
    """Cached themed icon; ``color`` is a (light, dark) token."""
    light, dark = color
    return ctk.CTkImage(light_image=_render(name, light, size), dark_image=_render(name, dark, size), size=(size, size))
