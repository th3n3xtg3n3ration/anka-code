# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What Anka itself recorded about its runs, in one small file for a bug report.

The file holds when each run started and ended, with its exit code, and the warnings and errors
that Anka's own parts logged. Only the messages go in, cut short and with keys masked: never the
request, the answers, file contents, arguments of commands, or tracebacks. It is kept at 1 MB,
with one older part, and only the user can read it.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import logging
import os
import platform
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterator, List, Optional

import yaml

from anka import __version__
from anka.cli.language import t
from anka.screen.privacy import clean_text, redact
from anka.workspace import config_root

NAME = "anka.log"
MAX_BYTES = 1_000_000
LINE_MAX = 300
LOGGER = "anka"
_HANDLER: Optional[logging.Handler] = None
ERROR_WORDS = ("ERROR", "CRITICAL")


class _Private(RotatingFileHandler):
    """The file is 0600, also after it has been rolled over."""

    def _open(self):  # type: ignore[override]
        handle = super()._open()
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass
        return handle

    def handleError(self, record: logging.LogRecord) -> None:
        """Say nothing: on Windows another Anka that has the file open stops its renaming."""


class _Terse(logging.Formatter):
    """Time, level and the message only: no traceback, no record of the arguments."""

    def format(self, record: logging.LogRecord) -> str:
        message = clean_text(redact(record.getMessage()), LINE_MAX).replace("\n", " ")
        stamp = dt.datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")
        return f"{stamp} {record.levelname} {record.name.removeprefix('anka.')} {message}"


def path() -> Path:
    return config_root() / NAME


# The words of the setting log_detail, and the level each one writes.
DETAIL = {"errors": logging.ERROR, "warnings": logging.WARNING, "info": logging.INFO}


def detail() -> int:
    """The level set by log_detail in the user's own settings file; warnings when unset or wrong."""
    try:
        with open(config_root() / "anka.yaml", "r", encoding="utf-8") as handle:
            words = (yaml.safe_load(handle) or {}).get("log_detail")
    except (OSError, UnicodeDecodeError, yaml.YAMLError, AttributeError):
        return logging.WARNING  # A broken file is reported by the settings themselves.
    return DETAIL.get(words, logging.WARNING) if isinstance(words, str) else logging.WARNING


def install() -> None:
    """Write Anka's own warnings and errors to the file, or more with log_detail; once per process."""
    global _HANDLER
    if _HANDLER is not None:
        return
    target = path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            os.close(os.open(target, os.O_CREAT | os.O_WRONLY, 0o600))
        handler = _Private(target, maxBytes=MAX_BYTES, backupCount=1, encoding="utf-8")
    except OSError:
        return  # A record is not worth stopping a run for.
    level = detail()
    handler.setLevel(level)
    handler.setFormatter(_Terse())
    logger = logging.getLogger(LOGGER)
    logger.addHandler(handler)
    if logging.lastResort is not None:  # With a handler of ours Python would show them no more.
        logger.addHandler(logging.lastResort)
    logger.setLevel(min(logger.level or logging.WARNING, level))
    _HANDLER = handler


def uninstall() -> None:
    """Take the file handler off again; tests use it, a run does not need it."""
    global _HANDLER
    if _HANDLER is not None:
        logging.getLogger(LOGGER).removeHandler(_HANDLER)
        logging.getLogger(LOGGER).removeHandler(logging.lastResort)
        _HANDLER.close()
        _HANDLER = None


def note(text: str, level: int = logging.INFO) -> None:
    """One line of Anka's own record of a run; a write that fails is not an error of the run."""
    if _HANDLER is None:
        return
    record = logging.LogRecord(LOGGER, level, __file__, 0, clean_text(text, LINE_MAX), (), None)
    _HANDLER.handle(record)


@contextlib.contextmanager
def run() -> Iterator[None]:
    """Around a whole `anka` run: its start and its end with the exit code."""
    install()
    note(f"start anka {__version__} on {platform.system()} {platform.python_version()}")
    code = 0
    try:
        yield
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        raise
    except BaseException as exc:
        code = 1
        note(f"stopped by {type(exc).__name__}", logging.ERROR)
        raise
    finally:
        note(f"end with code {code}", logging.ERROR if code else logging.INFO)


def _files() -> List[Path]:
    base = path()
    return [p for p in (base.with_name(NAME + ".1"), base) if p.is_file()]


def lines(count: int = 50, errors: bool = False) -> List[str]:
    """The last ``count`` lines of the record, or only those that are errors."""
    found: List[str] = []
    for file in _files():
        try:
            found += file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
    if errors:
        found = [line for line in found if _is_error(line)]
    return found[-count:]


def _is_error(line: str) -> bool:
    # A run that ended with a code other than 0 is logged as an error too; see run().
    return any(f" {word} " in line for word in ERROR_WORDS)


def empty_text(errors: bool = False) -> str:
    if errors:
        return t("No error is recorded in {path}", path=path())
    return t("Anka has recorded nothing yet in {path}", path=path())
