"""Export, Import and Clean up dialogs (design: profile-transfer, decision B).

The table's ticked profiles arrive here; each dialog only asks for options, runs its work on a
``BackgroundTask`` with a progress bar, and shows the result in place.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from sheafworks import __app_name__
from sheafworks.chrome import os_crypt, transfer
from sheafworks.chrome.browser import ChromeInstallation
from sheafworks.chrome.cleanup import CleanupResult, clean_profiles, estimate_profile
from sheafworks.chrome.cleanup_rules import CATEGORIES, LOGOUT, NOTICE, PRESETS, SAFE
from sheafworks.chrome.disk_usage import folder_size, format_size
from sheafworks.chrome.firefox import STORE_LABELS
from sheafworks.chrome.launcher import open_in_file_manager
from sheafworks.chrome.profile_manager import profile_is_locked
from sheafworks.chrome.profiles import ChromeProfile, unique_name
from sheafworks.logging_setup import log_file_path
from sheafworks.ui import theme
from sheafworks.ui.background import BackgroundTask
from sheafworks.ui.profile_table import avatar_image
from sheafworks.ui.view_model import ProfileEntry
from sheafworks.ui.window_icon import apply_window_icon

log = logging.getLogger(__name__)

TIER_TITLES = {
    SAFE: "SAFE — THE BROWSER REBUILDS IT",
    NOTICE: "YOU MAY NOTICE — HISTORY AND TABS",
    LOGOUT: "SIGNS YOU OUT — ASKS AGAIN BEFORE DELETING",
}
SAFE_KEYS = PRESETS["Safe"]
LIST_HEIGHT = 220


# ---------------------------------------------------------------------- building blocks
def pill(master, text: str, command, *, primary: bool = False, width: int = 96) -> ctk.CTkButton:
    return ctk.CTkButton(
        master, text=text, width=width, height=40, corner_radius=theme.RADIUS_PILL, command=command,
        fg_color=theme.PRIMARY if primary else "transparent",
        hover_color=theme.PRIMARY_HOVER if primary else theme.HOVER,
        text_color=theme.ON_PRIMARY if primary else theme.PRIMARY_TEXT,
        font=theme.font(13, bold=True),
    )


def label(master, text: str = "", *, size: int = 13, bold: bool = False, muted: bool = False, wrap: int = 0,
          color: theme.Color | None = None) -> ctk.CTkLabel:
    return ctk.CTkLabel(
        master, text=text, anchor="w", justify="left", wraplength=wrap,
        text_color=color or (theme.TEXT_MUTED if muted else theme.TEXT), font=theme.font(size, bold=bold),
    )


def entry_title(entry: ProfileEntry) -> str:
    return f"{entry.profile.display_name} · {entry.installation.spec.short}"


class Modal(ctk.CTkToplevel):
    """Common frame: fixed width, modal grab, Esc closes (and cancels running work)."""

    WIDTH = 620

    def __init__(self, master, title: str) -> None:
        super().__init__(master)
        apply_window_icon(self)
        self.title(title)
        self.configure(fg_color=theme.SURFACE)
        self.resizable(False, False)
        self.transient(master)
        self.grid_columnconfigure(0, weight=1)
        # A CTk spacer, not grid minsize: CTk scales it with the display (Tk minsize is physical px).
        ctk.CTkFrame(self, width=self.WIDTH, height=1, fg_color="transparent").grid(row=99, column=0)
        self.task: BackgroundTask | None = None
        self.result = None
        self.bind("<Escape>", lambda _event: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

    def close(self) -> None:
        if self.task is not None:
            self.task.cancel.set()
        self.destroy()

    def run(self):
        """Block until closed; returns ``self.result``."""
        self.after(50, self._grab)
        self.wait_window()
        return self.result

    def _grab(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
        except Exception:  # noqa: BLE001 - grab can fail if the window closed already
            pass

    def body(self, row: int, **grid) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", padx=24, **grid)
        frame.grid_columnconfigure(0, weight=1)
        return frame


class ProgressPanel(ctk.CTkFrame):
    def __init__(self, master, on_cancel: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self._title = label(self, "Working…", size=15, bold=True)
        self._title.grid(row=0, column=0, sticky="w")
        self._bar = ctk.CTkProgressBar(self, height=6, progress_color=theme.PRIMARY)
        self._bar.set(0)
        self._bar.grid(row=1, column=0, sticky="ew", pady=8)
        self._detail = label(self, "", size=12, muted=True)
        self._detail.grid(row=2, column=0, sticky="ew")
        pill(self, "Cancel", on_cancel).grid(row=3, column=0, sticky="e", pady=(8, 0))

    def update_progress(self, done: int, total: int, detail: str, title: str) -> None:
        self._title.configure(text=title)
        self._bar.set(done / total if total else 0)
        self._detail.configure(text=detail[-80:])


def profile_list(master, entries: list[ProfileEntry]) -> tuple[ctk.CTkScrollableFrame, list[ctk.CTkLabel]]:
    """Read-only list of the ticked profiles with a right-hand value label per row."""
    listing = ctk.CTkScrollableFrame(master, fg_color="transparent", height=min(LIST_HEIGHT, 52 * len(entries)))
    listing.grid_columnconfigure(1, weight=1)
    values = []
    for index, entry in enumerate(entries):
        ctk.CTkLabel(listing, text="", image=avatar_image(entry, 28)).grid(row=index, column=0, padx=(0, 10), pady=4)
        label(listing, entry_title(entry)).grid(row=index, column=1, sticky="w")
        value = label(listing, "…", muted=True)
        value.grid(row=index, column=2, sticky="e", padx=(8, 4))
        values.append(value)
    return listing, values


# ---------------------------------------------------------------------- export
class ExportDialog(Modal):
    def __init__(self, master, entries: list[ProfileEntry], pinned: set[str], picture_for: Callable[[str], Path | None],
                 default_folder: Path) -> None:
        super().__init__(master, "Export profiles")
        self._entries = entries
        self._pinned = pinned
        self._picture_for = picture_for
        self._estimates: dict[int, tuple[int, int]] = {}
        self._needs_key = os_crypt.supported() and any(not entry.installation.is_gecko for entry in entries)

        label(self, "Export profiles", size=20, bold=True).grid(row=0, column=0, sticky="w", padx=24, pady=(24, 4))
        label(self, "Caches and other data the browser rebuilds are left out. Your profiles here are not changed.",
              muted=True, wrap=self.WIDTH - 48).grid(row=1, column=0, sticky="w", padx=24)
        listing, self._values = profile_list(self, entries)
        listing.grid(row=2, column=0, sticky="ew", padx=16, pady=12)

        self._form = self.body(3)
        self._pass1 = self._pass2 = None
        if self._needs_key:
            box = ctk.CTkFrame(self._form, fg_color=theme.HEADER_ROW, corner_radius=theme.RADIUS_CARD)
            box.grid(row=0, column=0, sticky="ew", pady=(0, 12))
            box.grid_columnconfigure((0, 1), weight=1)
            label(box, "Passphrase for Chrome / Edge logins (needed again on import)", size=12, muted=True).grid(
                row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 4))
            self._pass1 = ctk.CTkEntry(box, show="•", height=38, placeholder_text="Passphrase")
            self._pass2 = ctk.CTkEntry(box, show="•", height=38, placeholder_text="Repeat passphrase")
            self._pass1.grid(row=1, column=0, sticky="ew", padx=(12, 4))
            self._pass2.grid(row=1, column=1, sticky="ew", padx=(4, 12))
            label(box, "Without it, Chrome and Edge sites ask you to sign in again on the new computer. Firefox logins move "
                       "without it.", size=12, muted=True, wrap=self.WIDTH - 80).grid(
                row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(4, 10))
        where = ctk.CTkFrame(self._form, fg_color="transparent")
        where.grid(row=1, column=0, sticky="ew")
        where.grid_columnconfigure(1, weight=1)
        label(where, "Save to", muted=True).grid(row=0, column=0, padx=(0, 8))
        self._path = ctk.CTkEntry(where, height=36)
        self._path.insert(0, str(default_folder / transfer.default_archive_name()))
        self._path.grid(row=0, column=1, sticky="ew")
        pill(where, "Browse…", self._browse).grid(row=0, column=2, padx=(8, 0))
        self._error = label(self._form, " ", size=12, color=theme.DANGER_TEXT)
        self._error.grid(row=2, column=0, sticky="w", pady=(4, 0))

        self._footer = self.body(4, pady=(4, 24))
        self._summary = label(self._footer, f"{len(entries)} profile(s) · measuring…")
        self._summary.grid(row=0, column=0, sticky="w")
        pill(self._footer, "Cancel", self.close).grid(row=0, column=1, padx=(0, 8))
        self._go = pill(self._footer, "Export", self._start, primary=True)
        self._go.grid(row=0, column=2)
        self._mark_running_profiles()
        self.task = BackgroundTask(self, "export-estimate", self._estimate, self._estimated)

    def _mark_running_profiles(self) -> None:
        for value, entry in zip(self._values, self._entries):
            if profile_is_locked(entry.installation, entry.profile):
                value.configure(text=f"{entry.installation.spec.short} is open — skipped", text_color=theme.ON_BANNER_WARNING)

    def _estimate(self, progress, cancel) -> dict[int, tuple[int, int]]:
        result = {}
        for index, entry in enumerate(self._entries):
            if cancel.is_set():
                break
            total = folder_size(entry.profile.profile_path)
            dropped = sum(estimate_profile(entry.installation, entry.profile, SAFE_KEYS).values())
            result[index] = (total, max(total - dropped, 0))
        return result

    def _estimated(self, result, error) -> None:
        self.task = None
        if error or not self.winfo_exists():
            return
        self._estimates = result
        for index, (total, kept) in result.items():
            if not profile_is_locked(self._entries[index].installation, self._entries[index].profile):
                self._values[index].configure(text=f"{format_size(total)} → ~{format_size(kept)}", text_color=theme.TEXT)
        kept = sum(value[1] for value in result.values())
        self._summary.configure(text=f"{len(self._entries)} profile(s) · about {format_size(kept)} before compression")

    def _browse(self) -> None:
        current = Path(self._path.get() or transfer.default_archive_name())
        chosen = filedialog.asksaveasfilename(
            parent=self, title="Save export as", initialdir=str(current.parent), initialfile=current.name,
            defaultextension=".zip", filetypes=[("Profile export", f"*{transfer.SUFFIX}"), ("Zip", "*.zip")],
        )
        if chosen:
            self._path.delete(0, "end")
            self._path.insert(0, chosen)

    def _passphrase(self) -> str | None:
        """The passphrase, "" for none (confirmed), or None when the form is not valid."""
        if not self._needs_key:
            return ""
        first, second = self._pass1.get(), self._pass2.get()
        if first != second:
            self._error.configure(text="The passphrases don't match.")
            return None
        if not first and not messagebox.askyesno(
            __app_name__, "Export without Chrome/Edge logins?\n\nChrome and Edge sites will ask you to sign in again on the "
                          "new computer.", parent=self):
            return None
        return first

    def _start(self) -> None:
        passphrase = self._passphrase()
        if passphrase is None:
            return
        destination = Path(self._path.get().strip()).expanduser()
        if not destination.name:
            self._error.configure(text="Choose where to save the export.")
            return
        if destination.exists() and not messagebox.askyesno(__app_name__, f"Replace {destination.name}?", parent=self):
            return
        if self.task is not None:
            self.task.cancel.set()  # stop estimating; the export measures as it goes
        items = [
            transfer.ExportItem(entry.installation, entry.profile, entry.pin_key in self._pinned, self._picture_for(entry.pin_key))
            for entry in self._entries
        ]
        log.info("export requested profiles=%d destination=%s logins=%s", len(items), destination, bool(passphrase))
        self._form.grid_remove()
        self._footer.grid_remove()
        self._progress = ProgressPanel(self, self.close)
        self._progress.grid(row=5, column=0, sticky="ew", padx=24, pady=(0, 24))
        self.task = BackgroundTask(
            self, "export", lambda progress, cancel: transfer.export_profiles(items, destination, passphrase, progress, cancel),
            self._finished, lambda done, total, detail: self._progress.update_progress(
                done, total, detail, f"Exporting… {format_size(done)} of {format_size(total)}"),
        )

    def _finished(self, report: transfer.ExportReport | None, error: BaseException | None) -> None:
        self.task = None
        self._progress.destroy()
        if isinstance(error, transfer.Cancelled):
            self.close()
            return
        if error is not None:
            messagebox.showerror(__app_name__, f"Export failed:\n{error}\n\nDetails: {log_file_path()}", parent=self)
            self._form.grid()
            self._footer.grid()
            return
        self.result = report
        done = self.body(5, pady=(0, 24))
        label(done, "Export finished", size=16, bold=True).grid(row=0, column=0, sticky="w")
        label(done, f"{report.path.name} · {format_size(report.size)}\n{', '.join(report.exported)}").grid(
            row=1, column=0, sticky="w", pady=(4, 8))
        notes = [
            *(f"{name}: {count} cookies are locked to this PC by the browser and won't work on another computer. Those sites "
              "ask you to sign in once." for name, count in report.machine_bound),
            *(f"Skipped {name}: {reason}." for name, reason in report.skipped),
            *([f"{len(report.errors)} file(s) could not be read. Details: {log_file_path()}"] if report.errors else []),
        ]
        for index, note in enumerate(notes, start=2):
            box = label(done, note, size=12, wrap=self.WIDTH - 72, color=theme.ON_BANNER_WARNING)
            box.configure(fg_color=theme.BANNER_WARNING, corner_radius=10)
            box.grid(row=index, column=0, sticky="ew", pady=2, ipadx=8, ipady=6)
        label(done, "The file holds your logins. Keep it somewhere private and delete it after importing.", size=12,
              muted=True, wrap=self.WIDTH - 48).grid(row=20, column=0, sticky="w", pady=(8, 8))
        buttons = ctk.CTkFrame(done, fg_color="transparent")
        buttons.grid(row=21, column=0, sticky="e")
        pill(buttons, "Show in folder", lambda: open_in_file_manager(report.path.parent), width=130).grid(row=0, column=0, padx=(0, 8))
        pill(buttons, "Done", self.destroy, primary=True).grid(row=0, column=1)


# ---------------------------------------------------------------------- import
NEW_PROFILE = "New profile"


@dataclass
class _ImportRow:
    """One archive profile in the Import dialog: tick, target, As (new / replace) and Default."""

    record: transfer.ArchiveProfile
    checked: ctk.BooleanVar
    target: ctk.StringVar
    choices: dict[str, tuple[ChromeInstallation, str]]
    note: ctk.CTkLabel
    as_var: ctk.StringVar
    as_menu: ctk.CTkOptionMenu | None
    default: ctk.BooleanVar
    default_box: ctk.CTkCheckBox | None
    # As label -> (directory to replace, its display name); refreshed when the target changes.
    replaceable: dict[str, tuple[str, str]]

    def destination(self) -> tuple[ChromeInstallation, str] | None:
        return self.choices.get(self.target.get())

    def replace(self) -> tuple[str, str] | None:
        return self.replaceable.get(self.as_var.get())


def replace_choices(profiles: list[ChromeProfile]) -> dict[str, tuple[str, str]]:
    """As-menu labels for the target's profiles; the folder is added only when names repeat."""
    result: dict[str, tuple[str, str]] = {}
    for profile in profiles:
        label_text = f"Replace “{profile.display_name}”"
        if label_text in result:
            label_text = f"{label_text} ({profile.folder_label})"
        result[label_text] = (profile.directory, profile.display_name)
    return result


