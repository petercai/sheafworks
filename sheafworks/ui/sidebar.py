"""Navigation rail: All profiles, installed browsers, portable browsers, Add button."""

from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk
from PIL import Image

from sheafworks.ui import theme
from sheafworks.ui.brand import browser_logo
from sheafworks.ui.icons import icon
from sheafworks.ui.resources import asset_path
from sheafworks.ui.view_model import SECTION_ALL, SECTION_INSTALLED, SECTION_PORTABLE, NavItem

SECTION_ICONS = {SECTION_ALL: "layers", SECTION_INSTALLED: "browser", SECTION_PORTABLE: "portable"}
SECTION_LABELS = {SECTION_INSTALLED: "Installed", SECTION_PORTABLE: "Portable"}
log = logging.getLogger(__name__)

ADD_LABEL = "Add portable browser"
ICON_SIZE = 20
BRAND_MARK = 32


def _brand_mark() -> ctk.CTkImage | None:
    """The Sheafworks app icon for the rail header; None (text only) if the asset is missing."""
    path = asset_path("icon.png")
    try:
        image = Image.open(path).convert("RGBA")
    except OSError as error:
        log.warning("brand mark not loaded path=%s error=%s", path, error)
        return None
    return ctk.CTkImage(light_image=image, dark_image=image, size=(BRAND_MARK, BRAND_MARK))


def _item_icon(item: NavItem, foreground: theme.Color) -> ctk.CTkImage:
    """Design option B: the install's own logo; the generic section icon when none ships with it."""
    logo = browser_logo(item.installation, ICON_SIZE * 2) if item.installation is not None else None
    if logo is None:
        return icon(SECTION_ICONS[item.section], foreground, ICON_SIZE)
    return ctk.CTkImage(light_image=logo, dark_image=logo, size=(ICON_SIZE, ICON_SIZE))


class NavRailItem(ctk.CTkFrame):
    """One selectable destination: icon, title, optional path subtitle, profile count."""

    def __init__(
        self,
        master,
        item: NavItem,
        *,
        selected: bool,
        compact: bool,
        on_select: Callable[[str], None],
        on_context: Callable[[NavItem, int, int], None],
    ) -> None:
        self._selected = selected
        super().__init__(master, fg_color=self._background(), corner_radius=24, cursor="hand2")
        self.item = item
        foreground = theme.ON_NAV_SELECTED if selected else theme.TEXT

        self._icon = _item_icon(item, foreground)
        icon_label = ctk.CTkLabel(self, text="", image=self._icon, width=24)
        icon_label.grid(row=0, column=0, rowspan=2, padx=(14, 10), pady=10)
        widgets: list[tk.Misc] = [self, icon_label]

        if not compact:
            self.grid_columnconfigure(1, weight=1)
            show_subtitle = item.section == SECTION_PORTABLE
            title = ctk.CTkLabel(
                self, text=_ellipsize(item.title, 22, keep="head"), anchor="w", text_color=foreground, font=theme.font(13, bold=selected)
            )
            title.grid(row=0, column=1, sticky="sew" if show_subtitle else "ew", pady=(8, 0) if show_subtitle else 10)
            count = ctk.CTkLabel(self, text=str(item.count), text_color=foreground, font=theme.font(12))
            count.grid(row=0, column=2, rowspan=2, padx=(6, 14))
            widgets += [title, count]
            if show_subtitle:
                subtitle = ctk.CTkLabel(
                    self,
                    text=_ellipsize(item.subtitle, 28),
                    anchor="w",
                    text_color=foreground if selected else theme.TEXT_MUTED,
                    font=theme.font(11),
                )
                subtitle.grid(row=1, column=1, sticky="new", pady=(0, 8))
                widgets.append(subtitle)

        for widget in widgets:
            widget.bind("<Button-1>", lambda _event: on_select(item.key))
            widget.bind("<Button-3>", lambda event: on_context(item, event.x_root, event.y_root))
            widget.bind("<Control-Button-1>", lambda event: on_context(item, event.x_root, event.y_root))
            widget.bind("<Enter>", lambda _event: self.configure(fg_color=self._background(hover=True)))
            widget.bind("<Leave>", lambda _event: self.configure(fg_color=self._background()))

    def _background(self, *, hover: bool = False) -> theme.Color | str:
        if self._selected:
            return theme.NAV_SELECTED
        return theme.HOVER if hover else "transparent"


def _ellipsize(text: str, limit: int, *, keep: str = "tail") -> str:
    """Shorten to ``limit`` chars; paths keep their tail (the distinctive part), names their head."""
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…" if keep == "head" else "…" + text[-(limit - 1):]


