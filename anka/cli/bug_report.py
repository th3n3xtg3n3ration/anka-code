# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A report to attach to a bug: the version, the system and Anka's own log, all redacted.

It is built on this computer and shown in full before it is written to a file. Nothing is
sent anywhere; the user attaches the file to a bug report themselves. Paths in the home folder
are shown as ~, and keys are masked by the same rules the screen uses.
"""

from __future__ import annotations

import datetime as dt
import platform
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from anka import __version__
from anka.cli import log_cmd
from anka.screen.privacy import redact
from anka.workspace import atomic_write, config_root

FOLDER = "reports"
LOG_LINES = 200


def _tidy(text: str) -> str:
    """Mask secrets and the home folder's name; the report must not show who runs it."""
    home = str(Path.home())
    out = redact(text)
    if home and len(home) > 1:
        out = out.replace(home, "~")
    return out


def build(now: Optional[dt.datetime] = None) -> str:
    """The whole report as text, with no network and no reading of settings or keys."""
    stamp = (now or dt.datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    lines: List[str] = [
        "Anka Code bug report",
        f"created: {stamp}",
        f"version: {__version__}",
        f"python: {platform.python_version()} ({sys.implementation.name})",
        f"system: {platform.system()} {platform.release()} {platform.machine()}",
        f"git: {'found' if shutil.which('git') else 'not found'}",
        "",
        "Anka's log (the last lines; no requests, answers, file contents or keys):",
    ]
    lines += log_cmd.lines(LOG_LINES) or ["(nothing recorded yet)"]
    return "\n".join(_tidy(line) for line in lines) + "\n"


def default_path(now: Optional[dt.datetime] = None) -> Path:
    stamp = (now or dt.datetime.now()).strftime("%Y%m%d-%H%M%S")
    return config_root() / FOLDER / f"bug-report-{stamp}.txt"


def write(text: str, target: Path) -> Path:
    """Write the report; an interrupted write leaves the old file or none, never half of one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, text.encode("utf-8"))
    return target
