"""Firefox profiles: read and edit ``profiles.ini`` stores, lock checks, moves between stores.

A Firefox install can see two stores, each a folder holding a ``profiles.ini``:

* ``portable`` — ``<FirefoxPortable>/Data``. PortableApps ships one profile there
  (``Data/profile``) and no ``profiles.ini``; Sheafworks writes one (Firefox's own format) the first
  time a profile is created, renamed or moved in, listing ``profile`` as ``default``.
* ``system`` — the OS folder Firefox itself uses (``%APPDATA%/Mozilla/Firefox``,
  ``~/Library/Application Support/Firefox``, ``~/.mozilla/firefox``).

Default profile (what a plain launch opens): the OS store's ``[Install<hash>] Default=`` in
``profiles.ini`` and ``installs.ini``; for Firefox Portable, ``ProfileDirectory=`` in the
launcher's ``FirefoxPortable.ini`` (relative to the launcher, ``Data/profile`` when absent).

Every Firefox profile launches with ``firefox -profile <dir>``, so profiles from either
store run with either binary. A profile's ``directory`` (its Sheafworks key) is its absolute path.
"""

from __future__ import annotations

import configparser
import io
import json
import logging
import os
import re
import secrets
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from sheafworks.chrome.browser import ChromeInstallation
from sheafworks.chrome.errors import ProfileActionError
from sheafworks.chrome.profiles import ChromeProfile, sort_profiles

log = logging.getLogger(__name__)

PORTABLE = "portable"
SYSTEM = "system"
STORE_LABELS = {PORTABLE: "portable Data", SYSTEM: "OS profiles"}
# PortableApps' launcher always starts Data/profile; Sheafworks never deletes it.
PORTABLE_APPS_PROFILE = "profile"
# FirefoxPortable.exe's own default when its ini has no ProfileDirectory.
LAUNCHER_DEFAULT_PROFILE = "Data\\profile"
# Files Firefox rewrites while running or at exit: the newest one is the last activity.
_ACTIVITY_FILES = ("sessionstore.jsonlz4", "prefs.js", "times.json")


@dataclass(frozen=True)
class ProfileStore:
    root: Path
    origin: str

    @property
    def ini_path(self) -> Path:
        return self.root / "profiles.ini"


@dataclass(frozen=True)
class IniProfile:
    """One ``[ProfileN]`` section (or the synthetic PortableApps default)."""

    section: str
    name: str
    path: Path
    relative: str
    is_default: bool


# ---------------------------------------------------------------------- stores
def os_profiles_root() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "Mozilla/Firefox"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Firefox"
    return Path.home() / ".mozilla/firefox"


def stores_for(installation: ChromeInstallation, *, system_root: Path | None = None) -> list[ProfileStore]:
    """Portable installs see their Data folder and the OS folder; installed Firefox only the OS one."""
    system = ProfileStore(system_root or os_profiles_root(), SYSTEM)
    if not installation.is_portable:
        return [ProfileStore(installation.user_data_dir, SYSTEM)]
    portable = ProfileStore(installation.user_data_dir, PORTABLE)
    if _same_path(portable.root, system.root):
        return [portable]
    return [portable, system]


def store_of(installation: ChromeInstallation, origin: str, *, system_root: Path | None = None) -> ProfileStore:
    found = next((store for store in stores_for(installation, system_root=system_root) if store.origin == origin), None)
    if found is None:
        raise ProfileActionError(f"{installation.name} has no {STORE_LABELS.get(origin, origin)} folder.")
    return found


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left.resolve())) == os.path.normcase(str(right.resolve()))


# ---------------------------------------------------------------------- ini io
def _new_parser() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # Firefox keys are case-sensitive (Name, IsRelative, Path)
    return parser


def read_ini(store: ProfileStore) -> configparser.ConfigParser:
    parser = _new_parser()
    if store.ini_path.is_file():
        try:
            parser.read(store.ini_path, encoding="utf-8")
        except (configparser.Error, OSError, UnicodeDecodeError) as error:
            log.warning("profiles.ini unreadable path=%s error=%s", store.ini_path, error)
            return _new_parser()
    return parser


def _profile_sections(parser: configparser.ConfigParser) -> list[str]:
    numbered = [name for name in parser.sections() if re.fullmatch(r"Profile\d+", name)]
    return sorted(numbered, key=lambda name: int(name[len("Profile"):]))


