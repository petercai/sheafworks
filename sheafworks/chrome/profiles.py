"""Discover profiles: Chromium (Chrome, Edge) from Local State and disk; Firefox via firefox.py."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sheafworks.chrome.browser import ChromeInstallation

log = logging.getLogger(__name__)

# Chrome-internal folders that carry Preferences but are not user profiles.
NON_USER_PROFILE_DIRS = frozenset({"System Profile", "Guest Profile"})


@dataclass(frozen=True)
class ChromeProfile:
    directory: str
    name: str
    user_name: str
    avatar_icon: str
    gaia_name: str
    gaia_picture_file_name: str
    profile_highlight_color: int | None
    is_ephemeral: bool
    active_time: float | None
    is_last_used: bool
    profile_path: Path
    avatar_path: Path | None
    # False when the folder exists on disk but is missing from Local State's info_cache.
    is_registered: bool = True
    # Sheafworks-owned picture chosen by the user; overrides Chrome's picture inside Sheafworks only.
    custom_avatar_path: Path | None = None
    # Firefox only: which profiles.ini lists it ("portable" Data folder or the "system" folder).
    store: str = ""
    # Shown instead of ``directory`` where a full path would be noise (Firefox profiles).
    location: str = ""

    @property
    def folder_label(self) -> str:
        return self.location or self.directory

    @property
    def shown_avatar_path(self) -> Path | None:
        return self.custom_avatar_path or self.avatar_path

    @property
    def display_name(self) -> str:
        if self.name.strip():
            return self.name.strip()
        if self.gaia_name.strip():
            return self.gaia_name.strip()
        if self.user_name.strip():
            return self.user_name.strip()
        return self.directory

    @property
    def subtitle(self) -> str:
        if self.user_name.strip() and self.user_name.strip() != self.display_name:
            return self.user_name.strip()
        return self.directory

    @property
    def last_active_label(self) -> str:
        if self.active_time is None:
            return ""
        try:
            timestamp = datetime.fromtimestamp(self.active_time, tz=timezone.utc).astimezone()
            return timestamp.strftime("%b %d, %Y %I:%M %p")
        except (OverflowError, OSError, ValueError):
            return ""


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _profile_is_valid(profile_path: Path) -> bool:
    return profile_path.is_dir() and (profile_path / "Preferences").is_file()


def _resolve_avatar_path(user_data_dir: Path, profile_dir: str, profile_data: dict[str, Any]) -> Path | None:
    profile_path = user_data_dir / profile_dir
    candidates: list[Path] = []

    gaia_picture = profile_data.get("gaia_picture_file_name")
    if isinstance(gaia_picture, str) and gaia_picture:
        candidates.append(profile_path / gaia_picture)

    candidates.extend(
        [
            profile_path / "Google Profile Picture.png",
            profile_path / "Edge Profile Picture.png",
            profile_path / "Avatar Icon.png",
            profile_path / "Avatar.png",
        ]
    )

    avatars_dir = user_data_dir / "Avatars"
    if avatars_dir.is_dir():
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        avatar_icon = profile_data.get("avatar_icon", "")
        if isinstance(avatar_icon, str) and avatar_icon:
            icon_name = avatar_icon.split("/")[-1].lower()
            for avatar_file in avatars_dir.glob("*"):
                if avatar_file.is_file() and icon_name in avatar_file.name.lower():
                    return avatar_file

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _read_local_state(installation: ChromeInstallation) -> dict[str, Any]:
    path = installation.local_state_path
    if not path.is_file():
        log.info("local state missing path=%s", path)
        return {}
    try:
        data = _read_json(path)
    except (json.JSONDecodeError, OSError) as error:
        log.warning("local state unreadable path=%s error=%s", path, error)
        return {}
    return data if isinstance(data, dict) else {}


def _build_profile(
    user_data_dir: Path,
    directory: str,
    raw_data: dict[str, Any],
    *,
    last_used: str,
    is_registered: bool,
) -> ChromeProfile:
    active_time = raw_data.get("active_time")
    highlight = raw_data.get("profile_highlight_color")
    return ChromeProfile(
        directory=directory,
        name=str(raw_data.get("name", "")),
        user_name=str(raw_data.get("user_name", "")),
        avatar_icon=str(raw_data.get("avatar_icon", "")),
        gaia_name=str(raw_data.get("gaia_name", "")),
        gaia_picture_file_name=str(raw_data.get("gaia_picture_file_name", "")),
        profile_highlight_color=highlight if isinstance(highlight, int) else None,
        is_ephemeral=bool(raw_data.get("is_ephemeral", False)),
        active_time=float(active_time) if isinstance(active_time, (int, float)) else None,
        is_last_used=directory == last_used,
        profile_path=user_data_dir / directory,
        avatar_path=_resolve_avatar_path(user_data_dir, directory, raw_data),
        is_registered=is_registered,
    )


def _registered_profiles(installation: ChromeInstallation, local_state: dict[str, Any]) -> list[ChromeProfile]:
    profile_section = local_state.get("profile", {})
    if not isinstance(profile_section, dict):
        return []
    info_cache = profile_section.get("info_cache", {})
    if not isinstance(info_cache, dict):
        return []
    last_used = str(profile_section.get("last_used", ""))
    return [
        _build_profile(installation.user_data_dir, directory, raw_data, last_used=last_used, is_registered=True)
        for directory, raw_data in info_cache.items()
        if isinstance(directory, str)
        and isinstance(raw_data, dict)
        and _profile_is_valid(installation.user_data_dir / directory)
    ]


def _on_disk_profile_metadata(profile_path: Path) -> dict[str, Any]:
    """Best-effort ``info_cache``-shaped metadata from a profile's Preferences."""
    try:
        preferences = _read_json(profile_path / "Preferences")
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as error:
        log.warning("preferences unreadable path=%s error=%s", profile_path, error)
        return {}
    profile_prefs = preferences.get("profile", {}) if isinstance(preferences, dict) else {}
    accounts = preferences.get("account_info", []) if isinstance(preferences, dict) else []
    first_account = accounts[0] if isinstance(accounts, list) and accounts and isinstance(accounts[0], dict) else {}
    return {
        "name": profile_prefs.get("name", "") if isinstance(profile_prefs, dict) else "",
        "avatar_icon": profile_prefs.get("avatar_icon", "") if isinstance(profile_prefs, dict) else "",
        "user_name": first_account.get("email", ""),
        "gaia_name": first_account.get("full_name", ""),
    }


