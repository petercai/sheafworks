"""Resolve user-supplied (portable) browser installs and merge them with detected ones.

Supported layouts (first match per browser family wins, relative to the portable root):

* PortableApps.com ``GoogleChromePortable``: ``App/Chrome-bin/chrome.exe`` + ``Data/profile``
* PortableApps.com ``FirefoxPortable``: ``App/Firefox64/firefox.exe`` + ``Data`` (``Data/profile``
  is its own profile; Sheafworks lists further ones in ``Data/profiles.ini``)
* Flat portable / unpacked zip: ``chrome.exe`` / ``msedge.exe`` + ``User Data`` (or ``Data``),
  ``firefox.exe`` + ``Data``
* macOS: ``<Name>.app/Contents/MacOS/<Name>`` + ``User Data`` next to the bundle
* Linux: ``chrome`` / ``google-chrome`` / ``chromium`` / ``firefox`` + ``User Data`` / ``Data``
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable, Iterator
from pathlib import Path

from sheafworks.chrome.browser import ChromeInstallation, discover_chrome_installations, unique_installations
from sheafworks.chrome.families import FIREFOX, infer_family
from sheafworks.config import CustomInstallation

log = logging.getLogger(__name__)

PORTABLE_CHANNEL = "portable"

# Executable locations relative to a candidate root, most specific first.
EXECUTABLE_LAYOUTS: tuple[str, ...] = (
    # 64-bit first: FirefoxPortable ships both App/Firefox64 and App/Firefox.
    "App/Firefox64/firefox.exe",
    "App/Firefox/firefox.exe",
    "App/Edge/msedge.exe",
    "App/Chrome-bin/chrome.exe",
    "App/Chrome/chrome.exe",
    "Chrome-bin/chrome.exe",
    "Application/chrome.exe",
    "chrome-win64/chrome.exe",
    "chrome-win/chrome.exe",
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "chrome-linux64/chrome",
    "chrome-linux/chrome",
    "chrome",
    "google-chrome",
    "chromium",
    "firefox/firefox",
    "firefox",
)
MAC_APP_NAMES: tuple[str, ...] = ("Google Chrome", "Google Chrome for Testing", "Chromium", "Microsoft Edge", "Firefox")

# User-data locations relative to a candidate root, most specific first.
USER_DATA_LAYOUTS: tuple[str, ...] = ("Data/profile", "User Data", "Data/User Data", "UserData", "Data")

# Directory names never worth descending into while scanning.
SCAN_PRUNE = frozenset({"user data", "profile", "default", "cache", "node_modules", ".git", "$recycle.bin"})
ROOT_SEARCH_LEVELS = 3


class PortableResolveError(Exception):
    """Raised with a user-facing message when a path is not a usable browser install."""


def _mac_bundle_executable(bundle: Path) -> Path | None:
    # Firefox.app's binary is lower-case "firefox"; the others match the bundle name.
    names = (bundle.stem, bundle.stem.lower())
    return next((bundle / "Contents/MacOS" / name for name in names if (bundle / "Contents/MacOS" / name).is_file()), None)


def _first_per_family(candidates: Iterable[Path]) -> Iterator[Path]:
    """Keep the most specific executable of each family (e.g. Firefox64 over the 32-bit Firefox)."""
    seen: set[str] = set()
    for candidate in candidates:
        family = infer_family(candidate)
        if family in seen:
            log.debug("executable skipped, family already found family=%s path=%s", family, candidate)
            continue
        seen.add(family)
        yield candidate


def _executables_in(directory: Path) -> Iterator[Path]:
    """Yield browser executables directly addressable from ``directory`` (all platforms)."""
    if directory.suffix == ".app":
        executable = _mac_bundle_executable(directory)
        if executable:
            yield executable
        return
    layouts = (directory / layout for layout in EXECUTABLE_LAYOUTS)
    bundles = (_mac_bundle_executable(directory / f"{app_name}.app") for app_name in MAC_APP_NAMES)
    yield from _first_per_family(path for path in (*layouts, *bundles) if path is not None and path.is_file())


def _bundle_root(executable: Path) -> Path:
    """Folder that contains the executable, or the ``.app`` bundle's parent on macOS."""
    for parent in executable.parents:
        if parent.suffix == ".app":
            return parent.parent
    return executable.parent


def _candidate_roots(executable: Path) -> list[Path]:
    start = _bundle_root(executable)
    return [start, *list(start.parents)[: ROOT_SEARCH_LEVELS - 1]]


def _is_portable_apps_root(root: Path) -> bool:
    return (root / "App").is_dir() and ((root / "Data").is_dir() or any(root.glob("*Portable.exe")))


def _firefox_data_dir(executable: Path) -> Path:
    """Firefox Portable keeps profiles under ``<root>/Data``; a flat Firefox gets ``Data`` next to it."""
    roots = _candidate_roots(executable)
    portable_apps_root = next((root for root in roots if _is_portable_apps_root(root)), None)
    path = (portable_apps_root or _bundle_root(executable)) / "Data"
    log.info("user data resolved family=firefox branch=%s path=%s", "portable_apps" if portable_apps_root else "flat", path)
    return path


