"""Application settings persisted between launches."""

from __future__ import annotations

import json
import logging
import os
import platform
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sheafworks.avatar_store import delete_avatar_files, store_avatar

log = logging.getLogger(__name__)


# Settings folder under the home folder, per ``platform.system()``; other systems use XDG style.
_CONFIG_FOLDERS = {
    "Darwin": "Library/Application Support/Sheafworks",
    "Windows": "AppData/Roaming/Sheafworks",
}
_CONFIG_FOLDER_OTHER = ".config/sheafworks"


def config_folder(home: Path, system: str) -> Path:
    """Pure: the settings folder for ``system`` under ``home``."""
    return home / _CONFIG_FOLDERS.get(system, _CONFIG_FOLDER_OTHER)


# Overrides the settings folder (tests, a portable setup).
CONFIG_DIR_ENV = "SHEAFWORKS_CONFIG_DIR"


def config_dir() -> Path:
    """Per-user Sheafworks config folder (created on demand)."""
    override = os.environ.get(CONFIG_DIR_ENV)
    folder = Path(override) if override else config_folder(Path.home(), platform.system())
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@dataclass(frozen=True)
class CustomInstallation:
    """A user-added (typically portable) browser install persisted in settings; the family is
    inferred from the executable, so no field is stored for it."""

    name: str
    executable: str
    user_data_dir: str

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "executable": self.executable, "user_data_dir": self.user_data_dir}

    @classmethod
    def from_dict(cls, data: Any) -> "CustomInstallation | None":
        if not isinstance(data, dict):
            return None
        fields = [data.get(key) for key in ("name", "executable", "user_data_dir")]
        if not all(isinstance(value, str) and value for value in fields):
            return None
        return cls(*fields)


def profile_storage_key(executable: str, directory: str) -> str:
    return f"{executable}|{directory}"


@dataclass
class AppSettings:
    theme: str = "system"
    appearance_mode: str = "System"
    selected_executable: str = ""
    launch_on_double_click: bool = True
    pinned_profiles: list[str] = field(default_factory=list)
    compact_view: bool = False
    custom_installations: list[CustomInstallation] = field(default_factory=list)
    # Profile key -> file name under ``avatars_dir()`` (Sheafworks-only custom pictures).
    custom_avatars: dict[str, str] = field(default_factory=dict)

    @classmethod
    def config_path(cls) -> Path:
        return config_dir() / "settings.json"

    @classmethod
    def load(cls) -> "AppSettings":
        path = cls.config_path()
        if not path.is_file():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            log.warning("settings unreadable, using defaults path=%s error=%s", path, error)
            return cls()
        if not isinstance(data, dict):
            log.warning("settings has unexpected structure, using defaults path=%s", path)
            return cls()

        pinned = data.get("pinned_profiles", [])
        if not isinstance(pinned, list):
            pinned = []

        return cls(
            theme=str(data.get("theme", "system")),
            appearance_mode=str(data.get("appearance_mode", "System")),
            selected_executable=str(data.get("selected_executable", "")),
            launch_on_double_click=bool(data.get("launch_on_double_click", True)),
            pinned_profiles=[str(item) for item in pinned],
            compact_view=bool(data.get("compact_view", False)),
            custom_installations=_parse_custom_installations(data.get("custom_installations", [])),
            custom_avatars=_parse_custom_avatars(data.get("custom_avatars", {})),
        )

    def save(self) -> None:
        payload = {
            "theme": self.theme,
            "appearance_mode": self.appearance_mode,
            "selected_executable": self.selected_executable,
            "launch_on_double_click": self.launch_on_double_click,
            "pinned_profiles": self.pinned_profiles,
            "compact_view": self.compact_view,
            "custom_installations": [item.to_dict() for item in self.custom_installations],
            "custom_avatars": self.custom_avatars,
        }
        self.config_path().write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def is_pinned(self, executable: str, directory: str) -> bool:
        key = profile_storage_key(executable, directory)
        return key in self.pinned_profiles

    def toggle_pin(self, executable: str, directory: str) -> bool:
        key = profile_storage_key(executable, directory)
        if key in self.pinned_profiles:
            self.pinned_profiles.remove(key)
            self.save()
            return False
        self.pinned_profiles.append(key)
        self.save()
        return True

    def rekey_profile(self, old_key: str, new_key: str) -> None:
        """A profile changed key (Firefox profile moved): its pin and picture follow it."""
        self.pinned_profiles = [new_key if key == old_key else key for key in self.pinned_profiles]
        if old_key in self.custom_avatars:
            self.custom_avatars[new_key] = self.custom_avatars.pop(old_key)
        self.save()
        log.info("profile key changed old=%s new=%s", old_key, new_key)

    def add_custom_installation(self, item: CustomInstallation) -> bool:
        """Add or replace (by executable) a custom install; returns True if it is new."""
        existing = [entry for entry in self.custom_installations if entry.executable != item.executable]
        is_new = len(existing) == len(self.custom_installations)
        self.custom_installations = [*existing, item]
        self.save()
        log.info("custom installation saved new=%s name=%s executable=%s", is_new, item.name, item.executable)
        return is_new

    def remove_custom_installation(self, executable: str) -> bool:
        remaining = [entry for entry in self.custom_installations if entry.executable != executable]
        removed = len(remaining) != len(self.custom_installations)
        if not removed:
            return False
        self.custom_installations = remaining
        prefix = f"{executable}|"
        self.pinned_profiles = [key for key in self.pinned_profiles if not key.startswith(prefix)]
        self._drop_avatars(lambda key: key.startswith(prefix))
        self.save()
        log.info("custom installation removed executable=%s", executable)
        return True

    # ------------------------------------------------------------------ custom avatars
    def custom_avatar_path(self, key: str) -> Path | None:
        name = self.custom_avatars.get(key)
        if not name:
            return None
        path = avatars_dir() / name
        if path.is_file():
            return path
        log.warning("custom avatar file missing key=%s path=%s", key, path)
        return None

    def set_custom_avatar(self, key: str, source: Path) -> Path:
        """Store a normalised copy of ``source`` as this profile's picture; raises AvatarError."""
        stored = store_avatar(source, key, avatars_dir())
        self.custom_avatars[key] = stored.name
        self.save()
        return stored

    def clear_custom_avatar(self, key: str) -> bool:
        removed = self._drop_avatars(lambda candidate: candidate == key)
        if removed:
            self.save()
        return removed

    def _drop_avatars(self, matches) -> bool:
        """Forget and delete the pictures whose key ``matches``; the caller saves."""
        dropped = [key for key in self.custom_avatars if matches(key)]
        delete_avatar_files([self.custom_avatars.pop(key) for key in dropped], avatars_dir())
        return bool(dropped)


def avatars_dir() -> Path:
    return config_dir() / "avatars"


def shortcut_icons_dir() -> Path:
    """Badged Chrome-logo icons referenced by desktop shortcuts."""
    return config_dir() / "shortcut-icons"


def _parse_custom_avatars(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {str(key): value for key, value in raw.items() if isinstance(value, str) and value}


def _parse_custom_installations(raw: Any) -> list[CustomInstallation]:
    if not isinstance(raw, list):
        return []
    parsed = [CustomInstallation.from_dict(item) for item in raw]
    skipped = sum(item is None for item in parsed)
    if skipped:
        log.warning("skipped invalid custom installations count=%d", skipped)
    return [item for item in parsed if item is not None]
