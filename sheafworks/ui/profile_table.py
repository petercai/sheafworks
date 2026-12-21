"""Profile data table: fixed header, scrollable rows, empty state."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import customtkinter as ctk

from sheafworks.ui import theme
from sheafworks.ui.avatars import build_avatar_image
from sheafworks.ui.brand import browser_logo, with_brand_badge
from sheafworks.ui.icons import icon
from sheafworks.ui.view_model import ProfileEntry

AVATAR_SIZE = 36


@dataclass(frozen=True)
class RowModel:
    """Everything a row renders; computed by the app from the view-model."""

    entry: ProfileEntry
    subtitle: str
    chips: list[tuple[str, str]]
    last_active: str
    # Formatted disk size; "…" while it is still being measured in the background.
    size: str = "…"
    # Ticked for a bulk action (design B: multi-select + contextual action bar).
    checked: bool = False


@dataclass(frozen=True)
class RowCallbacks:
    on_select: Callable[["ProfileRow"], None]
    on_launch: Callable[[ProfileEntry], None]
    on_open_folder: Callable[[ProfileEntry], None]
    on_more: Callable[[ProfileEntry, int, int], None]
    on_check: Callable[[ProfileEntry, bool], None]


def avatar_image(entry: ProfileEntry, size: int) -> ctk.CTkImage:
    """Avatar with the browser's logo badge (design option B); the ring matches the surface per theme."""
    image = build_avatar_image(entry.profile, size=size * 2)  # 2x source keeps HiDPI crisp
    logo = browser_logo(entry.installation, size)
    if logo is None:
        return ctk.CTkImage(light_image=image, dark_image=image, size=(size, size))
    light, dark = (with_brand_badge(image, logo, ring) for ring in theme.SURFACE)
    return ctk.CTkImage(light_image=light, dark_image=dark, size=(size, size))


def chip(master, label: str, tone: str) -> ctk.CTkLabel:
    background, foreground = theme.CHIP_TONES.get(tone, theme.CHIP_TONES["neutral"])
    return ctk.CTkLabel(
        master,
        text=f"  {label}  ",
        height=22,
        corner_radius=11,
        fg_color=background,
        text_color=foreground,
        font=theme.font(11, bold=True),
    )


def icon_button(master, name: str, color: theme.Color, command, *, size: int = 36) -> ctk.CTkButton:
    return ctk.CTkButton(
        master,
        text="",
        image=icon(name, color, 20),
        width=size,
        height=size,
        corner_radius=size // 2,
        fg_color="transparent",
        hover_color=theme.HOVER,
        command=command,
    )


def _configure_columns(frame: ctk.CTkFrame) -> None:
    """Same column grid for the header and every row.

    Tk's ``minsize`` is in physical pixels while CustomTkinter scales widgets by the display
    scaling (e.g. 125%), so minsizes are scaled too; otherwise scaled row contents outgrow
    them and each row's columns drift away from the header's.
    """
    scale = frame._apply_widget_scaling  # CTk: logical px -> physical px
    frame.grid_columnconfigure(0, minsize=scale(theme.COL_CHECK))
    frame.grid_columnconfigure(1, weight=1, minsize=scale(theme.COL_PROFILE_MIN))
    for column, width in enumerate((theme.COL_STATUS, theme.COL_SIZE, theme.COL_ACTIVE, theme.COL_ACTIONS), start=2):
        frame.grid_columnconfigure(column, minsize=scale(width))


def check_box(master, variable: ctk.BooleanVar, command) -> ctk.CTkCheckBox:
    """Bare 18px checkbox for the selection column."""
    return ctk.CTkCheckBox(master, text="", variable=variable, command=command, width=22, checkbox_width=18,
                           checkbox_height=18, corner_radius=4, border_width=2)