class NavigationRail(ctk.CTkFrame):
    """Left rail. Emits ``on_select(key)``, ``on_add_portable()``, ``on_remove(item)``, ``on_open_data(item)``;
    ``extra_actions(item)`` adds install-specific menu commands (e.g. Firefox profile moves)."""

    def __init__(
        self,
        master,
        *,
        on_select: Callable[[str], None],
        on_add_portable: Callable[[], None],
        on_remove: Callable[[NavItem], None],
        on_open_data: Callable[[NavItem], None],
        extra_actions: Callable[[NavItem], list[tuple[str, Callable[[], None]]]] = lambda _item: [],
    ) -> None:
        super().__init__(master, fg_color=theme.RAIL, corner_radius=0, width=theme.RAIL_WIDTH)
        self.grid_propagate(False)
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self._on_select = on_select
        self._on_remove = on_remove
        self._on_open_data = on_open_data
        self._extra_actions = extra_actions
        self._items: list[NavItem] = []
        self._selected_key = ""
        self._compact = False

        self._brand = ctk.CTkFrame(self, fg_color="transparent")
        self._brand.grid(row=0, column=0, sticky="ew", padx=12, pady=(20, 12))
        ctk.CTkLabel(self._brand, text="", image=_brand_mark(), width=BRAND_MARK, height=BRAND_MARK).grid(
            row=0, column=0, padx=(10, 10)
        )
        self._brand_title = ctk.CTkLabel(self._brand, text="Sheafworks", font=theme.font(15, bold=True), text_color=theme.TEXT)
        self._brand_title.grid(row=0, column=1, sticky="w")

        self._list = ctk.CTkScrollableFrame(self, fg_color="transparent", scrollbar_button_color=theme.RAIL)
        self._list.grid(row=1, column=0, sticky="nsew", padx=(4, 4))
        self._list.grid_columnconfigure(0, weight=1)

        self._add_button = ctk.CTkButton(
            self,
            text=ADD_LABEL,
            image=icon("plus", theme.ON_FAB, 20),
            height=48,
            corner_radius=16,
            fg_color=theme.FAB,
            hover_color=theme.FAB_HOVER,
            text_color=theme.ON_FAB,
            font=theme.font(13, bold=True),
            command=on_add_portable,
        )
        self._add_button.grid(row=2, column=0, sticky="ew", padx=12, pady=(8, 16))

        self._menu = tk.Menu(self, tearoff=0)
        self._menu_item: NavItem | None = None

    def set_items(self, items: list[NavItem], selected_key: str) -> None:
        self._items = items
        self._selected_key = selected_key
        self._render()

    def set_compact(self, compact: bool) -> None:
        """Collapse to an icon-only strip below the width breakpoint."""
        if compact == self._compact:
            return
        self._compact = compact
        self.configure(width=theme.RAIL_WIDTH_COMPACT if compact else theme.RAIL_WIDTH)
        self._add_button.configure(text="" if compact else ADD_LABEL)
        if compact:
            self._brand_title.grid_remove()
        else:
            self._brand_title.grid()
        self._render()

    def _render(self) -> None:
        for child in self._list.winfo_children():
            child.destroy()
        row = 0
        current_section = ""
        for item in self._items:
            if item.section != current_section and item.section in SECTION_LABELS and not self._compact:
                ctk.CTkLabel(
                    self._list,
                    text=SECTION_LABELS[item.section].upper(),
                    anchor="w",
                    text_color=theme.TEXT_MUTED,
                    font=theme.font(11, bold=True),
                ).grid(row=row, column=0, sticky="ew", padx=14, pady=(14, 4))
                row += 1
            current_section = item.section
            NavRailItem(
                self._list,
                item,
                selected=item.key == self._selected_key,
                compact=self._compact,
                on_select=self._on_select,
                on_context=self._show_context_menu,
            ).grid(row=row, column=0, sticky="ew", pady=2)
            row += 1

    def _show_context_menu(self, item: NavItem, x: int, y: int) -> None:
        if item.installation is None:
            return
        self._menu.delete(0, "end")
        self._menu.add_command(label="Open user data folder", command=lambda: self._on_open_data(item))
        extras = self._extra_actions(item)
        if extras:
            self._menu.add_separator()
        for label, command in extras:
            self._menu.add_command(label=label, command=command)
        if item.is_portable:
            self._menu.add_separator()
            self._menu.add_command(label="Remove from Sheafworks…", command=lambda: self._on_remove(item))
        self._menu.post(x, y)
