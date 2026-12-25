"""Detect installed Chrome, Edge and Firefox across macOS, Windows and Linux."""

from __future__ import annotations

import logging
import os
import platform
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from sheafworks.chrome.families import CHROME, EDGE, FAMILIES, FIREFOX, BrowserFamily, family_spec

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChromeInstallation:
    name: str
    executable: Path
    user_data_dir: Path
    channel: str = "stable"
    is_portable: bool = False
    # Key into ``FAMILIES``: picks the profile store, launch flags, lock check and logo.
    family: str = CHROME

    @property
    def local_state_path(self) -> Path:
        return self.user_data_dir / "Local State"

    @property
    def spec(self) -> BrowserFamily:
        return family_spec(self.family)

    @property
    def is_gecko(self) -> bool:
        return self.spec.is_gecko


def installation_identity(install: ChromeInstallation) -> tuple[str, str]:
    """What makes two installs the same: the binary *and* the profile store it is launched with.

    The executable alone is not enough: a system Chrome folder can be a junction/symlink to a
    portable ``Chrome-bin`` while each keeps its own user data folder.
    """
    def norm(path: Path) -> str:
        return os.path.normcase(str(path.resolve()))

    return norm(install.executable), norm(install.user_data_dir)


def unique_installations(installations: Iterable[ChromeInstallation]) -> list[ChromeInstallation]:
    kept: dict[tuple[str, str], ChromeInstallation] = {}
    for install in installations:
        identity = installation_identity(install)
        first = kept.get(identity)
        if first is not None:
            log.warning(
                "duplicate installation dropped name=%s kept=%s executable=%s user_data=%s",
                install.name, first.name, install.executable, install.user_data_dir,
            )
            continue
        kept[identity] = install
    return list(kept.values())


# (app bundle name, channel, family, Application Support folder, executable name or None = bundle name)
_MACOS_CANDIDATES: tuple[tuple[str, str, str, str, str | None], ...] = (
    ("Google Chrome", "stable", CHROME, "Google/Chrome", None),
    ("Google Chrome Beta", "beta", CHROME, "Google/Chrome Beta", None),
    ("Google Chrome Dev", "dev", CHROME, "Google/Chrome Dev", None),
    ("Google Chrome Canary", "canary", CHROME, "Google/Chrome Canary", None),
    ("Chromium", "chromium", CHROME, "Chromium", None),
    ("Microsoft Edge", "stable", EDGE, "Microsoft Edge", None),
    ("Microsoft Edge Beta", "beta", EDGE, "Microsoft Edge Beta", None),
    ("Microsoft Edge Dev", "dev", EDGE, "Microsoft Edge Dev", None),
    ("Microsoft Edge Canary", "canary", EDGE, "Microsoft Edge Canary", None),
    # Firefox keeps every profile under one folder, listed in its profiles.ini.
    ("Firefox", "stable", FIREFOX, "Firefox", "firefox"),
)


def _macos_installations() -> list[ChromeInstallation]:
    home_apps = Path.home() / "Applications"
    system_apps = Path("/Applications")
    installations: list[ChromeInstallation] = []
    for app_name, channel, family, support_folder, exe_name in _MACOS_CANDIDATES:
        for base in (system_apps, home_apps):
            executable = base / f"{app_name}.app" / "Contents/MacOS" / (exe_name or app_name)
            if not executable.is_file():
                continue
            installations.append(
                ChromeInstallation(
                    name=app_name,
                    executable=executable,
                    user_data_dir=Path.home() / "Library/Application Support" / support_folder,
                    channel=channel,
                    family=family,
                )
            )
    return installations


def _windows_registry_install(key_path: str, value_name: str = "") -> Path | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            raw_value, _ = winreg.QueryValueEx(key, value_name)
            path = Path(str(raw_value))
            if path.is_file():
                return path
    except OSError:
        pass
    return None


