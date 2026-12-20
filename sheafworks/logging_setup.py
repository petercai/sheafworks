"""Central logging setup: rotating file log in the Sheafworks config folder plus stderr."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_configured = False


def log_file_path() -> Path:
    # Imported lazily to avoid a config <-> logging import cycle.
    from sheafworks.config import config_dir

    return config_dir() / "sheafworks.log"


def configure_logging(level: int = logging.INFO) -> Path | None:
    """Idempotently attach handlers to the ``sheafworks`` logger; returns the log file path."""
    global _configured
    if _configured:
        return log_file_path()

    logger = logging.getLogger("sheafworks")
    logger.setLevel(level)
    formatter = logging.Formatter(LOG_FORMAT)

    # Frozen windowed builds have no usable stderr.
    if sys.stderr is not None:
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        logger.addHandler(stream)

    path: Path | None = log_file_path()
    try:
        file_handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError as error:
        logger.warning("file logging disabled path=%s error=%s", path, error)
        path = None

    _configured = True
    logger.info("logging configured file=%s", path)
    return path
