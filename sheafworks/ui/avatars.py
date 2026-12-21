"""Profile avatar rendering with fallbacks."""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from sheafworks.chrome.profiles import ChromeProfile

log = logging.getLogger(__name__)

AVATAR_COLORS = [
    "#4285F4",
    "#EA4335",
    "#FBBC05",
    "#34A853",
    "#FF6D01",
    "#46BDC6",
    "#7B1FA2",
    "#00897B",
]


def _color_for_profile(profile: ChromeProfile) -> str:
    if profile.profile_highlight_color is not None:
        value = profile.profile_highlight_color & 0xFFFFFF
        return f"#{value:06X}"
    seed = sum(ord(char) for char in profile.directory)
    return AVATAR_COLORS[seed % len(AVATAR_COLORS)]


def _initials(profile: ChromeProfile) -> str:
    name = profile.display_name.strip()
    if not name:
        return profile.directory[:1].upper()
    parts = [part for part in name.replace("_", " ").split() if part]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return name[:1].upper()


def build_avatar_image(profile: ChromeProfile, size: int = 48) -> Image.Image:
    picture = profile.shown_avatar_path
    if picture and picture.is_file():
        try:
            with Image.open(picture) as opened:
                return render_picture(opened, size)
        except OSError as error:
            log.warning("avatar render fell back to initials path=%s error=%s", picture, error)

    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    color = _color_for_profile(profile)
    draw.ellipse((0, 0, size - 1, size - 1), fill=color)

    text = _initials(profile)
    font = _load_font(size)
    # anchor="mm" centres on the glyph box, so initials sit optically centred.
    draw.text((size / 2, size / 2), text, fill="white", font=font, anchor="mm")
    return image


def render_picture(image: Image.Image, size: int) -> Image.Image:
    """Any picture as a circular avatar of ``size`` pixels."""
    return _circle_mask(_fit_square(image.convert("RGBA"), size))


def _circle_mask(image: Image.Image) -> Image.Image:
    """Clip a square picture to a circle (Chrome avatar files are square)."""
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, image.size[0] - 1, image.size[1] - 1), fill=255)
    result = Image.new("RGBA", image.size, (0, 0, 0, 0))
    result.paste(image, (0, 0), mask)
    return result


def _fit_square(image: Image.Image, size: int) -> Image.Image:
    width, height = image.size
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    cropped = image.crop((left, top, left + side, top + side))
    return cropped.resize((size, size), Image.Resampling.LANCZOS)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    preferred = [
        "/System/Library/Fonts/SFNS.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in preferred:
        if Path(path).is_file():
            return ImageFont.truetype(path, max(12, size // 2))
    return ImageFont.load_default()