# Chromium channels: (display name, channel, family, "<vendor>/<channel>/User Data" under
# LOCALAPPDATA, executable). Each installs to "<vendor>/<channel>/Application/<exe>".
_WINDOWS_CHROMIUM: tuple[tuple[str, str, str, str, str], ...] = (
    ("Google Chrome", "stable", CHROME, "Google/Chrome/User Data", "chrome.exe"),
    ("Google Chrome Beta", "beta", CHROME, "Google/Chrome Beta/User Data", "chrome.exe"),
    ("Google Chrome Dev", "dev", CHROME, "Google/Chrome Dev/User Data", "chrome.exe"),
    ("Google Chrome SxS", "canary", CHROME, "Google/Chrome SxS/User Data", "chrome.exe"),
    ("Chromium", "chromium", CHROME, "Chromium/User Data", "chrome.exe"),
    ("Microsoft Edge", "stable", EDGE, "Microsoft/Edge/User Data", "msedge.exe"),
    ("Microsoft Edge Beta", "beta", EDGE, "Microsoft/Edge Beta/User Data", "msedge.exe"),
    ("Microsoft Edge Dev", "dev", EDGE, "Microsoft/Edge Dev/User Data", "msedge.exe"),
    ("Microsoft Edge Canary", "canary", EDGE, "Microsoft/Edge SxS/User Data", "msedge.exe"),
)


def _windows_program_roots() -> list[Path]:
    roots = [
        os.environ.get("PROGRAMFILES", r"C:\Program Files"),
        os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
        os.environ.get("LOCALAPPDATA", ""),
    ]
    return [Path(root) for root in roots if root]


def _windows_installations() -> list[ChromeInstallation]:
    roots = _windows_program_roots()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    installations: list[ChromeInstallation] = []
    for display_name, channel, family, user_data_suffix, exe_name in _WINDOWS_CHROMIUM:
        app_suffix = Path(user_data_suffix).parent / "Application" / exe_name
        executable = next((root / app_suffix for root in roots if (root / app_suffix).is_file()), None)
        if executable is None:
            executable = _windows_registry_install(
                rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{display_name}.exe"
            )
        if executable is None:
            continue
        installations.append(
            ChromeInstallation(
                name=display_name,
                executable=executable,
                user_data_dir=local_app_data / user_data_suffix,
                channel=channel,
                family=family,
            )
        )
    return [*installations, *_windows_firefox()]


def _windows_firefox() -> list[ChromeInstallation]:
    """Installed Firefox: profiles live in %APPDATA%/Mozilla/Firefox (profiles.ini)."""
    executable = next(
        (root / "Mozilla Firefox/firefox.exe" for root in _windows_program_roots() if (root / "Mozilla Firefox/firefox.exe").is_file()),
        None,
    ) or _windows_registry_install(r"Software\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe")
    if executable is None:
        return []
    app_data = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
    return [
        ChromeInstallation(
            name="Mozilla Firefox",
            executable=executable,
            user_data_dir=app_data / "Mozilla/Firefox",
            family=FIREFOX,
        )
    ]


def _linux_installations() -> list[ChromeInstallation]:
    # (command, channel, family, user data folder relative to $HOME)
    command_names = [
        ("google-chrome-stable", "stable", CHROME, ".config/google-chrome"),
        ("google-chrome-beta", "beta", CHROME, ".config/google-chrome-beta"),
        ("google-chrome-unstable", "dev", CHROME, ".config/google-chrome-unstable"),
        ("chromium", "chromium", CHROME, ".config/chromium"),
        ("chromium-browser", "chromium", CHROME, ".config/chromium"),
        ("microsoft-edge-stable", "stable", EDGE, ".config/microsoft-edge"),
        ("microsoft-edge-beta", "beta", EDGE, ".config/microsoft-edge-beta"),
        ("microsoft-edge-dev", "dev", EDGE, ".config/microsoft-edge-dev"),
        ("firefox", "stable", FIREFOX, ".mozilla/firefox"),
    ]
    installations: list[ChromeInstallation] = []
    for command, channel, family, data_folder in command_names:
        executable = _which(command)
        if executable is None:
            continue
        installations.append(
            ChromeInstallation(
                name=command,
                executable=executable,
                user_data_dir=Path.home() / data_folder,
                channel=channel,
                family=family,
            )
        )
    return installations


def _which(command: str) -> Path | None:
    try:
        result = subprocess.run(
            ["which", command],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    path = result.stdout.strip()
    return Path(path) if path else None


def discover_chrome_installations() -> list[ChromeInstallation]:
    system = platform.system()
    if system == "Darwin":
        installations = _macos_installations()
    elif system == "Windows":
        installations = _windows_installations()
    else:
        installations = _linux_installations()

    available = [
        install
        for install in unique_installations(installations)
        if install.executable.is_file()
    ]
    family_order = list(FAMILIES)
    result = sorted(
        available, key=lambda item: (family_order.index(item.family), item.channel != "stable", item.name.lower())
    )
    log.info(
        "detected installations system=%s count=%d installs=%s",
        system,
        len(result),
        [f"{i.family}:{i.executable}" for i in result],
    )
    return result
