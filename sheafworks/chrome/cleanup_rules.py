"""What each browser keeps in a profile folder, graded from safe to delete to signs-you-out.

One immutable table drives three things: the Clean up dialog, the files Export leaves out
(the ``safe`` tier) and the size estimates. Paths are globs relative to the profile folder.
Sources: BleachBit's ``cleaners/{chromium,google_chrome,microsoft_edge,firefox}.xml``,
narrowed to per-profile data and to what keeps the user signed in.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from sheafworks.chrome.families import GECKO

SAFE = "safe"        # the browser rebuilds it; nothing the user would notice
NOTICE = "notice"    # history, tabs, autofill entries: visible, but no sign-outs
LOGOUT = "logout"    # cookies, passwords, site storage: signs the user out
TIERS = (SAFE, NOTICE, LOGOUT)

CHROMIUM_FAMILY = "chromium"
GECKO_FAMILY = "gecko"


@dataclass(frozen=True)
class SqlTrim:
    """Delete rows inside a database that also holds data to keep (e.g. Firefox bookmarks)."""

    file: str
    statements: tuple[str, ...]
    # Fraction of the file the trim frees, as ``SELECT <0..1>``; used for the estimate.
    fraction: str


@dataclass(frozen=True)
class JsonTrim:
    """Remove one key (``a/b/c``) from a JSON file such as Chromium's ``Preferences``."""

    file: str
    address: str


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    detail: str
    tier: str
    chromium: tuple[str, ...] = ()
    gecko: tuple[str, ...] = ()
    sql: dict[str, tuple[SqlTrim, ...]] = field(default_factory=dict)
    json: dict[str, tuple[JsonTrim, ...]] = field(default_factory=dict)
    # Firefox keeps dated bookmark backups: keep the newest. Chromium's single .bak goes.
    keep_newest: bool = False
    # Compacts SQLite files instead of deleting anything.
    vacuum: bool = False

    def globs(self, engine: str) -> tuple[str, ...]:
        return self.gecko if engine == GECKO_FAMILY else self.chromium


_STORAGE_EXT = ("GPUCache", "DawnGraphiteCache", "DawnWebGPUCache")