class ProfileRow(ctk.CTkFrame):
    def __init__(self, master, model: RowModel, callbacks: RowCallbacks) -> None:
        super().__init__(master, fg_color=theme.SURFACE, corner_radius=0, height=60)
        self.model = model
        self.entry = model.entry
        self._callbacks = callbacks
        self._selected = False
        _configure_columns(self)

        self._checked = ctk.BooleanVar(value=model.checked)
        self._check = check_box(self, self._checked, self._toggle)
        self._check.grid(row=0, column=0, padx=(16, 0))

        identity = ctk.CTkFrame(self, fg_color="transparent")
        identity.grid(row=0, column=1, sticky="ew", padx=(4, 8), pady=10)
        identity.grid_columnconfigure(1, weight=1)
        self._avatar = avatar_image(model.entry, AVATAR_SIZE)
        avatar = ctk.CTkLabel(identity, text="", image=self._avatar, width=AVATAR_SIZE)
        avatar.grid(row=0, column=0, rowspan=2, padx=(0, 12))
        title = ctk.CTkLabel(
            identity, text=model.entry.profile.display_name, anchor="w", text_color=theme.TEXT, font=theme.font(14, bold=True)
        )
        title.grid(row=0, column=1, sticky="sew")
        subtitle = ctk.CTkLabel(identity, text=model.subtitle, anchor="w", text_color=theme.TEXT_MUTED, font=theme.font(12))
        subtitle.grid(row=1, column=1, sticky="new")

        # width/height=1: an empty CTkFrame would otherwise default to 200x200 and stretch the row.
        chips = ctk.CTkFrame(self, fg_color="transparent", width=1, height=1)
        chips.grid(row=0, column=2, sticky="w", padx=8)
        for index, (label, tone) in enumerate(model.chips[:3]):
            chip(chips, label, tone).grid(row=0, column=index, padx=(0, 6))

        self._size = ctk.CTkLabel(self, text=model.size, anchor="e", text_color=theme.TEXT, font=theme.font(13))
        self._size.grid(row=0, column=3, sticky="e", padx=(8, 16))

        active = ctk.CTkLabel(
            self,
            text=model.last_active or "Unknown",
            anchor="w",
            text_color=theme.TEXT if model.last_active else theme.TEXT_MUTED,
            font=theme.font(13),
        )
        active.grid(row=0, column=4, sticky="w", padx=8)

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=0, column=5, sticky="e", padx=(8, 12))
        icon_button(actions, "play", theme.PRIMARY_TEXT, lambda: callbacks.on_launch(self.entry)).grid(row=0, column=0)
        icon_button(actions, "folder", theme.TEXT_MUTED, lambda: callbacks.on_open_folder(self.entry)).grid(row=0, column=1)
        self._more = icon_button(actions, "more", theme.TEXT_MUTED, self._open_more)
        self._more.grid(row=0, column=2)

        for widget in (self, identity, avatar, title, subtitle, chips, self._size, active):
            widget.bind("<Button-1>", lambda _event: callbacks.on_select(self))
            widget.bind("<Double-Button-1>", self._handle_double_click)
            widget.bind("<Button-3>", self._handle_context)

    def _open_more(self) -> None:
        self._callbacks.on_select(self)
        self._callbacks.on_more(self.entry, self._more.winfo_rootx(), self._more.winfo_rooty() + self._more.winfo_height())

    def _handle_double_click(self, _event) -> None:
        self._callbacks.on_select(self)
        self._callbacks.on_launch(self.entry)

    def _handle_context(self, event) -> None:
        self._callbacks.on_select(self)
        self._callbacks.on_more(self.entry, event.x_root, event.y_root)

    def set_size(self, text: str) -> None:
        """Called on the UI thread once the background size measurement finishes."""
        if self.winfo_exists():
            self._size.configure(text=text)

    def _toggle(self) -> None:
        self._repaint()
        self._callbacks.on_check(self.entry, self._checked.get())

    def toggle(self) -> None:
        """Space on the focused row."""
        self._checked.set(not self._checked.get())
        self._toggle()

    @property
    def checked(self) -> bool:
        return self._checked.get()

    def set_checked(self, checked: bool) -> None:
        self._checked.set(checked)
        self._repaint()

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._repaint()

    def _repaint(self) -> None:
        # Ticked rows share the selected tint, as in the design B mockup.
        self.configure(fg_color=theme.ROW_SELECTED if self._selected or self._checked.get() else theme.SURFACE)


