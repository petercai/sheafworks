#!/usr/bin/env python3
"""Build the Sheafworks desktop app with Nuitka (Windows, macOS, Linux).

Usage, from anywhere inside the project:

    uv sync --locked
    uv run python packaging/build.py [--skip-icons] [--console]

``--clean`` removes every build output (see :func:`clean_targets`) and exits without building.

``--console`` makes a debug build named ``Sheafworks-console`` with its own report and unpack
cache, so it can never replace or be mistaken for the windowed release build.

Output in ``dist/``:

- Windows: ``Sheafworks.exe``, one file that unpacks once into a per-build cache folder
- macOS:   ``Sheafworks.app``, a standalone app bundle
- Linux:   ``sheafworks``, one file
- every OS: ``nuitka-report-<platform>.xml``, the module and data-file report of the build

The flag list is pure (:func:`nuitka_command`); side effects are only in :func:`main`.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
LOCK = DIST / ".build.lock"  # held while a build or clean runs, so they never overlap
APP_NAME = "Sheafworks"
BUNDLE_ID = "com.sheafworks.desktop"
DESCRIPTION = "Sheafworks browser profile manager"
# Inputs whose change must give the onefile cache a new folder (see cache_key).
CACHE_INPUTS = ("sheafworks", "assets", "uv.lock", "pyproject.toml")
DEFAULT_JOBS = min(os.cpu_count() or 1, 4)

log = logging.getLogger("build")


class BuildError(RuntimeError):
    """A build step failed; the message says which and why."""


@dataclass(frozen=True)
class BuildConfig:
    platform: str  # "win32" | "darwin" | "linux"
    version: str  # numeric, e.g. "1.0.0" (Windows version info allows nothing else)
    cache_key: str
    console: bool = False
    jobs: int = 4

    @property
    def variant(self) -> str:
        """Suffix that keeps debug (console) output apart from the release build."""
        return "-console" if self.console else ""

    @property
    def stem(self) -> str:
        return APP_NAME + self.variant

    @property
    def output_name(self) -> str:
        return {"win32": f"{self.stem}.exe", "darwin": self.stem}.get(self.platform, self.stem.lower())

    @property
    def artifact(self) -> Path:
        return DIST / (f"{self.stem}.app" if self.platform == "darwin" else self.output_name)

    @property
    def report(self) -> Path:
        return DIST / f"nuitka-report-{self.platform}{self.variant}.xml"


# --------------------------------------------------------------------------- pure helpers


def read_version(pyproject: Path) -> str:
    version = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    if not re.fullmatch(r"\d+(\.\d+){0,3}", version):
        raise BuildError(f"version {version!r} in {pyproject.name} must be up to four numbers, e.g. 1.2.0")
    return version


def cache_key(root: Path, inputs: tuple[str, ...] = CACHE_INPUTS) -> str:
    """Short content hash of the app sources, so a rebuild never runs a stale unpacked cache."""
    digest = hashlib.sha256()
    for name in inputs:
        base = root / name
        files = sorted(base.rglob("*")) if base.is_dir() else [base]
        for path in files:
            if path.is_file() and "__pycache__" not in path.parts:
                digest.update(path.relative_to(root).as_posix().encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def nuitka_command(cfg: BuildConfig) -> list[str]:
    common = [
        sys.executable, "-m", "nuitka",
        "--python-flag=-m",  # compile the package and run sheafworks.__main__
        "--enable-plugin=tk-inter",
        # CustomTkinter themes and fonts come from Nuitka's own package config.
        "--include-data-dir=assets=assets",
        "--nofollow-import-to=unittest,pytest,setuptools,pip,tests",
        f"--output-dir={DIST}",
        f"--output-filename={cfg.output_name}",
        f"--report={cfg.report}",
        "--remove-output",
        # Also the onefile zstd worker count: each level-22 worker needs ~0.7 GB of RAM.
        f"--jobs={cfg.jobs}",
        "--assume-yes-for-downloads",
        "--company-name=" + APP_NAME,
        "--product-name=" + APP_NAME,
        f"--file-version={cfg.version}",
        f"--product-version={cfg.version}",
        "--file-description=" + DESCRIPTION,
    ]
    onefile_cache = [
        # Unpack once per build into the user cache, and reuse it on later starts.
        f"--onefile-tempdir-spec={{CACHE_DIR}}/{APP_NAME}/app/{cfg.version}-{cfg.cache_key}{cfg.variant}",
        "--onefile-cache-mode=cached",
    ]
    per_platform = {
        "win32": [
            "--mode=onefile",
            *onefile_cache,
            f"--windows-console-mode={'force' if cfg.console else 'disable'}",
            "--windows-icon-from-ico=" + str(ROOT / "assets" / "icon.ico"),
        ],
        "darwin": [
            "--mode=app",
            "--macos-app-icon=" + str(ROOT / "assets" / "icon.icns"),
            "--macos-app-name=" + APP_NAME,
            "--macos-signed-app-name=" + BUNDLE_ID,
            f"--macos-app-version={cfg.version}",
            *(["--macos-app-mode=gui"] if not cfg.console else []),
        ],
    }
    linux = ["--mode=onefile", *onefile_cache, "--linux-icon=" + str(ROOT / "assets" / "icon.png")]
    return [*common, *per_platform.get(cfg.platform, linux), "sheafworks"]


PE_SUBSYSTEMS = {2: "gui", 3: "console"}


def pe_subsystem(header: bytes) -> str | None:
    """Windows subsystem of a PE file: "gui" starts without a console window, "console" opens one."""
    if header[:2] != b"MZ" or len(header) < 0x40:
        return None
    pe = int.from_bytes(header[0x3C:0x40], "little")
    if header[pe:pe + 4] != b"PE\0\0" or len(header) < pe + 94:
        return None
    # The subsystem field sits 68 bytes into the optional header, the same for PE32 and PE32+.
    return PE_SUBSYSTEMS.get(int.from_bytes(header[pe + 92:pe + 94], "little"), "other")


# --------------------------------------------------------------------------- side effects


def user_cache_dir(platform: str) -> Path:
    """Nuitka's ``{CACHE_DIR}``, where the one-file builds unpack."""
    if platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    if platform == "darwin":
        return Path.home() / "Library" / "Caches"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def clean_targets(root: Path, cache_dir: Path) -> list[Path]:
    """Everything a build leaves behind, existing paths only.

    Kept on purpose: Nuitka's own compile cache (it only makes rebuilds faster) and the
    generated icons in assets/ (they are tracked in git).
    """
    candidates = [
        # dist/ contents (exe / .app, reports, *.build, *.dist, *.onefile-build), not the lock
        *(path for path in sorted((root / "dist").glob("*")) if path.name != LOCK.name),
        root / "build",  # PyInstaller leftovers
        root / "nuitka-crash-report.xml",
        cache_dir / APP_NAME / "app",  # unpacked one-file builds, one folder per build
    ]
    return [path for path in candidates if path.exists()]  # dist/ itself stays: it holds the lock