def _renumbered(parser: configparser.ConfigParser) -> configparser.ConfigParser:
    """Firefox stops reading at the first missing ProfileN, so sections must stay contiguous."""
    result = _new_parser()
    profiles = _profile_sections(parser)
    others = [name for name in parser.sections() if name not in profiles]
    # [General] first, then profiles, then [Install...] and anything else, as Firefox writes it.
    ordered = [
        *(("General", name) for name in others if name == "General"),
        *((f"Profile{index}", name) for index, name in enumerate(profiles)),
        *((name, name) for name in others if name != "General"),
    ]
    for new_name, old_name in ordered:
        result[new_name] = dict(parser[old_name])
    return result


def _write_plain_ini(path: Path, parser: configparser.ConfigParser) -> None:
    """Atomic write in Firefox's (and NSIS') ``Key=Value`` style."""
    buffer = io.StringIO()
    parser.write(buffer, space_around_delimiters=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".sheaf-tmp")
    temporary.write_text(buffer.getvalue(), encoding="utf-8")
    os.replace(temporary, path)


def _read_plain_ini(path: Path) -> configparser.ConfigParser | None:
    parser = _new_parser()
    if not path.is_file():
        return parser
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, OSError, UnicodeDecodeError) as error:
        log.warning("ini unreadable path=%s error=%s", path, error)
        return None
    return parser


def write_ini(store: ProfileStore, parser: configparser.ConfigParser) -> None:
    """Atomic write of profiles.ini, sections renumbered."""
    _write_plain_ini(store.ini_path, _renumbered(parser))
    log.info("profiles.ini written store=%s path=%s profiles=%d", store.origin, store.ini_path, len(_profile_sections(parser)))


def _portable_default_parser(store: ProfileStore) -> configparser.ConfigParser:
    """profiles.ini equivalent of an untouched FirefoxPortable Data folder."""
    parser = _new_parser()
    parser["General"] = {"StartWithLastProfile": "1", "Version": "2"}
    if (store.root / PORTABLE_APPS_PROFILE).is_dir():
        parser["Profile0"] = {"Name": "default", "IsRelative": "1", "Path": PORTABLE_APPS_PROFILE, "Default": "1"}
    return parser


def editable_ini(store: ProfileStore) -> configparser.ConfigParser:
    """The store's ini, materialising the PortableApps default when the file does not exist yet."""
    if store.origin == PORTABLE and not store.ini_path.is_file():
        log.debug("portable profiles.ini absent, using Data/profile as default (in memory) root=%s", store.root)
        return _portable_default_parser(store)
    parser = read_ini(store)
    if not parser.has_section("General"):
        parser["General"] = {"StartWithLastProfile": "1", "Version": "2"}
    return parser


# ---------------------------------------------------------------------- reading
def _entry_path(store: ProfileStore, section: configparser.SectionProxy) -> tuple[Path, str]:
    raw = section.get("Path", "")
    relative = section.get("IsRelative", "1") == "1"
    path = (store.root / raw) if relative else Path(raw)
    return path, raw.replace("\\", "/") if relative else str(path)


def ini_profiles(store: ProfileStore) -> list[IniProfile]:
    parser = editable_ini(store) if store.origin == PORTABLE else read_ini(store)
    entries = []
    for name in _profile_sections(parser):
        section = parser[name]
        if not section.get("Path"):
            continue
        path, relative = _entry_path(store, section)
        entries.append(IniProfile(name, section.get("Name", path.name), path, relative, section.get("Default") == "1"))
    return entries


def launcher_ini(store: ProfileStore) -> Path | None:
    """``<Name>Portable.ini`` beside a PortableApps launcher that owns this Data store, if any."""
    if store.origin != PORTABLE:
        return None
    launcher = next(iter(sorted(store.root.parent.glob("*Portable.exe"))), None)
    return launcher.with_suffix(".ini") if launcher is not None else None


def _launcher_profile(ini: Path) -> Path:
    """The folder the launcher starts: its ini's ProfileDirectory, relative to the launcher."""
    parser = _read_plain_ini(ini)
    value = parser.get(ini.stem, "ProfileDirectory", fallback="") if parser is not None else ""
    return ini.parent / (value.strip() or LAUNCHER_DEFAULT_PROFILE).replace("\\", "/")


