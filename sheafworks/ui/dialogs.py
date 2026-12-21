"""Modal dialogs."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

from sheafworks.avatar_store import IMAGE_SUFFIXES, AvatarError, normalise_avatar
from sheafworks.chrome.browser import ChromeInstallation
from sheafworks.ui import theme
from sheafworks.ui.avatars import build_avatar_image, render_picture
from sheafworks.ui.view_model import ProfileEntry
from sheafworks.ui.window_icon import apply_window_icon

log = logging.getLogger(__name__)


class PortablePickerDialog(ctk.CTkToplevel):
    """Let the user tick which of several scanned portable installs to add."""

    def __init__(self, master, installations: list[ChromeInstallation]) -> None:
        super().__init__(master)
        apply_window_icon(self)
        self.title("Add portable browser")
        self.configure(fg_color=theme.SURFACE)
        self.resizable(False, False)
        self.transient(master)
        self._installations = installations
        self._result: list[ChromeInstallation] = []
        self.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self, text=f"Found {len(installations)} browser installs", font=theme.font(18, bold=True), text_color=theme.TEXT
        ).grid(row=0, column=0, sticky="w", padx=24, pady=(24, 4))
        ctk.CTkLabel(
            self, text="Choose which ones to add to Sheafworks.", font=theme.font(13), text_color=theme.TEXT_MUTED
        ).grid(row=1, column=0, sticky="w", padx=24, pady=(0, 12))

        listing = ctk.CTkScrollableFrame(self, fg_color="transparent", width=520, height=min(240, 64 * len(installations)))
        listing.grid(row=2, column=0, sticky="ew", padx=16)
        self._vars: list[ctk.BooleanVar] = []
        for index, install in enumerate(installations):
            var = ctk.BooleanVar(value=True)
            self._vars.append(var)
            ctk.CTkCheckBox(
                listing,
                text=f"{install.name} · {install.spec.short}\n{install.executable}",
                variable=var,
                font=theme.font(12),
                text_color=theme.TEXT,
            ).grid(row=index, column=0, sticky="w", pady=6, padx=8)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=3, column=0, sticky="e", padx=24, pady=(16, 24))
        ctk.CTkButton(
            buttons,
            text="Cancel",
            width=96,
            height=40,
            corner_radius=theme.RADIUS_PILL,
            fg_color="transparent",
            hover_color=theme.HOVER,
            text_color=theme.PRIMARY_TEXT,
            command=self.destroy,
        ).grid(row=0, column=0, padx=(0, 8))
        ctk.CTkButton(
            buttons,
            text="Add selected",
            width=120,
            height=40,
            corner_radius=theme.RADIUS_PILL,
            fg_color=theme.PRIMARY,
            hover_color=theme.PRIMARY_HOVER,
            text_color=theme.ON_PRIMARY,
            command=self._confirm,
        ).grid(row=0, column=1)
        self.bind("<Escape>", lambda _event: self.destroy())

    def _confirm(self) -> None:
        self._result = [install for install, var in zip(self._installations, self._vars) if var.get()]
        self.destroy()

    def choose(self) -> list[ChromeInstallation]:
        """Block until closed; returns the ticked installs (empty when cancelled)."""
        self.after(50, self._grab)
        self.wait_window()
        return self._result

    def _grab(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
        except Exception:  # noqa: BLE001 - grab can fail if the window closed already
            pass


@dataclass(frozen=True)
class ProfileEdit:
    """What the user asked for in the Edit profile dialog; ``None`` fields mean unchanged."""

    name: str | None
    avatar_source: Path | None
    reset_avatar: bool

    @property
    def is_empty(self) -> bool:
        return self.name is None and self.avatar_source is None and not self.reset_avatar


PREVIEW_SIZE = 96
IMAGE_FILETYPES = [("Images", " ".join(f"*{suffix}" for suffix in IMAGE_SUFFIXES)), ("All files", "*.*")]


class EditProfileDialog(ctk.CTkToplevel):
    """Option A — one modal for the profile name and its Sheafworks custom picture."""

    def __init__(self, master, entry: ProfileEntry, *, chrome_running: bool, focus: str = "name") -> None:
        """``chrome_running``: the browser holds this profile (any family), so renaming is disabled."""
        super().__init__(master)
        apply_window_icon(self)
        self.title("Edit profile")
        self.configure(fg_color=theme.SURFACE)
        self.resizable(False, False)
        self.transient(master)
        self._profile = entry.profile
        self._chrome_running = chrome_running
        self._focus = focus
        # Firefox profiles have no browser picture: "reset" falls back to initials.
        install = entry.installation
        self._own_picture = "initials" if install.is_gecko else f"{install.spec.short} picture"
        # Mutable dialog state: the picked picture (validated) or a reset request.
        self._source: Path | None = None
        self._source_image: Image.Image | None = None
        self._reset = False
        self._result: ProfileEdit | None = None
        self.grid_columnconfigure(0, weight=1, minsize=440)

        ctk.CTkLabel(self, text="Edit profile", font=theme.font(20, bold=True), text_color=theme.TEXT).grid(
            row=0, column=0, sticky="w", padx=24, pady=(24, 0)
        )
        ctk.CTkLabel(
            self,
            text=f"{entry.installation.name} · {entry.profile.folder_label}",
            font=theme.font(12),
            text_color=theme.TEXT_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=24, pady=(0, 16))

        picture = ctk.CTkFrame(self, fg_color="transparent")
        picture.grid(row=2, column=0, sticky="ew", padx=24)
        self._preview = ctk.CTkLabel(picture, text="", width=PREVIEW_SIZE, height=PREVIEW_SIZE)
        self._preview.grid(row=0, column=0, rowspan=3, padx=(0, 20))
        self._choose_button = ctk.CTkButton(
            picture,
            text="Choose image…",
            height=40,
            corner_radius=theme.RADIUS_PILL,
            fg_color="transparent",
            border_width=1,
            border_color=theme.OUTLINE,
            hover_color=theme.HOVER,
            text_color=theme.PRIMARY_TEXT,
            font=theme.font(13, bold=True),
            command=self._choose_image,
        )
        self._choose_button.grid(row=0, column=1, sticky="w")
        self._reset_button = ctk.CTkButton(
            picture,
            text=f"Use {self._own_picture}",
            height=32,
            corner_radius=theme.RADIUS_PILL,
            fg_color="transparent",
            hover_color=theme.HOVER,
            text_color=theme.PRIMARY_TEXT,
            text_color_disabled=theme.TEXT_MUTED,
            font=theme.font(13),
            command=self._use_chrome_picture,
        )
        self._reset_button.grid(row=1, column=1, sticky="w", pady=(4, 0))
        self._picture_hint = ctk.CTkLabel(picture, text="", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w")
        self._picture_hint.grid(row=2, column=1, sticky="w")

        ctk.CTkLabel(self, text="Profile name", font=theme.font(12, bold=True), text_color=theme.TEXT_MUTED).grid(
            row=3, column=0, sticky="w", padx=24, pady=(16, 4)
        )
        self._name_var = ctk.StringVar(value=entry.profile.display_name)
        self._name_var.trace_add("write", lambda *_args: self._refresh())
        self._name_entry = ctk.CTkEntry(
            self,
            textvariable=self._name_var,
            height=44,
            corner_radius=theme.RADIUS_CONTROL,
            border_color=theme.OUTLINE,
            font=theme.font(14),
            state="disabled" if chrome_running else "normal",
        )
        self._name_entry.grid(row=4, column=0, sticky="ew", padx=24)

        next_row = 5
        if chrome_running:
            ctk.CTkLabel(
                self,
                text=(
                    "This Firefox profile is open. Close it to rename it. The picture can still be changed."
                    if install.is_gecko
                    else f"{install.name} is open. Close it to rename this profile — {install.spec.short} would "
                    "undo the change when it exits. The picture can still be changed."
                ),
                wraplength=372,
                justify="left",
                anchor="w",
                corner_radius=theme.RADIUS_CARD,
                fg_color=theme.BANNER_WARNING,
                text_color=theme.ON_BANNER_WARNING,
                font=theme.font(12),
            ).grid(row=next_row, column=0, sticky="ew", padx=24, pady=(16, 0), ipadx=10, ipady=8)
            next_row += 1

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=next_row, column=0, sticky="e", padx=24, pady=(20, 24))
        ctk.CTkButton(
            buttons,
            text="Cancel",
            width=96,
            height=40,
            corner_radius=theme.RADIUS_PILL,
            fg_color="transparent",
            hover_color=theme.HOVER,
            text_color=theme.PRIMARY_TEXT,
            command=self.destroy,
        ).grid(row=0, column=0, padx=(0, 8))
        self._save_button = ctk.CTkButton(
            buttons,
            text="Save",
            width=96,
            height=40,
            corner_radius=theme.RADIUS_PILL,
            fg_color=theme.PRIMARY,
            hover_color=theme.PRIMARY_HOVER,
            text_color=theme.ON_PRIMARY,
            command=self._save,
        )
        self._save_button.grid(row=0, column=1)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Return>", lambda _event: self._save())
        self._refresh()

    # ------------------------------------------------------------------ state
    def _pending_edit(self) -> ProfileEdit:
        typed = self._name_var.get().strip()
        rename = not self._chrome_running and bool(typed) and typed != self._profile.display_name
        return ProfileEdit(name=typed if rename else None, avatar_source=self._source, reset_avatar=self._reset)

    def _shown_profile(self):
        """The profile as it will look after Save (for the preview)."""
        custom = None if self._reset else self._profile.custom_avatar_path
        return replace(self._profile, name=self._name_var.get().strip() or self._profile.name, custom_avatar_path=custom)

    def _refresh(self) -> None:
        size = PREVIEW_SIZE * 2  # 2x source keeps HiDPI crisp
        image = (
            render_picture(self._source_image, size)
            if self._source_image is not None
            else build_avatar_image(self._shown_profile(), size)
        )
        self._preview_image = ctk.CTkImage(light_image=image, dark_image=image, size=(PREVIEW_SIZE, PREVIEW_SIZE))
        self._preview.configure(image=self._preview_image)
        has_custom = self._source is not None or (self._profile.custom_avatar_path is not None and not self._reset)
        self._reset_button.configure(state="normal" if has_custom else "disabled")
        if self._source is not None:
            hint = self._source.name
        elif has_custom:
            hint = "Custom picture · shown in Sheafworks and shortcuts"
        else:
            hint = f"{self._own_picture.capitalize()} · PNG, JPG, WebP, BMP, GIF, ICO"
        self._picture_hint.configure(text=hint)
        self._save_button.configure(state="disabled" if self._pending_edit().is_empty else "normal")

    # ------------------------------------------------------------------ actions
    def _choose_image(self) -> None:
        chosen = filedialog.askopenfilename(parent=self, title="Choose a profile picture", filetypes=IMAGE_FILETYPES)
        if not chosen:
            return
        source = Path(chosen)
        try:
            image = normalise_avatar(source)  # validate now so errors show before Save
        except AvatarError as error:
            log.warning("edit profile picture rejected source=%s error=%s", source, error)
            messagebox.showerror("Edit profile", str(error), parent=self)
            return
        log.info("edit profile picture picked directory=%s source=%s", self._profile.directory, source)
        self._source, self._source_image, self._reset = source, image, False
        self._refresh()

    def _use_chrome_picture(self) -> None:
        self._source, self._source_image = None, None
        self._reset = self._profile.custom_avatar_path is not None
        self._refresh()

    def _save(self) -> None:
        if self._name_var.get().strip() == "" and not self._chrome_running:
            messagebox.showerror("Edit profile", "Profile name cannot be empty.", parent=self)
            return
        edit = self._pending_edit()
        if edit.is_empty:
            return
        self._result = edit
        self.destroy()

    def ask(self) -> ProfileEdit | None:
        """Block until closed; returns the requested changes, or ``None`` when cancelled."""
        self.after(50, self._grab)
        self.wait_window()
        return self._result

    def _grab(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
            target = self._choose_button if self._focus == "picture" or self._chrome_running else self._name_entry
            target.focus_set()
            if target is self._name_entry:
                self._name_entry.select_range(0, "end")
        except Exception:  # noqa: BLE001 - grab can fail if the window closed already
            pass


class NewFirefoxProfileDialog(ctk.CTkToplevel):
    """Firefox needs a profile name up front (Chrome and Edge name new profiles themselves)."""

    def __init__(self, master, installation: ChromeInstallation, taken: list[str]) -> None:
        super().__init__(master)
        apply_window_icon(self)
        self.title("New Firefox profile")
        self.configure(fg_color=theme.SURFACE)
        self.resizable(False, False)
        self.transient(master)
        self._taken = {name.lower() for name in taken}
        self._result: str | None = None
        self.grid_columnconfigure(0, weight=1, minsize=400)
        where = "its portable Data folder" if installation.is_portable else "Firefox's profile folder"

        ctk.CTkLabel(self, text="New Firefox profile", font=theme.font(20, bold=True), text_color=theme.TEXT).grid(
            row=0, column=0, sticky="w", padx=24, pady=(24, 4)
        )
        ctk.CTkLabel(
            self,
            text=f"Created in {installation.name}, {where}, then opened.",
            font=theme.font(12),
            text_color=theme.TEXT_MUTED,
            wraplength=360,
            justify="left",
        ).grid(row=1, column=0, sticky="w", padx=24, pady=(0, 12))
        ctk.CTkLabel(self, text="Profile name", font=theme.font(12, bold=True), text_color=theme.TEXT_MUTED).grid(
            row=2, column=0, sticky="w", padx=24, pady=(0, 4)
        )
        self._name_var = ctk.StringVar()
        self._name_var.trace_add("write", lambda *_args: self._refresh())
        self._entry = ctk.CTkEntry(
            self, textvariable=self._name_var, height=44, corner_radius=theme.RADIUS_CONTROL, border_color=theme.OUTLINE, font=theme.font(14)
        )
        self._entry.grid(row=3, column=0, sticky="ew", padx=24)
        self._error = ctk.CTkLabel(self, text="", font=theme.font(12), text_color=theme.ON_BANNER_WARNING, anchor="w")
        self._error.grid(row=4, column=0, sticky="w", padx=24, pady=(4, 0))

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=5, column=0, sticky="e", padx=24, pady=(12, 24))
        ctk.CTkButton(
            buttons, text="Cancel", width=96, height=40, corner_radius=theme.RADIUS_PILL, fg_color="transparent",
            hover_color=theme.HOVER, text_color=theme.PRIMARY_TEXT, command=self.destroy,
        ).grid(row=0, column=0, padx=(0, 8))
        self._create = ctk.CTkButton(
            buttons, text="Create and open", width=140, height=40, corner_radius=theme.RADIUS_PILL, fg_color=theme.PRIMARY,
            hover_color=theme.PRIMARY_HOVER, text_color=theme.ON_PRIMARY, command=self._confirm,
        )
        self._create.grid(row=0, column=1)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Return>", lambda _event: self._confirm())
        self._refresh()

    def _problem(self) -> str:
        name = self._name_var.get().strip()
        if not name:
            return " "  # keeps the row height; nothing to complain about yet
        if name.lower() in self._taken:
            return "A profile with this name already exists."
        return ""

    def _refresh(self) -> None:
        problem = self._problem()
        self._error.configure(text=problem)
        self._create.configure(state="disabled" if problem else "normal")

    def _confirm(self) -> None:
        if self._problem():
            return
        self._result = self._name_var.get().strip()
        self.destroy()

    def ask(self) -> str | None:
        """Block until closed; returns the new profile's name, or ``None`` when cancelled."""
        self.after(50, self._grab)
        self.wait_window()
        return self._result

    def _grab(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
            self._entry.focus_set()
        except Exception:  # noqa: BLE001 - grab can fail if the window closed already
            pass
