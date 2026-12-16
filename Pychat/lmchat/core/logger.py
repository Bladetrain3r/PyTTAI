"""Structured diagnostic logging for PyTTAI."""

import json
import logging
import logging.handlers
import re
import time
from pathlib import Path
from typing import Optional

from .models import CommandResult

LOGGER_NAME = "pyttai"
_SAFE_FIELD = re.compile(r"^[A-Za-z0-9_.:/-]+$")
_MAX_RESULT_MESSAGE = 240


def get_logger() -> logging.Logger:
    """Return the application logger without enabling stderr fallback output."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.propagate = False
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    return logger


def configure_logger(config=None, app_dir: Optional[Path] = None) -> logging.Logger:
    """Configure the diagnostic logger to write to a file or syslog."""
    config = config if isinstance(config, dict) else {}
    logger = get_logger()
    level_name = str(config.get("level", "INFO")).upper()
    level = logging.getLevelName(level_name)
    if not isinstance(level, int):
        level = logging.INFO
    logger.setLevel(level)

    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()

    destination = str(config.get("destination") or "file")
    if destination.lower() == "syslog":
        handler = logging.handlers.SysLogHandler(
            address=config.get("syslog_address", "/dev/log"))
    else:
        if destination.lower() == "file":
            path = config.get("path")
            log_path = Path(path).expanduser() if path else (
                Path(app_dir or Path.home() / ".pyttai") / "pyttai.log")
        else:
            log_path = Path(destination).expanduser()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_path, encoding="utf-8")

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s pyttai: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%SZ")
    formatter.converter = time.gmtime
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return logger


def _field(value) -> str:
    if value is None:
        return "-"
    text = str(value)
    if _SAFE_FIELD.fullmatch(text):
        return text
    return json.dumps(text, ensure_ascii=False)


def log_event(logger: logging.Logger, level: int, event: str, **fields) -> None:
    """Write a flat, key=value diagnostic event."""
    values = [f"event={_field(event)}"]
    values.extend(f"{key}={_field(value)}" for key, value in fields.items())
    logger.log(level, " ".join(values))


def log_result(result: CommandResult, logger: Optional[logging.Logger] = None) -> None:
    """Log the state and a bounded message from a command result."""
    logger = logger or get_logger()
    if not result.success:
        status, level, message = "ERROR", logging.ERROR, result.error
    elif result.is_nothing:
        status, level, message = "NOTHING", logging.INFO, result.content
    else:
        status, level, message = "SUCCESS", logging.DEBUG, result.content

    if not isinstance(message, str):
        message = json.dumps(message, ensure_ascii=False, default=str)
    if len(message) > _MAX_RESULT_MESSAGE:
        message = message[:_MAX_RESULT_MESSAGE - 1] + "…"

    logger.log(
        level,
        "status=%s code=%s fmt=%s msg=%s",
        status,
        _field(result.code),
        _field(result.format.value),
        json.dumps(message, ensure_ascii=False),
    )