def _last_used_path(store: ProfileStore, entries: list[IniProfile]) -> Path | None:
    """Launcher ini (Firefox Portable) > per-install default ([Install...] Default=) > Default=1 flag."""
    ini = launcher_ini(store)
    if ini is not None:
        return _launcher_profile(ini)
    parser = read_ini(store)
    install_defaults = [
        parser[name].get("Default") for name in parser.sections() if name.startswith("Install") and parser[name].get("Default")
    ]
    for raw in install_defaults:
        path = store.root / raw
        if any(_same_path(path, entry.path) for entry in entries if entry.path.exists()):
            return path
    flagged = next((entry.path for entry in entries if entry.is_default), None)
    return flagged


def _active_time(profile_dir: Path) -> float | None:
    times = [(profile_dir / name).stat().st_mtime for name in _ACTIVITY_FILES if (profile_dir / name).is_file()]
    return max(times) if times else None


def _account_email(profile_dir: Path) -> str:
    """Signed-in Firefox Account email, if any (shown and searched like Chrome's user name)."""
    path = profile_dir / "signedInUser.json"
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return ""
    account = data.get("accountData", {}) if isinstance(data, dict) else {}
    email = account.get("email", "") if isinstance(account, dict) else ""
    return email if isinstance(email, str) else ""


def _build(store: ProfileStore, entry: IniProfile, last_used: Path | None) -> ChromeProfile:
    return ChromeProfile(
        directory=str(entry.path),
        name=entry.name,
        user_name=_account_email(entry.path),
        avatar_icon="",
        gaia_name="",
        gaia_picture_file_name="",
        profile_highlight_color=None,
        is_ephemeral=False,
        active_time=_active_time(entry.path),
        is_last_used=last_used is not None and _same_path(last_used, entry.path),
        profile_path=entry.path,
        # Firefox has no account picture: rows and shortcuts use the Sheafworks picture or initials.
        avatar_path=None,
        store=store.origin,
        location=f"{entry.relative} · {STORE_LABELS[store.origin]}",
    )


def load_firefox_profiles(installation: ChromeInstallation, *, system_root: Path | None = None) -> list[ChromeProfile]:
    profiles: list[ChromeProfile] = []
    for store in stores_for(installation, system_root=system_root):
        entries = ini_profiles(store)
        present = [entry for entry in entries if entry.path.is_dir()]
        missing = len(entries) - len(present)
        # Firefox Portable only ever starts its own Data profiles: OS ones are installed Firefox's default.
        owns_default = not (installation.is_portable and store.origin == SYSTEM)
        last_used = _last_used_path(store, present) if owns_default else None
        profiles += [_build(store, entry, last_used) for entry in present]
        log.info(
            "firefox profiles loaded install=%s store=%s root=%s listed=%d missing_folders=%d",
            installation.name, store.origin, store.root, len(entries), missing,
        )
    return sort_profiles(profiles)


# ---------------------------------------------------------------------- locks
def profile_is_locked(profile_dir: Path) -> bool:
    """True while a Firefox process holds the profile (stale lock files after a crash are ignored)."""
    if sys.platform == "win32":
        lock = profile_dir / "parent.lock"
        if not lock.exists():
            return False
        try:
            # Firefox opens parent.lock without sharing; any open fails while it runs.
            with lock.open("a"):
                return False
        except PermissionError:
            return True
        except OSError as error:
            log.debug("parent.lock probe failed path=%s error=%s", lock, error)
            return False
    return _posix_symlink_lock(profile_dir / "lock") or _posix_flock(profile_dir / ".parentlock")


def _posix_symlink_lock(link: Path) -> bool:
    """Linux: ``lock`` -> ``<ip>:+<pid>``; locked only if that process still exists."""
    if not link.is_symlink():
        return False
    try:
        pid = int(os.readlink(link).rsplit("+", 1)[-1])
        os.kill(pid, 0)
    except (ValueError, ProcessLookupError, OSError):
        return False
    return True


def _posix_flock(path: Path) -> bool:
    if not path.exists():
        return False
    import fcntl  # POSIX only

    try:
        with path.open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle, fcntl.LOCK_UN)
    except BlockingIOError:
        return True
    except OSError:
        return False
    return False


def require_unlocked(profile: ChromeProfile, action: str) -> None:
    if profile_is_locked(profile.profile_path):
        log.warning("firefox %s refused, profile running path=%s", action, profile.profile_path)
        raise ProfileActionError(f"Close Firefox profile '{profile.display_name}' before you {action} it.")


