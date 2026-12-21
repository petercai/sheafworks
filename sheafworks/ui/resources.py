"""Resolve bundled asset paths.

Assets live in ``assets/`` beside the ``sheafworks`` package, both in a source checkout and
in a Nuitka build (``--include-data-dir=assets=assets``), so ``__file__`` finds them in both.
"""

from __future__ import annotations

from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def asset_path(name: str) -> Path:
    return project_root() / "assets" / name
