"""Give every Sheafworks window the app logo, in the title bar and the Windows taskbar.

CustomTkinter puts its own icon on each CTk / CTkToplevel window 200 ms after it opens,
unless ``iconbitmap`` was called on that window first. ``iconphoto`` alone does not stop
it, so on Windows the logo must be set with ``iconbitmap`` and the ``.ico`` file.
"""

from __future__ import annotations

import logging
import platform
import tkinter as tk

from PIL import Image, ImageTk

from sheafworks.ui.resources import asset_path

# Taskbar grouping id. Without it, a source run is grouped under python.exe and shows its icon.
APP_USER_MODEL_ID = "Sheafworks.Desktop"
ICON_ICO = asset_path("icon.ico")
ICON_PNG = asset_path("icon.png")
PHOTO_SIZE = 128

log = logging.getLogger(__name__)


def set_app_user_model_id() -> None:
    """Make Windows show this process under its own taskbar button and window icon. No-op elsewhere."""
    if platform.system() != "Windows":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        log.info("app user model id set id=%s", APP_USER_MODEL_ID)
    except (AttributeError, OSError) as error:
        log.warning("app user model id not set error=%s", error)


def apply_window_icon(window: tk.Wm) -> None:
    """Put the logo on ``window``: ``.ico`` via iconbitmap on Windows, a PNG photo elsewhere."""
    if platform.system() == "Windows" and ICON_ICO.is_file():
        try:
            window.iconbitmap(str(ICON_ICO))
            return
        except tk.TclError as error:
            log.warning("window icon (ico) not applied error=%s", error)
    if not ICON_PNG.is_file():
        log.warning("window icon missing path=%s", ICON_PNG)
        return
    try:
        image = Image.open(ICON_PNG).convert("RGBA")
        image.thumbnail((PHOTO_SIZE, PHOTO_SIZE), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(image, master=window)
        window.iconphoto(False, photo)
        # Tk keeps no reference; hold one on the window so the image is not freed.
        window._sheafworks_icon = photo  # type: ignore[attr-defined]
    except (OSError, tk.TclError) as error:
        log.warning("window icon (png) not applied error=%s", error)