class ImportDialog(Modal):
    WIDTH = 860

    def __init__(self, master, installations: list[ChromeInstallation],
                 existing_profiles: Callable[[ChromeInstallation, str], list[ChromeProfile]], start_folder: Path) -> None:
        super().__init__(master, "Import profiles")
        self._installations = installations
        self._existing_profiles = existing_profiles
        self._start_folder = start_folder
        self._manifest: transfer.Manifest | None = None
        self._rows: list[_ImportRow] = []

        label(self, "Import profiles", size=20, bold=True).grid(row=0, column=0, sticky="w", padx=24, pady=(24, 8))
        pick = self.body(1)
        pick.grid_columnconfigure(0, weight=1)
        self._path = ctk.CTkEntry(pick, height=36, placeholder_text="Choose an export file (.sheaf.zip)")
        self._path.grid(row=0, column=0, sticky="ew")
        pill(pick, "Browse…", self._browse).grid(row=0, column=1, padx=(8, 0))
        self._meta = label(pick, "", size=12, muted=True)
        self._meta.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        self._listing = ctk.CTkScrollableFrame(self, fg_color="transparent", height=LIST_HEIGHT)
        self._listing.grid(row=2, column=0, sticky="ew", padx=16, pady=8)
        self._listing.grid_columnconfigure(1, weight=1)

        self._form = self.body(3)
        self._replace_note = label(self._form, "", size=12, wrap=self.WIDTH - 72, color=theme.ON_BANNER_WARNING)
        self._replace_note.configure(fg_color=theme.BANNER_WARNING, corner_radius=10)
        self._pass = ctk.CTkEntry(self._form, show="•", height=38, placeholder_text="Passphrase used at export (Chrome / Edge logins)")
        self._pass_note = label(self._form, "", size=12, muted=True, wrap=self.WIDTH - 48)
        self._error = label(self._form, " ", size=12, color=theme.DANGER_TEXT)
        self._error.grid(row=2, column=0, sticky="w")

        self._footer = self.body(4, pady=(4, 24))
        label(self._footer, "Close Chrome and Edge before importing.", size=12, muted=True).grid(row=0, column=0, sticky="w")
        pill(self._footer, "Cancel", self.close).grid(row=0, column=1, padx=(0, 8))
        self._go = pill(self._footer, "Import", self._start, primary=True, width=110)
        self._go.grid(row=0, column=2)
        self._refresh()
        self.after(150, self._browse)  # the first thing to do is pick a file

    def _browse(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self, title="Choose a profile export", initialdir=str(self._start_folder),
            filetypes=[("Profile export", f"*{transfer.SUFFIX}"), ("Zip", "*.zip"), ("All files", "*.*")],
        )
        if chosen:
            self._load(Path(chosen))

    def _load(self, path: Path) -> None:
        try:
            manifest = transfer.read_manifest(path)
        except transfer.TransferError as error:
            messagebox.showerror(__app_name__, str(error), parent=self)
            return
        self._manifest = manifest
        self._path.delete(0, "end")
        self._path.insert(0, str(path))
        origin = {"win32": "a Windows PC", "darwin": "a Mac"}.get(manifest.platform, "a Linux PC")
        self._meta.configure(text=f"Exported {manifest.created[:10]} from {origin} · {len(manifest.profiles)} profile(s)")
        for child in self._listing.winfo_children():
            child.destroy()
        self._rows = [self._add_row(index, record) for index, record in enumerate(manifest.profiles)]
        self._show_passphrase(manifest)
        self._refresh()

    def _add_row(self, index: int, record: transfer.ArchiveProfile) -> _ImportRow:
        targets = transfer.targets_for(record, self._installations)
        choices = {
            (f"{install.name} · {STORE_LABELS[origin]}" if origin else install.name): (install, origin) for install, origin in targets
        }
        checked = ctk.BooleanVar(value=bool(choices))
        box = ctk.CTkCheckBox(self._listing, text="", variable=checked, width=22, command=self._refresh,
                              state="normal" if choices else "disabled")
        box.grid(row=index * 2, column=0, padx=(4, 8), pady=(6, 0))
        label(self._listing, f"{record.name} · {record.family.title()}").grid(row=index * 2, column=1, sticky="w", pady=(6, 0))
        target = ctk.StringVar(value=next(iter(choices), ""))
        note = label(self._listing, "", size=12, color=theme.ON_BANNER_WARNING)
        note.grid(row=index * 2 + 1, column=1, columnspan=4, sticky="w")
        row = _ImportRow(record, checked, target, choices, note, ctk.StringVar(value=NEW_PROFILE), None,
                         ctk.BooleanVar(value=False), None, {})
        if not choices:
            note.configure(text=f"{record.family.title()} isn't installed here. Install it, or add a portable copy, then import.")
            return row
        ctk.CTkOptionMenu(self._listing, values=list(choices), variable=target, width=210, height=32,
                          command=lambda _value: self._target_changed(row)).grid(row=index * 2, column=2, sticky="e", pady=(6, 0))
        row.as_menu = ctk.CTkOptionMenu(self._listing, values=[NEW_PROFILE], variable=row.as_var, width=190, height=32,
                                        command=lambda _value: self._refresh())
        row.as_menu.grid(row=index * 2, column=3, sticky="e", padx=(8, 0), pady=(6, 0))
        row.default_box = ctk.CTkCheckBox(self._listing, text="Default", variable=row.default, width=80,
                                          command=lambda: self._default_ticked(row))
        row.default_box.grid(row=index * 2, column=4, sticky="e", padx=(8, 4), pady=(6, 0))
        self._load_replaceable(row)
        return row

    def _load_replaceable(self, row: _ImportRow) -> None:
        """The As menu lists the chosen target's profiles (same browser only)."""
        destination = row.destination()
        row.replaceable = replace_choices(self._existing_profiles(*destination)) if destination else {}
        if row.as_menu is not None:
            row.as_menu.configure(values=[NEW_PROFILE, *row.replaceable])
        if row.as_var.get() not in row.replaceable:
            row.as_var.set(NEW_PROFILE)

    def _target_changed(self, row: _ImportRow) -> None:
        self._load_replaceable(row)
        self._default_ticked(row)

    def _default_ticked(self, row: _ImportRow) -> None:
        """One default per target: ticking a row clears the others aimed at the same place."""
        if row.default.get():
            for other in self._rows:
                if other is not row and other.target.get() == row.target.get():
                    other.default.set(False)
        self._refresh()

    def _show_passphrase(self, manifest: transfer.Manifest) -> None:
        self._pass.grid_remove()
        self._pass_note.grid_remove()
        if not manifest.has_login_keys:
            return
        if os_crypt.supported():
            self._pass.grid(row=0, column=0, sticky="ew")
            self._pass_note.configure(text="Skip it and the profiles still import; Chrome and Edge sites will ask you to sign in.")
        else:
            self._pass_note.configure(text="Chrome/Edge logins in this export can only be restored on Windows; sites will ask "
                                           "you to sign in.")
        self._pass_note.grid(row=1, column=0, sticky="w", pady=(4, 0))

    def _requests(self) -> list[transfer.ImportRequest]:
        return [
            transfer.ImportRequest(row.record, *row.destination(), replace=(row.replace() or ("", ""))[0],
                                   make_default=row.default.get())
            for row in self._rows
            if row.checked.get() and row.destination()
        ]

    def _refresh(self) -> None:
        replaced: list[str] = []
        for row in self._rows:
            destination = row.destination()
            if destination is None:
                continue
            install, origin = destination
            active = row.checked.get()
            if row.default_box is not None:
                row.default_box.configure(state="normal" if active else "disabled")
            old = row.replace()
            if old is not None:
                row.note.configure(text="")
                if active:
                    replaced.append(f"“{old[1]}” ({install.name})")
                continue
            final = unique_name(row.record.name, [profile.display_name for profile in self._existing_profiles(install, origin)])
            row.note.configure(text=f"Name taken — becomes “{final}”" if final != row.record.name and active else "")
        self._show_replace_note(replaced)
        requests = self._requests()
        targets = [(id(request.installation), request.replace) for request in requests if request.replace]
        clash = len(targets) != len(set(targets))
        self._error.configure(text="Two rows replace the same profile; pick a different one for one of them." if clash else " ")
        count = len(requests)
        self._go.configure(text=f"Import {count}" if count else "Import", state="normal" if count and not clash else "disabled")

    def _show_replace_note(self, replaced: list[str]) -> None:
        if not replaced:
            self._replace_note.grid_remove()
            return
        many = len(replaced) > 1
        self._replace_note.configure(
            text=f"Replacing moves the current {', '.join(replaced)} to the Recycle Bin. "
                 f"{'Their' if many else 'Its'} shortcuts and pins now open the imported {'copies' if many else 'copy'}.")
        self._replace_note.grid(row=3, column=0, sticky="ew", pady=(0, 6), ipadx=8, ipady=6)

    def _start(self) -> None:
        requests = self._requests()
        if not requests or self._manifest is None:
            return
        passphrase = self._pass.get() if self._pass.winfo_ismapped() else ""
        try:
            transfer.unlock_keys(self._manifest, passphrase)  # wrong passphrase: say so before any work
        except os_crypt.OsCryptError as error:
            self._error.configure(text=str(error))
            return
        manifest = self._manifest
        log.info("import requested archive=%s profiles=%d logins=%s", manifest.path, len(requests), bool(passphrase))
        self._form.grid_remove()
        self._footer.grid_remove()
        self._progress = ProgressPanel(self, self.close)
        self._progress.grid(row=5, column=0, sticky="ew", padx=24, pady=(0, 24))
        self.task = BackgroundTask(
            self, "import", lambda progress, cancel: transfer.import_profiles(manifest, requests, passphrase, progress, cancel),
            self._finished, lambda done, total, detail: self._progress.update_progress(done, total, detail, "Importing…"),
        )

    def _finished(self, outcomes: list[transfer.ImportOutcome] | None, error: BaseException | None) -> None:
        self.task = None
        self._progress.destroy()
        if error is not None:
            messagebox.showerror(__app_name__, f"Import failed:\n{error}\n\nDetails: {log_file_path()}", parent=self)
            self._form.grid()
            self._footer.grid()
            return
        self.result = outcomes
        added = [outcome for outcome in outcomes if outcome.ok]
        failed = [outcome for outcome in outcomes if not outcome.ok]
        done = self.body(5, pady=(0, 24))
        label(done, "Import finished", size=16, bold=True).grid(row=0, column=0, sticky="w")
        def described(outcome: transfer.ImportOutcome) -> str:
            tags = [*(["replaced"] if outcome.replaced else []), *(["default"] if outcome.made_default else [])]
            return f"{outcome.name} ({', '.join(tags)})" if tags else outcome.name

        summary = f"{len(added)} profile(s) added: {', '.join(map(described, added))}." if added else "No profiles were added."
        label(done, summary, wrap=self.WIDTH - 48).grid(row=1, column=0, sticky="w", pady=(4, 8))
        dropped = [(outcome.name, outcome.stats.dropped) for outcome in added if outcome.stats and outcome.stats.dropped]
        notes = [
            *(f"{name}: {count} cookies were locked to the old PC and were dropped." for name, count in dropped),
            *(f"{outcome.name}: imported, but not made the default — {outcome.default_note}" for outcome in added if outcome.default_note),
            *(f"{outcome.name}: {outcome.trash_note}" for outcome in added if outcome.trash_note),
            *(f"Not imported — {outcome.request.profile.name}: {outcome.message}" for outcome in failed),
        ]
        for index, note in enumerate(notes, start=2):
            box = label(done, note, size=12, wrap=self.WIDTH - 72, color=theme.ON_BANNER_WARNING)
            box.configure(fg_color=theme.BANNER_WARNING, corner_radius=10)
            box.grid(row=index, column=0, sticky="ew", pady=2, ipadx=8, ipady=6)
        pill(done, "Done", self.destroy, primary=True).grid(row=20, column=0, sticky="e", pady=(8, 0))