def resolve_user_data_dir(executable: Path) -> Path:
    """Pick the user-data folder for a portable executable.

    Order: an existing folder with ``Local State`` > any existing layout folder >
    PortableApps default (``Data/profile``) > ``User Data`` next to the executable.
    """
    if infer_family(executable) == FIREFOX:
        return _firefox_data_dir(executable)
    roots = _candidate_roots(executable)
    layouts = [root / layout for root in roots for layout in USER_DATA_LAYOUTS]

    with_state = next((path for path in layouts if (path / "Local State").is_file()), None)
    if with_state:
        log.info("user data resolved branch=local_state path=%s", with_state)
        return with_state

    existing = next((path for path in layouts if path.is_dir() and path.name != "Data"), None)
    if existing:
        log.info("user data resolved branch=existing_folder path=%s", existing)
        return existing

    portable_apps_root = next((root for root in roots if _is_portable_apps_root(root)), None)
    if portable_apps_root:
        path = portable_apps_root / "Data/profile"
        log.info("user data resolved branch=portable_apps_default path=%s", path)
        return path

    path = _bundle_root(executable) / "User Data"
    log.info("user data resolved branch=default_next_to_exe path=%s", path)
    return path


def _display_name(executable: Path) -> str:
    roots = _candidate_roots(executable)
    portable_apps_root = next((root for root in roots if _is_portable_apps_root(root)), None)
    return (portable_apps_root or _bundle_root(executable)).name or executable.stem


def find_executable(path: Path) -> Path | None:
    """Locate a browser executable for a picked file or folder (direct layouts first, then a bounded scan)."""
    if path.is_file():
        return path
    direct = next(_executables_in(path), None)
    if direct:
        return direct
    return next(iter_portable_executables(path, max_depth=3), None)


def resolve_portable_installation(path: Path | str, *, name: str | None = None) -> ChromeInstallation:
    """Turn a picked folder or executable into a portable ``ChromeInstallation`` of any family."""
    picked = Path(path).expanduser()
    log.info("resolve portable start path=%s", picked)
    if not picked.exists():
        raise PortableResolveError(f"Path does not exist:\n{picked}")

    executable = find_executable(picked)
    if executable is None:
        log.warning("resolve portable failed reason=no_executable path=%s", picked)
        raise PortableResolveError(
            f"No browser executable was found in:\n{picked}\n\n"
            "Pick a Chrome, Edge or Firefox portable folder, or its chrome.exe / msedge.exe / firefox.exe."
        )

    installation = ChromeInstallation(
        name=name or _display_name(executable),
        executable=executable,
        user_data_dir=resolve_user_data_dir(executable),
        channel=PORTABLE_CHANNEL,
        is_portable=True,
        family=infer_family(executable),
    )
    log.info(
        "resolve portable ok family=%s name=%s executable=%s user_data=%s",
        installation.family,
        installation.name,
        installation.executable,
        installation.user_data_dir,
    )
    return installation


def iter_portable_executables(root: Path, *, max_depth: int = 4) -> Iterator[Path]:
    """Breadth-first walk (bounded, pruned) yielding browser executables under ``root``."""
    frontier: list[tuple[Path, int]] = [(root, 0)]
    seen: set[Path] = set()
    while frontier:
        directory, depth = frontier.pop(0)
        found = list(_executables_in(directory))
        for executable in found:
            if executable not in seen:
                seen.add(executable)
                yield executable
        # A directory that already holds an executable is an install root: don't descend.
        if found or depth >= max_depth:
            continue
        try:
            children = sorted(
                (entry for entry in os.scandir(directory) if entry.is_dir(follow_symlinks=False)),
                key=lambda entry: entry.name.lower(),
            )
        except OSError as error:
            log.debug("scan skip path=%s error=%s", directory, error)
            continue
        frontier.extend(
            (Path(entry.path), depth + 1)
            for entry in children
            if entry.name.lower() not in SCAN_PRUNE
        )


def scan_portable_installations(root: Path | str, *, max_depth: int = 4) -> list[ChromeInstallation]:
    """Find every portable Chrome, Edge or Firefox install under ``root``."""
    base = Path(root).expanduser()
    log.info("scan portable start root=%s max_depth=%d", base, max_depth)
    if not base.is_dir():
        raise PortableResolveError(f"Folder does not exist:\n{base}")
    results = unique_installations(
        resolve_portable_installation(executable) for executable in iter_portable_executables(base, max_depth=max_depth)
    )
    log.info("scan portable done root=%s found=%d", base, len(results))
    return results


def to_custom(installation: ChromeInstallation) -> CustomInstallation:
    return CustomInstallation(
        name=installation.name,
        executable=str(installation.executable),
        user_data_dir=str(installation.user_data_dir),
    )


def from_custom(item: CustomInstallation) -> ChromeInstallation | None:
    executable = Path(item.executable)
    if not executable.is_file():
        log.warning("custom installation unavailable name=%s executable=%s", item.name, executable)
        return None
    return ChromeInstallation(
        name=item.name,
        executable=executable,
        user_data_dir=Path(item.user_data_dir),
        channel=PORTABLE_CHANNEL,
        is_portable=True,
        # Derived from the binary, so settings written before multi-browser support need no migration.
        family=infer_family(executable),
    )


def load_all_installations(custom: Iterable[CustomInstallation]) -> list[ChromeInstallation]:
    """Detected system installs first, then available custom/portable ones (deduped by executable)."""
    detected = discover_chrome_installations()
    customs = [item for item in map(from_custom, custom) if item is not None]
    merged = unique_installations([*detected, *customs])
    log.info("installations loaded detected=%d custom=%d total=%d", len(detected), len(customs), len(merged))
    return merged
