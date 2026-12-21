"""Browser identity marks (design option B): the install's real logo in the rail and as an avatar badge."""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, UnidentifiedImageError

from sheafworks.chrome.browser import ChromeInstallation
from sheafworks.chrome.shortcut_icon import find_browser_logo, load_logo

log = logging.getLogger(__name__)

# Badge diameter as a fraction of the avatar, and its ring as a fraction of the badge.
BADGE_RATIO = 0.42
RING_RATIO = 0.12


@lru_cache(maxsize=32)
def _logo_from(path: Path, size: int) -> Image.Image | None:
    try:
        return load_logo(path, size)
    except (UnidentifiedImageError, OSError, ValueError) as error:
        log.warning("brand logo unreadable path=%s error=%s", path, error)
        return None


@lru_cache(maxsize=32)
def _logo_path(executable: Path, family: str, channel: str, user_data_dir: Path, is_portable: bool) -> Path | None:
    install = ChromeInstallation(
        name="", executable=executable, user_data_dir=user_data_dir, channel=channel, is_portable=is_portable, family=family
    )
    return find_browser_logo(install)


def browser_logo(installation: ChromeInstallation, size: int) -> Image.Image | None:
    """The install's logo as a ``size`` square (cached per install), or None when none ships with it."""
    path = _logo_path(
        installation.executable, installation.family, installation.channel, installation.user_data_dir, installation.is_portable
    )
    return _logo_from(path, size) if path is not None else None


def with_brand_badge(avatar: Image.Image, logo: Image.Image, ring: str) -> Image.Image:
    """Pure: ``avatar`` with ``logo`` in a ``ring``-coloured disc on its bottom-right corner.

    Bottom-right like Chrome's own profile badges; the shortcut icon uses the upper-right
    because Windows draws its arrow over the bottom-left of a ``.lnk``.
    """
    size = avatar.width
    badge = round(size * BADGE_RATIO)
    border = max(1, round(badge * RING_RATIO))
    result = avatar.convert("RGBA").copy()
    disc = Image.new("RGBA", (badge, badge), (0, 0, 0, 0))
    ImageDraw.Draw(disc).ellipse((0, 0, badge - 1, badge - 1), fill=ring)
    inner = badge - 2 * border
    disc.alpha_composite(logo.convert("RGBA").resize((inner, inner), Image.Resampling.LANCZOS), (border, border))
    result.alpha_composite(disc, (size - badge, size - badge))
    return result
