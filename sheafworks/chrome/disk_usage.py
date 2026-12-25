"""Profile folder sizes: a pure byte counter plus formatting (run off the UI thread)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


def folder_size(root: Path) -> int:
    """Total bytes of regular files under ``root``; links are not followed, unreadable entries skipped."""
    total, pending, skipped = 0, [str(root)], 0
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        skipped += 1
        except OSError:
            skipped += 1
    if skipped:
        log.debug("folder size skipped entries root=%s skipped=%d", root, skipped)
    return total


def format_size(size: int | None) -> str:
    """``None`` (still measuring) -> "…"; otherwise 1024-based units with one decimal from KB up."""
    if size is None:
        return "…"
    value, unit = float(size), "B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            break
        value /= 1024
    return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