class ProfileTable(ctk.CTkFrame):
    """Outlined card: header row + scrollable body holding rows or an empty state."""

    def __init__(self, master, on_check_all: Callable[[bool], None]) -> None:
        # Card tone = header tone, so the rounded top corners blend into the header row.
        super().__init__(master, fg_color=theme.HEADER_ROW, corner_radius=theme.RADIUS_CARD, border_width=1, border_color=theme.OUTLINE)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.rows: list[ProfileRow] = []

        header = ctk.CTkFrame(self, fg_color=theme.HEADER_ROW, corner_radius=0, height=36)
        header.grid(row=0, column=0, sticky="ew", padx=(1, 1 + theme.SCROLLBAR_GUTTER), pady=(theme.RADIUS_CARD // 2, 0))
        _configure_columns(header)
        self._all = ctk.BooleanVar(value=False)
        check_box(header, self._all, lambda: on_check_all(self._all.get())).grid(row=0, column=0, padx=(16, 0))
        for column, (text, anchor, pad) in enumerate(
            [("PROFILE", "w", (4, 8)), ("STATUS", "w", 8), ("SIZE", "e", (8, 16)), ("LAST ACTIVE", "w", 8), ("ACTIONS", "e", (8, 20))],
            start=1,
        ):
            ctk.CTkLabel(header, text=text, anchor=anchor, text_color=theme.TEXT_MUTED, font=theme.font(11, bold=True)).grid(
                row=0, column=column, sticky="ew", padx=pad, pady=8
            )
        ctk.CTkFrame(self, height=1, fg_color=theme.OUTLINE, corner_radius=0).grid(row=0, column=0, sticky="sew", padx=1)

        self.body = ctk.CTkScrollableFrame(self, fg_color=theme.SURFACE, corner_radius=theme.RADIUS_CARD - 1)
        self.body.grid(row=1, column=0, sticky="nsew", padx=1, pady=(0, 1))
        self.body.grid_columnconfigure(0, weight=1)

    def set_all_checked(self, checked: bool) -> None:
        self._all.set(checked)

    def _clear(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self.rows = []

    def set_rows(self, models: list[RowModel], callbacks: RowCallbacks) -> list[ProfileRow]:
        self._clear()
        for index, model in enumerate(models):
            if index:
                ctk.CTkFrame(self.body, height=1, fg_color=theme.DIVIDER, corner_radius=0).grid(row=index * 2 - 1, column=0, sticky="ew")
            row = ProfileRow(self.body, model, callbacks)
            row.grid(row=index * 2, column=0, sticky="ew")
            self.rows.append(row)
        return self.rows

    def show_empty(self, title: str, message: str, action: tuple[str, Callable[[], None]] | None = None) -> None:
        self._clear()
        box = ctk.CTkFrame(self.body, fg_color="transparent")
        box.grid(row=0, column=0, pady=64)
        ctk.CTkLabel(box, text="", image=icon("info", theme.TEXT_MUTED, 40)).grid(row=0, column=0, pady=(0, 12))
        ctk.CTkLabel(box, text=title, text_color=theme.TEXT, font=theme.font(16, bold=True)).grid(row=1, column=0)
        ctk.CTkLabel(
            box, text=message, text_color=theme.TEXT_MUTED, font=theme.font(13), wraplength=520, justify="center"
        ).grid(row=2, column=0, pady=(6, 16))
        if action is not None:
            label, command = action
            ctk.CTkButton(
                box,
                text=label,
                height=40,
                corner_radius=theme.RADIUS_PILL,
                fg_color=theme.PRIMARY,
                hover_color=theme.PRIMARY_HOVER,
                text_color=theme.ON_PRIMARY,
                font=theme.font(13, bold=True),
                command=command,
            ).grid(row=3, column=0)