@contextmanager
def build_lock(force: bool) -> Iterator[None]:
    """Exclusive lock in dist/; a second build or a clean during a build is refused, not raced."""
    DIST.mkdir(exist_ok=True)
    if force:
        LOCK.unlink(missing_ok=True)
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        owner = LOCK.read_text(encoding="utf-8", errors="replace").strip() or "unknown"
        raise BuildError(
            f"another build or clean is running ({owner}); wait for it to finish. "
            f"If it was killed, run again with --force to take over {LOCK}"
        ) from None
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(f"pid={os.getpid()} started={time.strftime('%Y-%m-%d %H:%M:%S')}")
    log.debug("lock acquired %s", LOCK)
    try:
        yield
    finally:
        LOCK.unlink(missing_ok=True)


def clean(platform: str) -> int:
    targets = clean_targets(ROOT, user_cache_dir(platform))
    log.info("clean start targets=%d", len(targets))
    failures = 0
    for path in targets:
        size = artifact_size_mb(path)
        try:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
            log.info("removed %s (%.1f MB)", path, size)
        except OSError as error:
            # Typically a running Sheafworks.exe holding its file open; keep going with the rest.
            failures += 1
            log.error("could not remove %s: %s (close the app if it is running)", path, error)
    log.info("clean finished removed=%d failed=%d", len(targets) - failures, failures)
    return 1 if failures else 0


def generate_icons() -> None:
    sys.path.insert(0, str(Path(__file__).parent))
    import generate_icons as icons

    log.info("generating icons")
    icons.main()


