"""Safely rename, delete and make default profiles of any browser family (Firefox details live in firefox.py)."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from sheafworks.chrome import firefox
from sheafworks.chrome.browser import ChromeInstallation
from sheafworks.chrome.profiles import ChromeProfile, load_profiles
from sheafworks.chrome.errors import ProfileActionError

log = logging.getLogger(__name__)

__all__ = [
    "ProfileActionError",
    "chrome_is_running",
    "default_blocker",
    "delete_profile",
    "move_to_trash",
    "profile_is_locked",
    "register_profile",
    "rename_profile",
    "set_default",
    "set_default_profile",
    "write_preferences_name",
]


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ProfileActionError(f"Unexpected JSON structure in {path.name}.")
    return data


def _write_json(path: Path, data: dict[str, Any]) -> None:
    """Atomic: a half-written Local State would make the browser drop every profile."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".sheaf-tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(path)


def chrome_is_running(installation: ChromeInstallation) -> bool:
    """Chromium (Chrome, Edge) holds a lock file in its user data folder while it runs."""
    lock_candidates = [
        installation.user_data_dir / "SingletonLock",
        installation.user_data_dir / "lockfile",
    ]
    return any(candidate.exists() for candidate in lock_candidates)


def profile_is_locked(installation: ChromeInstallation, profile: ChromeProfile) -> bool:
    """Whether the browser currently holds this profile (Firefox: per profile; Chromium: per user data folder)."""
    if installation.is_gecko:
        return firefox.profile_is_locked(profile.profile_path)
    return chrome_is_running(installation)


def rename_profile(
    installation: ChromeInstallation,
    profile: ChromeProfile,
    new_name: str,
) -> None:
    if installation.is_gecko:
        firefox.require_unlocked(profile, "rename")
        firefox.rename_firefox_profile(installation, profile, new_name)
        return
    trimmed = new_name.strip()
    if not trimmed:
        raise ProfileActionError("Profile name cannot be empty.")
    if trimmed == profile.display_name:
        log.info("rename profile skipped, name unchanged directory=%s", profile.directory)
        return
    # Chrome rewrites Local State from memory on exit, which would silently undo the rename.
    if chrome_is_running(installation):
        log.warning("rename profile refused, chrome running user_data=%s", installation.user_data_dir)
        raise ProfileActionError(f"Close all {installation.name} windows before renaming a profile.")

    log.info(
        "rename profile directory=%s registered=%s old=%r new=%r",
        profile.directory,
        profile.is_registered,
        profile.display_name,
        trimmed,
    )
    # Unregistered profiles have no Local State entry; only their Preferences are updated.
    if profile.is_registered:
        _rename_in_local_state(installation, profile, trimmed)

    write_preferences_name(profile.profile_path, trimmed)
    log.info("rename profile done directory=%s", profile.directory)


def write_preferences_name(profile_path: Path, name: str) -> None:
    """Chromium also keeps the name in the profile's own Preferences; best effort."""
    preferences_path = profile_path / "Preferences"
    if not preferences_path.is_file():
        return
    try:
        preferences = _read_json(preferences_path)
        profile_prefs = preferences.setdefault("profile", {})
        if isinstance(profile_prefs, dict):
            profile_prefs["name"] = name
            _write_json(preferences_path, preferences)
    except (json.JSONDecodeError, OSError, ProfileActionError) as error:
        log.warning("preferences rename skipped path=%s error=%s", preferences_path, error)


def register_profile(installation: ChromeInstallation, directory: str, info: dict[str, Any]) -> None:
    """List a profile folder (e.g. an imported one) in Local State so the browser shows it."""
    local_state_path = installation.local_state_path
    local_state = _read_json(local_state_path) if local_state_path.is_file() else {}
    section = local_state.setdefault("profile", {})
    cache = section.setdefault("info_cache", {})
    if not isinstance(cache, dict):
        raise ProfileActionError("Profile metadata is invalid in Local State.")
    cache[directory] = info
    order = section.get("profiles_order")
    if isinstance(order, list) and directory not in order:
        order.append(directory)
    _write_json(local_state_path, local_state)
    log.info("profile registered user_data=%s directory=%s name=%r", installation.user_data_dir, directory, info.get("name"))


def _rename_in_local_state(installation: ChromeInstallation, profile: ChromeProfile, new_name: str) -> None:
    local_state_path = installation.local_state_path
    if not local_state_path.is_file():
        raise ProfileActionError("Chrome Local State file was not found.")

    local_state = _read_json(local_state_path)
    profile_section = local_state.setdefault("profile", {})
    info_cache = profile_section.get("info_cache")
    if not isinstance(info_cache, dict) or profile.directory not in info_cache:
        raise ProfileActionError(f"Profile '{profile.directory}' was not found in Local State.")

    entry = info_cache[profile.directory]
    if not isinstance(entry, dict):
        raise ProfileActionError("Profile metadata is invalid in Local State.")

    entry["name"] = new_name
    entry["is_using_default_name"] = False
    _write_json(local_state_path, local_state)