CATEGORIES: tuple[Category, ...] = (
    # ------------------------------------------------------------------ safe
    Category(
        "cache", "Cache", "pages and images", SAFE,
        chromium=(
            "Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache",
            "GrShaderCache", "ShaderCache", "Media Cache", "Application Cache", "Shared Dictionary",
            "Network/Network Persistent State", "Network Persistent State", "JumpListIcons*",
            *(f"Storage/ext/*/*/{name}" for name in _STORAGE_EXT),
        ),
        gecko=("cache2", "startupCache", "jumpListCache", "OfflineCache", "thumbnails", "shader-cache"),
    ),
    Category(
        "sw_cache", "Service worker caches", "offline copies of web apps, downloaded again", SAFE,
        # Keep "Service Worker/Database" and "ScriptCache": registrations (and push) survive.
        chromium=("Service Worker/CacheStorage",),
        gecko=("storage/default/*/cache", "storage/temporary", "storage/archives"),
    ),
    Category(
        "browser_data", "Browser-maintained data", "AI models, safe-browsing lists, DRM plug-ins", SAFE,
        chromium=("EntityExtraction", "SemanticEncoder.db", "load_statistics.db", "optimization_guide_*"),
        gecko=(
            "safebrowsing", "safebrowsing-backup", "security_state", "remote-settings", "suggest.sqlite*",
            "gmp-widevinecdm", "gmp-gmpopenh264",
        ),
    ),
    Category(
        "crash_stats", "Crash reports and usage statistics", "", SAFE,
        chromium=("BrowserMetrics", "Crashpad"),
        gecko=("minidumps", "crashes", "datareporting", "saved-telemetry-pings", "weave/logs"),
    ),
    Category("vacuum", "Compact databases", "removes nothing", SAFE, vacuum=True),
    # ------------------------------------------------------------------ notice
    Category(
        "bookmark_backups", "Old bookmark backups", "keeps the newest", NOTICE,
        chromium=("Bookmarks.bak", "Bookmarks.msbak"),
        gecko=("bookmarkbackups/*",),
        keep_newest=True,
    ),
    Category(
        "session", "Open tabs and windows", "can't restore the last session", NOTICE,
        chromium=("Sessions", "Current Session", "Current Tabs", "Last Session", "Last Tabs"),
        gecko=("sessionstore-backups", "sessionCheckpoints.json", "sessionstore.jsonlz4"),
    ),
    Category(
        "history", "Browsing and download history", "address bar suggestions", NOTICE,
        chromium=(
            "History", "History-journal", "Archived History*", "History Provider Cache", "Visited Links",
            "Top Sites", "Top Sites-journal", "Shortcuts", "Shortcuts-journal", "Network Action Predictor*",
            "DownloadMetadata", "DIPS", "DIPS-journal", "WebAssistDatabase",
        ),
        # places.sqlite also holds bookmarks: delete visits and places nothing else refers to.
        sql={
            GECKO_FAMILY: (
                SqlTrim(
                    "places.sqlite",
                    ("DELETE FROM moz_historyvisits", "DELETE FROM moz_places WHERE foreign_count = 0"),
                    "SELECT CAST(SUM(foreign_count = 0) AS REAL) / MAX(COUNT(*), 1) FROM moz_places",
                ),
            )
        },
    ),
    Category(
        "form_history", "Form history", "not addresses, cards or passwords", NOTICE,
        gecko=("formhistory.sqlite",),
        sql={
            CHROMIUM_FAMILY: (
                SqlTrim(
                    "Web Data",
                    ("DELETE FROM autofill",),
                    "SELECT MIN(0.5, CAST((SELECT COUNT(*) FROM autofill) AS REAL) / 20000)",
                ),
            )
        },
    ),
    Category(
        "site_settings", "Site settings", "zoom, permissions", NOTICE,
        gecko=("content-prefs.sqlite", "permissions.sqlite"),
        json={CHROMIUM_FAMILY: (JsonTrim("Preferences", "profile/content_settings/exceptions"),)},
    ),
    # ------------------------------------------------------------------ logout
    Category(
        "site_storage", "Site storage", "local storage, IndexedDB; many sites keep logins here", LOGOUT,
        chromium=(
            "Local Storage", "IndexedDB", "Session Storage", "File System", "databases", "WebStorage",
            "blob_storage", "Service Worker",
        ),
        # http* only: moz-extension origins are the extensions' own data.
        gecko=("storage/default/http*", "webappsstore.sqlite"),
    ),
    Category(
        "cookies", "Cookies", "signs you out of every site", LOGOUT,
        chromium=("Network/Cookies", "Network/Cookies-journal", "Cookies", "Cookies-journal", "Extension Cookies*"),
        gecko=("cookies.sqlite*",),
    ),
    Category(
        "passwords", "Saved passwords", "", LOGOUT,
        chromium=("Login Data", "Login Data-journal", "Login Data For Account", "Login Data For Account-journal"),
        gecko=("logins.json", "logins-backup.json", "signons.sqlite"),
    ),
)

BY_KEY = {category.key: category for category in CATEGORIES}

PRESETS: dict[str, frozenset[str]] = {
    "Safe": frozenset(c.key for c in CATEGORIES if c.tier == SAFE),
    "Recommended": frozenset(c.key for c in CATEGORIES if c.tier == SAFE) | {"bookmark_backups"},
    # Maximum stops before the red group: logins are only ever ticked by hand.
    "Maximum": frozenset(c.key for c in CATEGORIES if c.tier in (SAFE, NOTICE)),
}

# Never copied: lock files tie a folder to a running browser.
LOCK_FILES = ("parent.lock", "lock", ".parentlock", "SingletonLock", "SingletonCookie", "SingletonSocket")


def engine_of(family_engine: str) -> str:
    return GECKO_FAMILY if family_engine == GECKO else CHROMIUM_FAMILY


def _outermost(paths: set[Path]) -> list[Path]:
    """Drop paths inside another matched folder so nothing is counted or deleted twice."""
    ordered = sorted(paths, key=lambda path: len(path.parts))
    kept: list[Path] = []
    for path in ordered:
        if not any(parent in path.parents for parent in kept):
            kept.append(path)
    return sorted(kept)


def matched_paths(root: Path, category: Category, engine: str) -> list[Path]:
    """Existing files and folders the category covers in this profile folder."""
    found = {match for pattern in category.globs(engine) for match in root.glob(pattern)}
    paths = _outermost(found)
    if category.keep_newest and engine == GECKO_FAMILY and paths:
        newest = max(paths, key=lambda path: path.stat().st_mtime)
        paths = [path for path in paths if path != newest]
    return paths


def export_skip_paths(root: Path, engine: str) -> set[Path]:
    """Everything Export leaves out: the safe tier's files plus lock files."""
    safe = (category for category in CATEGORIES if category.tier == SAFE)
    skipped = {path for category in safe for path in matched_paths(root, category, engine)}
    return skipped | {root / name for name in LOCK_FILES}