# ---------------------------------------------------------------------- editing
def _store_holding(installation: ChromeInstallation, profile: ChromeProfile, system_root: Path | None) -> ProfileStore:
    return store_of(installation, profile.store or SYSTEM, system_root=system_root)


def _section_for(parser: configparser.ConfigParser, store: ProfileStore, path: Path) -> str:
    for name in _profile_sections(parser):
        if parser[name].get("Path") and _same_path(_entry_path(store, parser[name])[0], path):
            return name
    raise ProfileActionError(f"Profile folder is not listed in {store.ini_path}.")


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "profile"


def _unique_child(parent: Path, stem: str) -> Path:
    candidate, index = parent / stem, 2
    while candidate.exists():
        candidate, index = parent / f"{stem}-{index}", index + 1
    return candidate


def _unique_name(parser: configparser.ConfigParser, name: str) -> str:
    taken = {parser[section].get("Name", "").lower() for section in _profile_sections(parser)}
    candidate, index = name, 2
    while candidate.lower() in taken:
        candidate, index = f"{name} ({index})", index + 1
    return candidate


def _append(parser: configparser.ConfigParser, store: ProfileStore, name: str, folder: Path) -> None:
    relative = os.path.relpath(folder, store.root).replace("\\", "/")
    parser[f"Profile{len(_profile_sections(parser)) + 1000}"] = {"Name": name, "IsRelative": "1", "Path": relative}


def _new_folder(store: ProfileStore, label: str) -> Path:
    # Firefox's own layout in the OS folder is Profiles/<salt>.<name>; portable stays readable.
    if store.origin == SYSTEM:
        return _unique_child(store.root / "Profiles", f"{secrets.token_hex(4)}.{label}")
    return _unique_child(store.root / "profiles", label)


def create_firefox_profile(
    installation: ChromeInstallation, name: str, *, system_root: Path | None = None
) -> Path:
    """Create an empty profile (portable Data folder for portable installs) and list it."""
    trimmed = name.strip()
    if not trimmed:
        raise ProfileActionError("Profile name cannot be empty.")
    store = store_of(installation, PORTABLE if installation.is_portable else SYSTEM, system_root=system_root)
    parser = editable_ini(store)
    if _unique_name(parser, trimmed) != trimmed:
        raise ProfileActionError(f"A Firefox profile named '{trimmed}' already exists.")
    folder = _new_folder(store, _slug(trimmed))
    folder.mkdir(parents=True)
    _append(parser, store, trimmed, folder)
    try:
        write_ini(store, parser)
    except OSError as error:
        shutil.rmtree(folder, ignore_errors=True)
        raise ProfileActionError(f"Could not update {store.ini_path}: {error}") from error
    log.info("firefox profile created store=%s name=%r path=%s", store.origin, trimmed, folder)
    return folder


def rename_firefox_profile(
    installation: ChromeInstallation, profile: ChromeProfile, new_name: str, *, system_root: Path | None = None
) -> None:
    trimmed = new_name.strip()
    if not trimmed:
        raise ProfileActionError("Profile name cannot be empty.")
    store = _store_holding(installation, profile, system_root)
    parser = editable_ini(store)
    section = _section_for(parser, store, profile.profile_path)
    if parser[section].get("Name", "") == trimmed:
        log.info("firefox rename skipped, name unchanged path=%s", profile.profile_path)
        return
    if _unique_name(parser, trimmed) != trimmed:
        raise ProfileActionError(f"A Firefox profile named '{trimmed}' already exists.")
    parser[section]["Name"] = trimmed
    write_ini(store, parser)
    log.info("firefox profile renamed store=%s path=%s old=%r new=%r", store.origin, profile.profile_path, profile.name, trimmed)


def _without(parser: configparser.ConfigParser, store: ProfileStore, path: Path) -> configparser.ConfigParser:
    """Drop the profile's section and any install default pointing at it."""
    parser.remove_section(_section_for(parser, store, path))
    for name in parser.sections():
        default = parser[name].get("Default")
        if name.startswith("Install") and default and _same_path(store.root / default, path):
            parser.remove_option(name, "Default")
    return parser


