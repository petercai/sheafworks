"""Pure view-model for the main window: navigation items, profile entries, filtering.

No Tk imports here, so everything is unit-testable without a display.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from sheafworks.chrome.browser import ChromeInstallation
from sheafworks.chrome.profiles import ChromeProfile
from sheafworks.chrome.profiles import unique_name as unique_display_name  # re-exported for the UI
from sheafworks.config import profile_storage_key

# Navigation key for the cross-installation "All profiles" view.
ALL_KEY = "*"

SECTION_ALL = "all"
SECTION_INSTALLED = "installed"
SECTION_PORTABLE = "portable"


def installation_key(installation: ChromeInstallation) -> str:
    """Stable identity of an install: its executable path (labels may collide)."""
    return str(installation.executable)


@dataclass(frozen=True)
class ProfileEntry:
    """One profile together with the installation that owns it."""

    installation: ChromeInstallation
    profile: ChromeProfile

    @property
    def pin_key(self) -> str:
        return profile_storage_key(installation_key(self.installation), self.profile.directory)


@dataclass(frozen=True)
class NavItem:
    key: str
    title: str
    subtitle: str
    count: int
    section: str
    installation: ChromeInstallation | None = None

    @property
    def is_portable(self) -> bool:
        return self.installation is not None and self.installation.is_portable


def build_nav_items(
    installations: Iterable[ChromeInstallation],
    profiles_by_key: Mapping[str, list[ChromeProfile]],
) -> list[NavItem]:
    """All profiles first, then system installs, then portable installs (input order kept)."""
    installs = list(installations)
    total = sum(len(profiles_by_key.get(installation_key(item), [])) for item in installs)
    items = [NavItem(ALL_KEY, "All profiles", f"{len(installs)} installs", total, SECTION_ALL)]
    for install in installs:
        key = installation_key(install)
        items.append(
            NavItem(
                key=key,
                title=install.name,
                subtitle=str(install.user_data_dir.parent if install.is_portable else install.channel.title()),
                count=len(profiles_by_key.get(key, [])),
                section=SECTION_PORTABLE if install.is_portable else SECTION_INSTALLED,
                installation=install,
            )
        )
    return items


def with_custom_avatars(
    installation: ChromeInstallation,
    profiles: Iterable[ChromeProfile],
    avatar_for: Callable[[str], Path | None],
) -> list[ChromeProfile]:
    """Attach each profile's Sheafworks custom picture (looked up by profile key), if any."""
    install_key = installation_key(installation)
    return [
        replace(profile, custom_avatar_path=avatar_for(profile_storage_key(install_key, profile.directory)))
        for profile in profiles
    ]


def collect_entries(
    selected_key: str,
    installations: Iterable[ChromeInstallation],
    profiles_by_key: Mapping[str, list[ChromeProfile]],
) -> list[ProfileEntry]:
    return [
        ProfileEntry(install, profile)
        for install in installations
        if selected_key in (ALL_KEY, installation_key(install))
        for profile in profiles_by_key.get(installation_key(install), [])
    ]


def entry_matches(entry: ProfileEntry, query: str) -> bool:
    needle = query.strip().lower()
    if not needle:
        return True
    profile = entry.profile
    # The browser's short name makes "edge" or "firefox" a valid search.
    haystack = (profile.display_name, profile.user_name, profile.folder_label, entry.installation.name, entry.installation.spec.short)
    return any(needle in value.lower() for value in haystack)


def visible_entries(entries: Iterable[ProfileEntry], query: str, pinned_keys: set[str]) -> list[ProfileEntry]:
    """Filter by query; pinned first, then the browser's default, registered, most recent, name."""
    return sorted(
        (entry for entry in entries if entry_matches(entry, query)),
        key=lambda entry: (
            entry.pin_key not in pinned_keys,
            not entry.profile.is_last_used,
            not entry.profile.is_registered,
            -(entry.profile.active_time or 0),
            entry.profile.display_name.lower(),
        ),
    )


def pinned_entries(entries: Iterable[ProfileEntry], pinned_keys: list[str]) -> list[ProfileEntry]:
    """Pinned entries in pin order."""
    lookup = {entry.pin_key: entry for entry in entries}
    return [lookup[key] for key in pinned_keys if key in lookup]


def entry_subtitle(entry: ProfileEntry, *, show_installation: bool) -> str:
    profile = entry.profile
    parts = [profile.user_name.strip()] if profile.user_name.strip() else []
    parts.append(profile.folder_label if profile.is_registered else f"{profile.folder_label} · found on disk")
    if show_installation:
        parts.append(entry.installation.name)
    return " · ".join(parts)


def status_chips(entry: ProfileEntry, *, pinned: bool, on_desktop: bool) -> list[tuple[str, str]]:
    """(label, tone) chips for a row, in display order."""
    profile = entry.profile
    chips: list[tuple[str, str]] = []
    if not profile.is_registered:
        chips.append(("Unregistered", "warning"))
    if profile.is_last_used:  # what a plain launch of this browser opens
        chips.append(("Default", "accent"))
    if pinned:
        chips.append(("Pinned", "success"))
    if on_desktop:
        chips.append(("On desktop", "neutral"))
    return chips


def header_subtitle(item: NavItem) -> str:
    if item.installation is None:
        return item.subtitle
    return f"User data · {item.installation.user_data_dir}"


def user_data_ready(installation: ChromeInstallation) -> bool:
    return Path(installation.user_data_dir).is_dir()
