"""
Structured logging with rotating file handlers + colored console output.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path

from apex_fx_bot.config.settings import settings

_INITIALIZED = False


class _Colors:
    GREY = "\x1b[38;20m"
    BLUE = "\x1b[34;20m"
    YELLOW = "\x1b[33;20m"
    RED = "\x1b[31;20m"
    BOLD_RED = "\x1b[31;1m"
    GREEN = "\x1b[32;20m"
    RESET = "\x1b[0m"


class ColorFormatter(logging.Formatter):
    FMT = "%(asctime)s | %(levelname)-8s | %(name)-28s | %(message)s"
    LEVEL_COLORS = {
        logging.DEBUG: _Colors.GREY,
        logging.INFO: _Colors.GREEN,
        logging.WARNING: _Colors.YELLOW,
        logging.ERROR: _Colors.RED,
        logging.CRITICAL: _Colors.BOLD_RED,
    }

    def format(self, record: logging.LogRecord) -> str:  # noqa: D401
        color = self.LEVEL_COLORS.get(record.levelno, _Colors.GREY)
        formatter = logging.Formatter(
            f"{color}{self.FMT}{_Colors.RESET}", datefmt="%Y-%m-%d %H:%M:%S"
        )
        return formatter.format(record)


def setup_logging(level: str | None = None) -> None:
    """Idempotent logger setup. Call once at process startup."""
    global _INITIALIZED
    if _INITIALIZED:
        return

    log_level = (level or settings.LOG_LEVEL).upper()
    log_dir = Path(settings.LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(log_level)
    root.handlers.clear()

    # Console (colored)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(ColorFormatter())
    sh.setLevel(log_level)
    root.addHandler(sh)

    # Main rotating file
    fh = logging.handlers.TimedRotatingFileHandler(
        log_dir / "apex_fx_bot.log",
        when="midnight",
        backupCount=14,
        encoding="utf-8",
    )
    fh.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)-28s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    fh.setLevel(log_level)
    root.addHandler(fh)

    # Errors-only file
    eh = logging.handlers.RotatingFileHandler(
        log_dir / "errors.log",
        maxBytes=10 * 1024 * 1024,
        backupCount=10,
        encoding="utf-8",
    )
    eh.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(pathname)s:%(lineno)d | %(message)s"
        )
    )
    eh.setLevel(logging.WARNING)
    root.addHandler(eh)

    # Silence noisy 3rd parties
    for noisy in ("httpx", "urllib3", "asyncio", "websockets.client"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    _INITIALIZED = True
    logging.getLogger(__name__).info(
        "Logging initialized | level=%s | dir=%s", log_level, log_dir.resolve()
    )


def get_logger(name: str) -> logging.Logger:
    if not _INITIALIZED:
        setup_logging()
    return logging.getLogger(name)
