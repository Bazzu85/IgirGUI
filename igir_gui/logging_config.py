"""Rotating application logs and runtime-configurable logging levels."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType


LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
APP_LOGGER = logging.getLogger("igir_gui")
LOG_FILENAME = "igir-gui.log"
MAX_LOG_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 5


def application_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


LOG_DIR = application_directory() / "logs"
LOG_FILE = LOG_DIR / LOG_FILENAME


def configure_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if not any(
        isinstance(handler, RotatingFileHandler)
        and Path(handler.baseFilename) == LOG_FILE.resolve()
        for handler in APP_LOGGER.handlers
    ):
        handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=MAX_LOG_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s [%(name)s] %(threadName)s: %(message)s"
        ))
        APP_LOGGER.addHandler(handler)

    APP_LOGGER.setLevel(logging.INFO)
    APP_LOGGER.propagate = False


def set_log_level(level: str) -> str:
    normalized = level.strip().upper()
    if normalized not in LOG_LEVELS:
        raise ValueError(f"Livello di log non supportato: {level}")
    APP_LOGGER.setLevel(getattr(logging, normalized))
    return normalized


def get_log_level() -> str:
    return logging.getLevelName(APP_LOGGER.getEffectiveLevel())


def log_uncaught_exception(
    exception_type: type[BaseException],
    exception: BaseException,
    traceback: TracebackType | None,
) -> None:
    if issubclass(exception_type, KeyboardInterrupt):
        sys.__excepthook__(exception_type, exception, traceback)
        return
    APP_LOGGER.critical(
        "Eccezione non gestita",
        exc_info=(exception_type, exception, traceback),
    )


def install_exception_logging() -> None:
    sys.excepthook = log_uncaught_exception


configure_logging()
install_exception_logging()
logger = logging.getLogger("igir_gui")
