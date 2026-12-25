"""Estimate and apply profile clean-up (rules in ``cleanup_rules``).

Read-only estimates run while the browser is open; deleting needs the profile closed.
Every function takes plain values and returns plain results so the UI runs them off-thread.
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from sheafworks.chrome.browser import ChromeInstallation
from sheafworks.chrome.cleanup_rules import BY_KEY, CATEGORIES, Category, JsonTrim, SqlTrim, engine_of, matched_paths
from sheafworks.chrome.disk_usage import folder_size
from sheafworks.chrome.profile_manager import profile_is_locked
from sheafworks.chrome.profiles import ChromeProfile
from sheafworks.chrome.sqlite_util import is_sqlite, open_snapshot

log = logging.getLogger(__name__)

Progress = Callable[[int, int, str], None]


@dataclass(frozen=True)
class CleanupResult:
    profile: ChromeProfile
    installation: ChromeInstallation
    before: int = 0
    after: int = 0
    skipped: str = ""
    errors: tuple[str, ...] = field(default_factory=tuple)

    @property
    def freed(self) -> int:
        return max(self.before - self.after, 0)


# ---------------------------------------------------------------------- helpers
def path_size(path: Path) -> int:
    try:
        return folder_size(path) if path.is_dir() else path.stat().st_size
    except OSError:
        return 0


def sqlite_files(root: Path) -> list[Path]:
    """SQLite databases at the top of the profile and in ``Network/`` (where browsers keep them)."""
    candidates = [*root.glob("*"), *root.glob("Network/*")]
    return sorted(path for path in candidates if path.is_file() and path.stat().st_size > 0 and is_sqlite(path))


def _free_bytes(path: Path) -> int:
    """Space ``VACUUM`` gives back: free pages × page size."""
    try:
        with closing(open_snapshot(path)) as connection:
            free = connection.execute("PRAGMA freelist_count").fetchone()[0]
            page = connection.execute("PRAGMA page_size").fetchone()[0]
            return int(free) * int(page)
    except sqlite3.Error:
        return 0


def _sql_estimate(root: Path, trim: SqlTrim) -> int:
    path = root / trim.file
    if not path.is_file():
        return 0
    try:
        with closing(open_snapshot(path)) as connection:
            fraction = connection.execute(trim.fraction).fetchone()[0] or 0
    except sqlite3.Error as error:
        log.debug("cleanup sql estimate skipped file=%s error=%s", path, error)
        return 0
    return int(path.stat().st_size * min(max(float(fraction), 0.0), 1.0))


def _json_node(data: object, address: str) -> tuple[dict | None, str]:
    *parents, leaf = address.split("/")
    node = data
    for key in parents:
        node = node.get(key) if isinstance(node, dict) else None
    return (node if isinstance(node, dict) else None), leaf


def _json_estimate(root: Path, trim: JsonTrim) -> int:
    try:
        data = json.loads((root / trim.file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    parent, leaf = _json_node(data, trim.address)
    return len(json.dumps(parent[leaf])) if parent and leaf in parent else 0


# ---------------------------------------------------------------------- estimate
def estimate_category(root: Path, category: Category, engine: str) -> int:
    """Bytes the category would free in one profile folder (read-only)."""
    if category.vacuum:
        return sum(_free_bytes(path) for path in sqlite_files(root))
    files = sum(path_size(path) for path in matched_paths(root, category, engine))
    sql = sum(_sql_estimate(root, trim) for trim in category.sql.get(engine, ()))
    data = sum(_json_estimate(root, trim) for trim in category.json.get(engine, ()))
    return files + sql + data


def estimate_profile(installation: ChromeInstallation, profile: ChromeProfile, keys: Iterable[str] | None = None) -> dict[str, int]:
    started = time.monotonic()
    engine = engine_of(installation.spec.engine)
    chosen = [BY_KEY[key] for key in keys] if keys is not None else list(CATEGORIES)
    result = {category.key: estimate_category(profile.profile_path, category, engine) for category in chosen}
    log.info(
        "cleanup estimate profile=%s family=%s bytes=%d seconds=%.2f",
        profile.profile_path, installation.family, sum(result.values()), time.monotonic() - started,
    )
    return result


# ---------------------------------------------------------------------- apply
def _delete(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _run_sql(root: Path, trim: SqlTrim) -> Path | None:
    path = root / trim.file
    if not path.is_file():
        return None
    # closing(): sqlite3's own context manager commits but never closes, and an open
    # handle blocks later deletes and renames on Windows.
    with closing(sqlite3.connect(path, timeout=2)) as connection:
        for statement in trim.statements:
            cursor = connection.execute(statement)
            log.info("cleanup sql file=%s statement=%r rows=%d", path, statement, cursor.rowcount)
        connection.commit()
    return path


def _run_json(root: Path, trim: JsonTrim) -> None:
    path = root / trim.file
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    parent, leaf = _json_node(data, trim.address)
    if parent is None or leaf not in parent:
        return
    del parent[leaf]
    temporary = path.with_name(path.name + ".sheaf-tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    temporary.replace(path)
    log.info("cleanup json file=%s removed=%s", path, trim.address)


def vacuum(path: Path) -> None:
    with closing(sqlite3.connect(path, timeout=2)) as connection:
        connection.execute("VACUUM")


def _apply_category(root: Path, category: Category, engine: str) -> tuple[list[str], set[Path]]:
    """Returns (errors, databases changed by SQL that should be compacted)."""
    errors: list[str] = []
    touched: set[Path] = set()
    for path in matched_paths(root, category, engine):
        try:
            _delete(path)
        except OSError as error:
            errors.append(f"{path.name}: {error.strerror or error}")
    for trim in category.sql.get(engine, ()):
        try:
            changed = _run_sql(root, trim)
            touched |= {changed} if changed else set()
        except sqlite3.Error as error:
            errors.append(f"{trim.file}: {error}")
    for trim in category.json.get(engine, ()):
        try:
            _run_json(root, trim)
        except (OSError, ValueError) as error:
            errors.append(f"{trim.file}: {error}")
    return errors, touched


def clean_profile(installation: ChromeInstallation, profile: ChromeProfile, keys: Iterable[str]) -> CleanupResult:
    """Delete the chosen categories from one closed profile."""
    root = profile.profile_path
    if not root.is_dir():
        return CleanupResult(profile, installation, skipped="Profile folder not found.")
    if profile_is_locked(installation, profile):
        log.warning("cleanup skipped, profile in use path=%s", root)
        return CleanupResult(profile, installation, skipped=f"Close {installation.spec.short} first.")
    engine = engine_of(installation.spec.engine)
    chosen = [BY_KEY[key] for key in keys]
    before = folder_size(root)
    log.info("cleanup start path=%s family=%s categories=%s bytes=%d", root, installation.family, [c.key for c in chosen], before)
    errors: list[str] = []
    touched: set[Path] = set()
    for category in (c for c in chosen if not c.vacuum):
        category_errors, changed = _apply_category(root, category, engine)
        errors += category_errors
        touched |= changed
    targets = sqlite_files(root) if any(c.vacuum for c in chosen) else sorted(touched)
    for path in targets:
        try:
            vacuum(path)
        except sqlite3.Error as error:
            errors.append(f"{path.name}: {error}")
    after = folder_size(root)
    log.info("cleanup done path=%s freed=%d errors=%d", root, before - after, len(errors))
    for message in errors:
        log.warning("cleanup error path=%s detail=%s", root, message)
    return CleanupResult(profile, installation, before=before, after=after, errors=tuple(errors))


def clean_profiles(
    items: list[tuple[ChromeInstallation, ChromeProfile]],
    keys: Iterable[str],
    progress: Progress,
    cancel: threading.Event,
) -> list[CleanupResult]:
    chosen = tuple(keys)
    results: list[CleanupResult] = []
    for index, (installation, profile) in enumerate(items):
        if cancel.is_set():
            log.info("cleanup cancelled done=%d total=%d", index, len(items))
            break
        progress(index, len(items), profile.display_name)
        results.append(clean_profile(installation, profile, chosen))
    progress(len(items), len(items), "")
    return results