def _unregistered_profiles(installation: ChromeInstallation, known: set[str]) -> list[ChromeProfile]:
    """Profile folders that exist on disk (have Preferences) but are absent from Local State."""
    root = installation.user_data_dir
    try:
        candidates = sorted(path for path in root.iterdir() if path.is_dir())
    except OSError as error:
        log.warning("user data unreadable path=%s error=%s", root, error)
        return []
    return [
        _build_profile(root, path.name, _on_disk_profile_metadata(path), last_used="", is_registered=False)
        for path in candidates
        if path.name not in known
        and path.name not in NON_USER_PROFILE_DIRS
        and _profile_is_valid(path)
    ]


def sort_profiles(profiles: list[ChromeProfile]) -> list[ChromeProfile]:
    """Default (last used) first, then registered, most recently active, name."""
    return sorted(
        profiles,
        key=lambda profile: (
            not profile.is_last_used,
            not profile.is_registered,
            -(profile.active_time or 0),
            profile.display_name.lower(),
        ),
    )


def load_profiles(installation: ChromeInstallation) -> list[ChromeProfile]:
    """All manageable profiles of any family (Chromium Local State + disk, or Firefox profiles.ini)."""
    if installation.is_gecko:
        # Imported here: firefox.py builds ChromeProfile objects from this module.
        from sheafworks.chrome.firefox import load_firefox_profiles

        return load_firefox_profiles(installation)
    if not installation.user_data_dir.is_dir():
        log.info("user data folder missing path=%s", installation.user_data_dir)
        return []

    registered = _registered_profiles(installation, _read_local_state(installation))
    unregistered = _unregistered_profiles(installation, {profile.directory for profile in registered})
    profiles = sort_profiles([*registered, *unregistered])
    log.info(
        "profiles loaded installation=%s user_data=%s registered=%d unregistered=%d",
        installation.name,
        installation.user_data_dir,
        len(registered),
        len(unregistered),
    )
    return profiles


def next_profile_directory(installation: ChromeInstallation) -> str:
    existing = {profile.directory for profile in load_profiles(installation)}
    index = 1
    while True:
        candidate = f"Profile {index}"
        # Also skip leftover folders that are not valid profiles, so Chrome never reuses them.
        if candidate not in existing and not (installation.user_data_dir / candidate).exists():
            return candidate
        index += 1


def unique_name(name: str, taken: Iterable[str]) -> str:
    """``name``, or ``name (2)``, ``name (3)``… so the rail never shows two identical titles."""
    existing = {item.lower() for item in taken}
    if name.lower() not in existing:
        return name
    index = 2
    while f"{name} ({index})".lower() in existing:
        index += 1
    return f"{name} ({index})"
