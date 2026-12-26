"""Launch a browser (Chrome, Edge, Firefox) with a specific profile and open profile folders."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from sheafworks.chrome.browser import ChromeInstallation
from sheafworks.chrome.profiles import ChromeProfile, next_profile_directory

log = logging.getLogger(__name__)


def profile_launch_args(
    installation: ChromeInstallation,
    directory: str,
    extra_args: list[str] | None = None,
) -> list[str]:
    """Command line for one profile.

    Chromium: ``--user-data-dir`` makes portable installs self-contained. Firefox: ``directory``
    is the profile's absolute path; ``-profile`` starts it as its own instance.
    """
    if installation.is_gecko:
        return [str(installation.executable), "-profile", directory, *(extra_args or [])]
    return [
        str(installation.executable),
        f"--profile-directory={directory}",
        f"--user-data-dir={installation.user_data_dir}",
        *(extra_args or []),
    ]


def _spawn_detached(args: list[str]) -> subprocess.Popen[bytes] | None:
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        process = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=sys.platform != "win32",
            creationflags=creationflags,
        )
    except OSError as error:
        log.error("spawn failed args=%s error=%s", args, error)
        return None
    log.info("spawned pid=%s args=%s", process.pid, args)
    return process


def launch_profile(
    installation: ChromeInstallation,
    profile: ChromeProfile,
    *,
    extra_args: list[str] | None = None,
) -> subprocess.Popen[bytes] | None:
    return _spawn_detached(profile_launch_args(installation, profile.directory, extra_args))


def launch_new_profile_window(
    installation: ChromeInstallation,
    *,
    extra_args: list[str] | None = None,
) -> tuple[str | None, subprocess.Popen[bytes] | None]:
    directory = next_profile_directory(installation)
    process = _spawn_detached(profile_launch_args(installation, directory, extra_args))
    if process is None:
        return None, None
    return directory, process


def launch_installation(installation: ChromeInstallation) -> subprocess.Popen[bytes] | None:
    """Start the browser on its own data folder (first run of a portable install creates it)."""
    if installation.is_gecko:
        # Portable Firefox: PortableApps' own profile folder; installed Firefox: its default profile.
        own = installation.user_data_dir / "profile"
        extra = ["-profile", str(own)] if installation.is_portable else []
        if installation.is_portable:
            own.mkdir(parents=True, exist_ok=True)
        return _spawn_detached([str(installation.executable), *extra])
    return _spawn_detached([str(installation.executable), f"--user-data-dir={installation.user_data_dir}"])


def open_in_file_manager(path: Path) -> bool:
    """Reveal a folder in Finder / Explorer / the desktop file manager."""
    if not path.exists():
        log.warning("open folder skipped reason=missing path=%s", path)
        return False
    opener = {"darwin": "open", "win32": "explorer"}.get(sys.platform, "xdg-open")
    try:
        subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        log.error("open folder failed opener=%s path=%s error=%s", opener, path, error)
        return False
    return True


def open_profile_folder(profile: ChromeProfile) -> bool:
    return open_in_file_manager(profile.profile_path)


def open_user_data_folder(installation: ChromeInstallation) -> bool:
    return open_in_file_manager(installation.user_data_dir)