def compile_app(cfg: BuildConfig) -> None:
    command = nuitka_command(cfg)
    log.info(
        "nuitka start platform=%s version=%s cache_key=%s console=%s jobs=%s",
        cfg.platform, cfg.version, cfg.cache_key, cfg.console, cfg.jobs,
    )
    log.debug("nuitka command: %s", " ".join(command))
    started = time.monotonic()
    result = subprocess.run(command, cwd=ROOT)
    log.info("nuitka finished rc=%s seconds=%.0f", result.returncode, time.monotonic() - started)
    if result.returncode != 0:
        raise BuildError(f"Nuitka failed with exit code {result.returncode}; see its output above and {cfg.report}")


def verify_windows_subsystem(cfg: BuildConfig) -> None:
    """Fail the build if the exe would open a console it should not (or the reverse)."""
    if cfg.platform != "win32":
        return
    with cfg.artifact.open("rb") as handle:
        actual = pe_subsystem(handle.read(4096))
    expected = "console" if cfg.console else "gui"
    log.info("windows subsystem exe=%s expected=%s actual=%s", cfg.artifact.name, expected, actual)
    if actual != expected:
        raise BuildError(f"{cfg.artifact.name} has Windows subsystem {actual!r}, expected {expected!r}")


def finalize_macos_bundle(cfg: BuildConfig) -> None:
    """Nuitka may name the bundle after the compiled package; give it the product name."""
    # Exact-name checks: macOS volumes are usually case-insensitive ("sheafworks.app" == "Sheafworks.app").
    names = {path.name for path in DIST.iterdir()}
    if cfg.platform != "darwin" or cfg.artifact.name in names:
        return
    known = {f"{APP_NAME}.app", f"{APP_NAME}-console.app"}
    bundles = [DIST / name for name in sorted(names) if name.endswith(".app") and name not in known]
    if len(bundles) != 1:
        raise BuildError(f"expected one .app bundle in {DIST}, found {[b.name for b in bundles]}")
    log.info("renaming bundle %s -> %s", bundles[0].name, cfg.artifact.name)
    bundles[0].rename(cfg.artifact)


def artifact_size_mb(path: Path) -> float:
    files = path.rglob("*") if path.is_dir() else [path]
    return sum(f.stat().st_size for f in files if f.is_file()) / 1_048_576


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clean", action="store_true", help="remove all build outputs and unpacked caches, then exit")
    parser.add_argument("--force", action="store_true", help="take over a lock left behind by a killed build")
    parser.add_argument("--skip-icons", action="store_true", help="reuse the icon files already in assets/")
    parser.add_argument(
        "--console", action="store_true",
        help=f"debug build {APP_NAME}-console with a console window that shows start-up errors",
    )
    parser.add_argument(
        "--jobs", type=int, default=DEFAULT_JOBS,
        help=f"parallel C compile and compression jobs (default {DEFAULT_JOBS}; lower it if compression runs out of memory)",
    )
    parser.add_argument("--verbose", action="store_true", help="also log the full Nuitka command")
    return parser.parse_args(argv)


def build(args: argparse.Namespace, platform: str) -> int:
    try:
        cfg = BuildConfig(
            platform=platform,
            version=read_version(ROOT / "pyproject.toml"),
            cache_key=cache_key(ROOT),
            console=args.console,
            jobs=max(1, args.jobs),
        )
        DIST.mkdir(exist_ok=True)
        if cfg.artifact.exists():
            log.info("removing previous %s", cfg.artifact)
            shutil.rmtree(cfg.artifact) if cfg.artifact.is_dir() else cfg.artifact.unlink()
        if not args.skip_icons:
            generate_icons()
        compile_app(cfg)
        finalize_macos_bundle(cfg)
        if not cfg.artifact.exists():
            raise BuildError(f"build finished but {cfg.artifact} is missing")
        verify_windows_subsystem(cfg)
    except (BuildError, OSError) as error:
        log.error("%s", error)
        return 1
    log.info("built %s size=%.1f MB report=%s", cfg.artifact, artifact_size_mb(cfg.artifact), cfg.report)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="[build] %(levelname)s %(message)s")
    platform = "linux" if sys.platform.startswith("linux") else sys.platform
    try:
        with build_lock(args.force):
            return clean(platform) if args.clean else build(args, platform)
    except BuildError as error:
        log.error("%s", error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
