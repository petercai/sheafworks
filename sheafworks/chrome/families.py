"""Browser families Sheafworks manages: Chromium-based Chrome and Edge, and Gecko-based Firefox.

One immutable spec per family; every family-specific branch reads it instead of
testing executable names again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

CHROME = "chrome"
EDGE = "edge"
FIREFOX = "firefox"

CHROMIUM = "chromium"
GECKO = "gecko"


@dataclass(frozen=True)
class BrowserFamily:
    key: str
    # Product name, e.g. in Linux .desktop entries.
    display: str
    # Short name used in shortcut file names and messages ("Edge - Work.lnk").
    short: str
    engine: str
    # Linux icon-theme names per channel; the executable name is tried as well.
    linux_icons: dict[str, str] = field(default_factory=dict)
    # Executable stems (lower case) that identify the family.
    executable_stems: tuple[str, ...] = ()

    @property
    def is_gecko(self) -> bool:
        return self.engine == GECKO


FAMILIES: dict[str, BrowserFamily] = {
    CHROME: BrowserFamily(
        key=CHROME,
        display="Google Chrome",
        short="Chrome",
        engine=CHROMIUM,
        linux_icons={
            "stable": "google-chrome",
            "beta": "google-chrome-beta",
            "dev": "google-chrome-unstable",
            "chromium": "chromium",
        },
        executable_stems=("chrome", "google chrome", "google-chrome", "chromium", "chromium-browser"),
    ),
    EDGE: BrowserFamily(
        key=EDGE,
        display="Microsoft Edge",
        short="Edge",
        engine=CHROMIUM,
        linux_icons={"stable": "microsoft-edge", "beta": "microsoft-edge-beta", "dev": "microsoft-edge-dev"},
        executable_stems=("msedge", "microsoft edge", "microsoft-edge"),
    ),
    FIREFOX: BrowserFamily(
        key=FIREFOX,
        display="Mozilla Firefox",
        short="Firefox",
        engine=GECKO,
        linux_icons={"stable": "firefox"},
        executable_stems=("firefox",),
    ),
}


def infer_family(executable: Path | str) -> str:
    """Family key from an executable path; unknown names are treated as Chrome (Chromium flags)."""
    stem = Path(executable).stem.lower()
    for family in FAMILIES.values():
        if any(stem == candidate or stem.startswith(f"{candidate}-") for candidate in family.executable_stems):
            return family.key
    return CHROME


def family_spec(key: str) -> BrowserFamily:
    return FAMILIES.get(key, FAMILIES[CHROME])