# ---------------------------------------------------------------------- clean up
class CleanupDialog(Modal):
    WIDTH = 660

    def __init__(self, master, entries: list[ProfileEntry]) -> None:
        super().__init__(master, "Clean up profiles")
        self._entries = entries
        self._estimates: dict[str, int] = {}
        self._vars: dict[str, ctk.BooleanVar] = {}
        self._sizes: dict[str, ctk.CTkLabel] = {}
        self._applying_preset = False

        head = self.body(0, pady=(24, 8))
        label(head, "Clean up profiles", size=20, bold=True).grid(row=0, column=0, sticky="w")
        names = ", ".join(entry.profile.display_name for entry in entries[:3]) + (f" +{len(entries) - 3}" if len(entries) > 3 else "")
        label(head, names, muted=True).grid(row=0, column=1, sticky="e")
        self._preset = ctk.CTkSegmentedButton(head, values=[*PRESETS, "Custom"], command=self._apply_preset, height=34,
                                              font=theme.font(13, bold=True))
        self._preset.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))

        self._form = self.body(1)
        row = 0
        for tier in (SAFE, NOTICE, LOGOUT):
            dot, text = theme.TIER_COLORS[tier]
            heading = ctk.CTkFrame(self._form, fg_color="transparent")
            heading.grid(row=row, column=0, columnspan=2, sticky="w", pady=(10, 2))
            ctk.CTkFrame(heading, width=8, height=8, corner_radius=4, fg_color=dot).grid(row=0, column=0, padx=(2, 8))
            label(heading, TIER_TITLES[tier], size=11, bold=True, color=text).grid(row=0, column=1)
            row += 1
            for category in (c for c in CATEGORIES if c.tier == tier):
                var = ctk.BooleanVar(value=False)
                self._vars[category.key] = var
                caption = f"{category.label}  ·  {category.detail}" if category.detail else category.label
                ctk.CTkCheckBox(self._form, text=caption, variable=var, command=self._changed, font=theme.font(13),
                                text_color=theme.TEXT, checkbox_width=18, checkbox_height=18).grid(row=row, column=0, sticky="w", pady=2)
                size = label(self._form, "…", muted=True)
                size.grid(row=row, column=1, sticky="e")
                self._sizes[category.key] = size
                row += 1
        self._form.grid_columnconfigure(1, minsize=90)
        locked = [entry for entry in entries if profile_is_locked(entry.installation, entry.profile)]
        self._warning = label(self._form, "", size=12, wrap=self.WIDTH - 48, color=theme.ON_BANNER_WARNING)
        if locked:
            browsers = sorted({entry.installation.spec.short for entry in locked})
            self._warning.configure(text=f"{' and '.join(browsers)} is open: {', '.join(e.profile.display_name for e in locked)} "
                                         "will be skipped until it's closed.")
            self._warning.grid(row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))

        self._footer = self.body(2, pady=(12, 24))
        self._summary = label(self._footer, "Measuring…")
        self._summary.grid(row=0, column=0, sticky="w")
        pill(self._footer, "Cancel", self.close).grid(row=0, column=1, padx=(0, 8))
        self._go = pill(self._footer, "Clean up", self._start, primary=True, width=110)
        self._go.grid(row=0, column=2)
        self._preset.set("Recommended")
        self._apply_preset("Recommended")
        self.task = BackgroundTask(self, "cleanup-estimate", self._estimate, self._estimated)

    def _estimate(self, progress, cancel) -> dict[str, int]:
        totals = {category.key: 0 for category in CATEGORIES}
        for entry in self._entries:
            if cancel.is_set():
                break
            for key, size in estimate_profile(entry.installation, entry.profile).items():
                totals[key] += size
        return totals

    def _estimated(self, totals, error) -> None:
        self.task = None
        if error or not self.winfo_exists():
            return
        self._estimates = totals
        for key, size in totals.items():
            self._sizes[key].configure(text=("~" if key == "vacuum" else "") + format_size(size))
        self._changed()

    def _apply_preset(self, name: str) -> None:
        if name not in PRESETS:
            return
        self._applying_preset = True
        for key, var in self._vars.items():
            var.set(key in PRESETS[name])
        self._applying_preset = False
        self._changed()

    def _chosen(self) -> list[str]:
        return [key for key, var in self._vars.items() if var.get()]

    def _changed(self) -> None:
        chosen = set(self._chosen())
        if not self._applying_preset:
            self._preset.set(next((name for name, keys in PRESETS.items() if keys == chosen), "Custom"))
        frees = sum(self._estimates.get(key, 0) for key in chosen)
        text = f"Frees about {format_size(frees)} · close the browsers first" if self._estimates else "Measuring…"
        self._summary.configure(text=text)
        self._go.configure(state="normal" if chosen else "disabled")

    def _start(self) -> None:
        chosen = self._chosen()
        risky = [c.label for c in CATEGORIES if c.key in chosen and c.tier == LOGOUT]
        if risky and not messagebox.askyesno(
            __app_name__, f"Delete {', '.join(risky).lower()}?\n\nThis signs you out of websites in these profiles. It can't be "
                          "undone.", icon="warning", default="no", parent=self):
            return
        if self.task is not None:
            self.task.cancel.set()
        items = [(entry.installation, entry.profile) for entry in self._entries]
        log.info("cleanup requested profiles=%d categories=%s", len(items), chosen)
        self._form.grid_remove()
        self._footer.grid_remove()
        self._progress = ProgressPanel(self, self.close)
        self._progress.grid(row=3, column=0, sticky="ew", padx=24, pady=(8, 24))
        self.task = BackgroundTask(
            self, "cleanup", lambda progress, cancel: clean_profiles(items, chosen, progress, cancel), self._finished,
            lambda done, total, detail: self._progress.update_progress(done, total, detail, f"Cleaning up… {done} of {total}"),
        )

    def _finished(self, results: list[CleanupResult] | None, error: BaseException | None) -> None:
        self.task = None
        self._progress.destroy()
        if error is not None:
            messagebox.showerror(__app_name__, f"Clean up failed:\n{error}\n\nDetails: {log_file_path()}", parent=self)
            self.destroy()
            return
        self.result = results
        cleaned = [result for result in results if not result.skipped]
        before = sum(result.before for result in cleaned)
        after = sum(result.after for result in cleaned)
        done = self.body(3, pady=(8, 24))
        label(done, f"Cleaned up {len(cleaned)} profile(s)", size=16, bold=True).grid(row=0, column=0, sticky="w")
        label(done, f"Freed {format_size(max(before - after, 0))} · {format_size(before)} → {format_size(after)}").grid(
            row=1, column=0, sticky="w", pady=(4, 8))
        notes = [
            *(f"Skipped {r.profile.display_name}: {r.skipped}" for r in results if r.skipped),
            *([f"Some files could not be removed. Details: {log_file_path()}"] if any(r.errors for r in results) else []),
        ]
        for index, note in enumerate(notes, start=2):
            box = label(done, note, size=12, wrap=self.WIDTH - 72, color=theme.ON_BANNER_WARNING)
            box.configure(fg_color=theme.BANNER_WARNING, corner_radius=10)
            box.grid(row=index, column=0, sticky="ew", pady=2, ipadx=8, ipady=6)
        pill(done, "Done", self.destroy, primary=True).grid(row=20, column=0, sticky="e", pady=(8, 0))
