"""Material 3 design tokens (light, dark) shared by every Sheafworks widget.

CustomTkinter accepts ``(light, dark)`` tuples for any color, so each token is one
tuple and the appearance mode switch needs no extra code.
"""

from __future__ import annotations

import customtkinter as ctk

Color = tuple[str, str]

# Surfaces: Tk has no shadows, so layers are separated by tone + 1px outline.
BACKGROUND: Color = ("#F8F9FA", "#1F1F1F")
SURFACE: Color = ("#FFFFFF", "#282A2C")
RAIL: Color = ("#F1F3F4", "#18191B")
HEADER_ROW: Color = ("#F8F9FA", "#232426")
OUTLINE: Color = ("#DADCE0", "#3C4043")
DIVIDER: Color = ("#EEF0F2", "#303134")
HOVER: Color = ("#EEF0F2", "#2D2F31")

TEXT: Color = ("#202124", "#E8EAED")
TEXT_MUTED: Color = ("#5F6368", "#9AA0A6")

PRIMARY: Color = ("#1A73E8", "#8AB4F8")
PRIMARY_HOVER: Color = ("#1765CC", "#AECBFA")
ON_PRIMARY: Color = ("#FFFFFF", "#062E6F")
PRIMARY_TEXT: Color = ("#1967D2", "#8AB4F8")

NAV_SELECTED: Color = ("#D3E3FD", "#004A77")
ON_NAV_SELECTED: Color = ("#041E49", "#C2E7FF")
ROW_SELECTED: Color = ("#E8F0FE", "#1F3A5F")
FAB: Color = ("#C2E7FF", "#004A77")
FAB_HOVER: Color = ("#A8DAFF", "#00639B")
ON_FAB: Color = ("#001D35", "#C2E7FF")

# Contextual action bar (design B): inverse surface, like Material snackbars.
ACTION_BAR: Color = ("#202124", "#E8EAED")
ON_ACTION_BAR: Color = ("#FFFFFF", "#202124")
ON_ACTION_BAR_MUTED: Color = ("#BDC1C6", "#5F6368")
ACTION_BAR_HOVER: Color = ("#3C4043", "#DADCE0")

# Clean-up tiers: dot colour and label colour (differ in lightness, not hue alone).
TIER_COLORS: dict[str, tuple[Color, Color]] = {
    "safe": (("#1E8E3E", "#81C995"), ("#146C2E", "#81C995")),
    "notice": (("#E37400", "#FDD663"), ("#8C4A00", "#FDD663")),
    "logout": (("#B3261E", "#F2B8B5"), ("#B3261E", "#F2B8B5")),
}
DANGER_TEXT: Color = ("#B3261E", "#F2B8B5")

BANNER_WARNING: Color = ("#FEF7E0", "#3F2E00")
ON_BANNER_WARNING: Color = ("#5C3200", "#FDD663")

# Status chip tones: name -> (background, foreground).
CHIP_TONES: dict[str, tuple[Color, Color]] = {
    "accent": (("#D3E3FD", "#0B3B70"), ("#0B57D0", "#A8C7FA")),
    "success": (("#E6F4EA", "#0F3D1F"), ("#0D652D", "#81C995")),
    "neutral": (("#F1F3F4", "#303134"), ("#3C4043", "#DADCE0")),
    "warning": (("#FEF7E0", "#3F2E00"), ("#8A4B00", "#FDD663")),
    "portable": (("#F3E8FD", "#3A1D52"), ("#6A1B9A", "#D7AEFB")),
}

# 8px spacing grid and radii.
SPACE = 8
RADIUS_CARD = 12
RADIUS_CONTROL = 8
RADIUS_PILL = 20

RAIL_WIDTH = 248
RAIL_WIDTH_COMPACT = 72
COMPACT_BREAKPOINT = 1000

# Fixed table columns (profile column takes the remaining width).
# Selection checkbox column (design B).
COL_CHECK = 44
COL_PROFILE_MIN = 240
COL_STATUS = 200
# Profile size column (design S1): right-aligned, fits "999.9 GB".
COL_SIZE = 96
COL_ACTIVE = 150
# Three icon buttons: CTkButton pads image-only buttons to ~58px each, plus the row's end padding.
COL_ACTIONS = 196
# Rows sit in a scrollable body; the header leaves the scrollbar's width free so columns line up.
SCROLLBAR_GUTTER = 18


def font(size: int, *, bold: bool = False) -> ctk.CTkFont:
    """System font at a type-scale size (title 22, row 14, body 13, secondary 12, label 11)."""
    return ctk.CTkFont(size=size, weight="bold" if bold else "normal")