def _edit_installs_ini(store: ProfileStore, edit) -> None:
    """installs.ini (OS store) mirrors the [Install...] sections; ``edit(parser)`` returns changed sections."""
    ini = store.root / "installs.ini"
    parser = _read_plain_ini(ini) if ini.is_file() else None
    if parser is None:
        return
    changed = edit(parser)
    if changed:
        _write_plain_ini(ini, parser)
        log.info("installs.ini updated path=%s sections=%s", ini, changed)


def _drop_install_default(store: ProfileStore, path: Path) -> None:
    def edit(parser: configparser.ConfigParser) -> list[str]:
        changed = [name for name in parser.sections() if parser[name].get("Default") and _same_path(store.root / parser[name]["Default"], path)]
        for name in changed:
            parser.remove_option(name, "Default")
        return changed

    _edit_installs_ini(store, edit)


def unlist_firefox_profile(
    installation: ChromeInstallation, profile: ChromeProfile, *, system_root: Path | None = None
) -> None:
    """Remove a profile from its profiles.ini before its folder goes to the trash."""
    require_unlocked(profile, "delete")
    store = _store_holding(installation, profile, system_root)
    if store.origin == PORTABLE and profile.profile_path.name == PORTABLE_APPS_PROFILE and profile.profile_path.parent == store.root:
        raise ProfileActionError("This is Firefox Portable's own profile; FirefoxPortable.exe always starts it.")
    parser = editable_ini(store)
    if len(_profile_sections(parser)) <= 1:
        raise ProfileActionError(f"Cannot delete the last profile in {STORE_LABELS[store.origin]}.")
    write_ini(store, _without(parser, store, profile.profile_path))
    _drop_install_default(store, profile.profile_path)
    log.info("firefox profile unlisted store=%s path=%s", store.origin, profile.profile_path)


def move_firefox_profile(
    installation: ChromeInstallation,
    profile: ChromeProfile,
    to_origin: str,
    *,
    system_root: Path | None = None,
) -> Path:
    """Move a profile folder and its profiles.ini entry to the other store; returns the new folder.

    Order keeps a failure recoverable: move the folder, list it in the target (moving the
    folder back if that fails), then unlist it from the source.
    """
    if not installation.is_portable:
        raise ProfileActionError("Moving profiles needs a Firefox Portable install.")
    source = _store_holding(installation, profile, system_root)
    target = store_of(installation, to_origin, system_root=system_root)
    if source.origin == target.origin:
        raise ProfileActionError(f"'{profile.display_name}' is already in {STORE_LABELS[target.origin]}.")
    require_unlocked(profile, "move")

    source_parser = editable_ini(source)
    section = _section_for(source_parser, source, profile.profile_path)
    name = source_parser[section].get("Name", profile.display_name)
    container = target.root / ("profiles" if target.origin == PORTABLE else "Profiles")
    destination = _unique_child(container, profile.profile_path.name)
    log.info(
        "firefox move start name=%r from=%s to=%s source=%s destination=%s",
        name, source.origin, target.origin, profile.profile_path, destination,
    )
    container.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(profile.profile_path), str(destination))
    except OSError as error:
        log.error("firefox move failed step=folder error=%s", error)
        raise ProfileActionError(f"Could not move the profile folder: {error}") from error

    target_parser = editable_ini(target)
    _append(target_parser, target, _unique_name(target_parser, name), destination)
    try:
        write_ini(target, target_parser)
    except OSError as error:
        log.error("firefox move failed step=target_ini error=%s; moving folder back", error)
        shutil.move(str(destination), str(profile.profile_path))
        raise ProfileActionError(f"Could not update {target.ini_path}: {error}") from error

    try:
        write_ini(source, _without(source_parser, source, profile.profile_path))
        _drop_install_default(source, profile.profile_path)
    except OSError as error:
        log.error("firefox move partial step=source_ini error=%s", error)
        raise ProfileActionError(
            f"The profile was moved to {destination}, but {source.ini_path} could not be updated: {error}"
        ) from error
    log.info("firefox move done name=%r destination=%s", name, destination)
    return destination


def reserve_import_target(
    installation: ChromeInstallation, origin: str, name: str, *, system_root: Path | None = None
) -> tuple[ProfileStore, str, Path]:
    """Store, unique profile name and a free folder (not created) for an imported profile."""
    store = store_of(installation, origin, system_root=system_root)
    unique = _unique_name(editable_ini(store), name.strip() or "Imported")
    return store, unique, _new_folder(store, _slug(unique))


