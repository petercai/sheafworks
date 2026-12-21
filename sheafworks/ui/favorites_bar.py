"""Pinned profiles strip: outlined chips with avatar, launch on click, unpin on right-click."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from sheafworks.ui import theme
from sheafworks.ui.profile_table import avatar_image
from sheafworks.ui.view_model import ProfileEntry


class FavoriteChip(ctk.CTkButton):
    def __init__(
        self,
        master,
        entry: ProfileEntry,
        *,
        on_launch: Callable[[ProfileEntry], None],
        on_unpin: Callable[[ProfileEntry], None],
    ) -> None:
        self.entry = entry
        self._image = avatar_image(entry, 24)
        super().__init__(
            master,
            text=entry.profile.display_name,
            image=self._image,
            compound="left",
            height=32,
            corner_radius=16,
            border_width=1,
            border_color=theme.OUTLINE,
            fg_color=theme.SURFACE,
            hover_color=theme.HOVER,
            text_color=theme.TEXT,
            font=theme.font(13),
            command=lambda: on_launch(entry),
        )
        self._menu = tk.Menu(self, tearoff=0)
        self._menu.add_command(label="Launch", command=lambda: on_launch(entry))
        self._menu.add_command(label="Unpin", command=lambda: on_unpin(entry))
        self.bind("<Button-3>", lambda event: self._menu.post(event.x_root, event.y_root))


class FavoritesBar(ctk.CTkFrame):
    """Hidden when nothing is pinned; the caller grids it once and calls ``set_entries``."""

    def __init__(self, master, *, on_launch, on_unpin) -> None:
        super().__init__(master, fg_color="transparent")
        self._on_launch = on_launch
        self._on_unpin = on_unpin
        ctk.CTkLabel(self, text="Pinned", text_color=theme.TEXT_MUTED, font=theme.font(12, bold=True)).grid(
            row=0, column=0, padx=(0, 8)
        )
        self._chips = ctk.CTkFrame(self, fg_color="transparent")
        self._chips.grid(row=0, column=1, sticky="w")

    def set_entries(self, entries: list[ProfileEntry]) -> None:
        for child in self._chips.winfo_children():
            child.destroy()
        if not entries:
            self.grid_remove()
            return
        self.grid()
        # Keep the strip one line: the first 8 pins, the rest stay reachable in the table.
        for index, entry in enumerate(entries[:8]):
            FavoriteChip(self._chips, entry, on_launch=self._on_launch, on_unpin=self._on_unpin).grid(
                row=0, column=index, padx=(0, 8)
            )
