"""Logging: one file, ``%LOCALAPPDATA%\\ClashAutoLoot\\actions.log``.

It holds what the bot did, step by step (the status-bar messages, through
:func:`get_actions_logger`), and the errors every module reports through
:func:`setup_logger`, with their tracebacks. Every logger writes through the same
rotating handler: two handlers on one file would fight over the rename when it rotates.
"""

import logging
import sys
from logging.handlers import RotatingFileHandler
from typing import Optional

ACTIONS_LOGGER_NAME = "Actions"

_DATEFMT = "%Y-%m-%d %H:%M:%S"
_file_handler: Optional[logging.Handler] = None


class _LogFormatter(logging.Formatter):
    """Action lines read as plain steps; module lines also name the module that logged them."""

    _action = logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", _DATEFMT)
    _module = logging.Formatter("%(asctime)s  %(levelname)-7s  [%(name)s] %(message)s", _DATEFMT)

    def format(self, record: logging.LogRecord) -> str:
        fmt = self._action if record.name == ACTIONS_LOGGER_NAME else self._module
        return fmt.format(record)


def _shared_file_handler() -> logging.Handler:
    global _file_handler
    if _file_handler is None:
        from app.utils.common import get_actions_log_path

        try:
            # Max size 5MB, keep 3 backups
            handler: logging.Handler = RotatingFileHandler(
                str(get_actions_log_path()),
                mode="a",
                encoding="utf-8",
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
            )
        except Exception as e:
            print(f"Failed to set up file logging: {e}")
            handler = logging.NullHandler()
        handler.setFormatter(_LogFormatter())
        _file_handler = handler
    return _file_handler


def get_actions_logger() -> logging.Logger:
    """Logger for what the bot does: status-bar messages and run start/finish markers."""
    logger = logging.getLogger(ACTIONS_LOGGER_NAME)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(_shared_file_handler())
    return logger


def setup_logger(name: str = "AutoLoot", level: int = logging.ERROR) -> logging.Logger:
    """Module logger: errors go to the console and to ``actions.log``."""
    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Prevent adding multiple handlers if logger is already configured
    if logger.hasHandlers():
        return logger

    # sys.stdout is None in the windowed .exe; there is nowhere to print then.
    if sys.stdout is not None:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(_LogFormatter())
        logger.addHandler(console_handler)

    logger.addHandler(_shared_file_handler())
    return logger