def list_firefox_profile(store: ProfileStore, name: str, folder: Path) -> None:
    """Add an existing profile folder to the store's profiles.ini."""
    parser = editable_ini(store)
    _append(parser, store, name, folder)
    write_ini(store, parser)
    log.info("firefox profile listed store=%s name=%r path=%s", store.origin, name, folder)


def movable_profiles(profiles: list[ChromeProfile], from_origin: str) -> list[ChromeProfile]:
    return [profile for profile in profiles if profile.store == from_origin]


def listed_name(store: ProfileStore, folder: Path) -> str:
    """The profiles.ini name of a listed folder (raises when it is not listed)."""
    parser = editable_ini(store)
    return parser[_section_for(parser, store, folder)].get("Name", folder.name)


# ---------------------------------------------------------------------- default profile
def _store_running(store: ProfileStore) -> bool:
    return any(profile_is_locked(entry.path) for entry in ini_profiles(store) if entry.path.is_dir())


def default_blocker(
    installation: ChromeInstallation, origin: str, folder: Path, *, system_root: Path | None = None
) -> str:
    """Why ``folder`` cannot become the default (short phrase for a menu label), or ``""``."""
    if installation.is_portable and origin == SYSTEM:
        return "move it into portable Data first"
    store = store_of(installation, origin, system_root=system_root)
    ini = launcher_ini(store)
    if ini is not None and not folder.resolve().is_relative_to(ini.parent.resolve()):
        return f"outside {ini.stem}'s folder"
    if _store_running(store):
        return f"close {installation.spec.short} first"
    return ""


def _launcher_value(ini: Path, folder: Path) -> str:
    relative = os.path.relpath(folder.resolve(), ini.parent.resolve()).replace("/", "\\")
    if not relative.isascii():  # NSIS reads the ini as ANSI
        raise ProfileActionError(f"{ini.stem} cannot start a folder with non-ASCII characters in its name: {relative}")
    return relative


def _write_launcher_ini(ini: Path, folder: Path) -> None:
    """Set ProfileDirectory and keep every other launcher option the user set."""
    value = _launcher_value(ini, folder)
    parser = _read_plain_ini(ini)
    if parser is None:
        raise ProfileActionError(f"{ini.name} could not be read; fix or delete it, then try again.")
    if not parser.has_section(ini.stem):
        parser[ini.stem] = {}
    parser[ini.stem]["ProfileDirectory"] = value
    _write_plain_ini(ini, parser)
    log.info("firefox launcher ini written path=%s ProfileDirectory=%s", ini, value)


def set_default_firefox(
    installation: ChromeInstallation, folder: Path, origin: str, *, system_root: Path | None = None
) -> str:
    """Make ``folder`` what a plain launch opens; returns how (``launcher_ini`` / ``install_ini`` / ``flag``)."""
    blocker = default_blocker(installation, origin, folder, system_root=system_root)
    if blocker:
        log.warning("default profile refused family=firefox install=%s path=%s reason=%r", installation.name, folder, blocker)
        raise ProfileActionError(f"Cannot make this profile {installation.name}'s default: {blocker}.")
    store = store_of(installation, origin, system_root=system_root)
    parser = editable_ini(store)
    section = _section_for(parser, store, folder)
    raw = parser[section]["Path"]
    for name in _profile_sections(parser):
        parser.remove_option(name, "Default")
    parser[section]["Default"] = "1"
    installs = [name for name in parser.sections() if name.startswith("Install")]
    for name in installs:
        parser[name]["Default"] = raw
        parser[name]["Locked"] = "1"  # chosen by the user: Firefox must not pick another one
    ini = launcher_ini(store)
    if ini is not None:
        _write_launcher_ini(ini, folder)  # first: if it fails nothing else has changed
    write_ini(store, parser)

    def edit(installs_parser: configparser.ConfigParser) -> list[str]:
        for name in installs_parser.sections():
            installs_parser[name]["Default"] = raw
            installs_parser[name]["Locked"] = "1"
        return installs_parser.sections()

    _edit_installs_ini(store, edit)
    via = "launcher_ini" if ini is not None else "install_ini" if installs else "flag"
    log.info("default profile set family=firefox install=%s store=%s path=%s via=%s", installation.name, store.origin, folder, via)
    return via