def move_to_trash(path: Path) -> None:
    if not path.exists():
        return

    if sys.platform == "darwin":
        escaped = str(path).replace('"', '\\"')
        script = f'tell application "Finder" to delete POSIX file "{escaped}"'
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise ProfileActionError(f"Could not move profile folder to Trash: {result.stderr.strip()}")
        return

    if sys.platform == "win32":
        escaped = str(path).replace("'", "''")
        command = (
            "Add-Type -AssemblyName Microsoft.VisualBasic; "
            f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('{escaped}', "
            "'OnlyErrorDialogs', 'SendToRecycleBin')"
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise ProfileActionError(f"Could not move profile folder to Recycle Bin: {result.stderr.strip()}")
        return

    trash_dir = Path.home() / ".local/share/Trash/files"
    trash_dir.mkdir(parents=True, exist_ok=True)
    destination = trash_dir / path.name
    counter = 1
    while destination.exists():
        destination = trash_dir / f"{path.name}.{counter}"
        counter += 1
    shutil.move(str(path), str(destination))


def delete_profile(installation: ChromeInstallation, profile: ChromeProfile) -> None:
    if installation.is_gecko:
        # profiles.ini first: a listed folder that is gone would confuse Firefox's profile manager.
        firefox.unlist_firefox_profile(installation, profile)
        log.info("delete profile family=firefox path=%s", profile.profile_path)
        move_to_trash(profile.profile_path)
        log.info("delete profile done path=%s", profile.profile_path)
        return
    if chrome_is_running(installation):
        raise ProfileActionError(f"Close all {installation.name} windows before deleting a profile.")

    remaining = [item for item in load_profiles(installation) if item.directory != profile.directory]
    if not remaining and profile.is_registered:
        raise ProfileActionError(f"Cannot delete the last remaining {installation.spec.short} profile.")

    log.info("delete profile directory=%s registered=%s path=%s", profile.directory, profile.is_registered, profile.profile_path)
    if profile.is_registered:
        _remove_from_local_state(installation, profile, remaining)
    move_to_trash(profile.profile_path)
    log.info("delete profile done directory=%s", profile.directory)


def _remove_from_local_state(
    installation: ChromeInstallation,
    profile: ChromeProfile,
    remaining: list[ChromeProfile],
) -> None:
    local_state_path = installation.local_state_path
    if not local_state_path.is_file():
        raise ProfileActionError("Chrome Local State file was not found.")

    local_state = _read_json(local_state_path)
    profile_section = local_state.setdefault("profile", {})
    info_cache = profile_section.get("info_cache")
    if not isinstance(info_cache, dict) or profile.directory not in info_cache:
        raise ProfileActionError(f"Profile '{profile.directory}' was not found in Local State.")

    del info_cache[profile.directory]

    if profile_section.get("last_used") == profile.directory and remaining:
        profile_section["last_used"] = remaining[0].directory

    active_profiles = profile_section.get("last_active_profiles")
    if isinstance(active_profiles, list):
        profile_section["last_active_profiles"] = [
            directory for directory in active_profiles if directory != profile.directory
        ]

    _write_json(local_state_path, local_state)


# ---------------------------------------------------------------------- default profile
def default_blocker(installation: ChromeInstallation, profile: ChromeProfile) -> str:
    """Why the profile cannot become the default right now (short phrase for a menu label), or ``""``."""
    if installation.is_gecko:
        return firefox.default_blocker(installation, profile.store or firefox.SYSTEM, profile.profile_path)
    if not profile.is_registered:
        return "unregistered"
    if chrome_is_running(installation):
        return f"close {installation.spec.short} first"
    return ""


def set_default(installation: ChromeInstallation, directory: str, origin: str = "") -> None:
    """Make a profile what a plain browser launch opens.

    Chromium: ``Local State`` ``profile.last_used``; ``last_active_profiles`` is cleared so the
    browser does not reopen other profiles' windows instead. Firefox: see ``set_default_firefox``.
    ``directory`` is the Sheafworks key part (Chromium folder name, Firefox absolute path).
    """
    if installation.is_gecko:
        firefox.set_default_firefox(installation, Path(directory), origin or firefox.SYSTEM)
        return
    # Chrome rewrites Local State from memory on exit, which would silently undo the change.
    if chrome_is_running(installation):
        log.warning("default profile refused family=%s install=%s directory=%s reason=running", installation.family, installation.name, directory)
        raise ProfileActionError(f"Close all {installation.name} windows before changing its default profile.")
    local_state_path = installation.local_state_path
    if not local_state_path.is_file():
        raise ProfileActionError(f"{installation.name} has no Local State file yet; start it once first.")
    local_state = _read_json(local_state_path)
    section = local_state.setdefault("profile", {})
    cache = section.get("info_cache") if isinstance(section, dict) else None
    if not isinstance(cache, dict) or directory not in cache:
        log.warning("default profile refused family=%s install=%s directory=%s reason=unregistered", installation.family, installation.name, directory)
        raise ProfileActionError(f"'{directory}' is not in {installation.name}'s profile list.")
    previous = section.get("last_used")
    section["last_used"] = directory
    section["last_active_profiles"] = []
    _write_json(local_state_path, local_state)
    log.info("default profile set family=%s install=%s directory=%s previous=%s via=local_state",
             installation.family, installation.name, directory, previous)


def set_default_profile(installation: ChromeInstallation, profile: ChromeProfile) -> None:
    set_default(installation, profile.directory, profile.store)
