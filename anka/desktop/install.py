# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Put pywebview, which draws the window of Anka Desktop, next to Anka itself."""

from __future__ import annotations

import importlib
import importlib.util
import shutil
import subprocess
import sys
from typing import List

NEEDS = "pywebview>=5,<7"
MAX_SECONDS = 600


def installed() -> bool:
    try:
        return importlib.util.find_spec("webview") is not None
    except (ImportError, ValueError):  # Taken out on purpose, as tests do.
        return False


def install_command() -> List[str]:
    """The command that installs it into the environment Anka runs in, whoever made that."""
    if importlib.util.find_spec("pip") is None and (uv := shutil.which("uv")):
        return [uv, "pip", "install", "--python", sys.executable, NEEDS]
    return [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", NEEDS]


def install() -> str:
    """Install it; return what went wrong, or nothing."""
    try:
        done = subprocess.run(
            install_command(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=MAX_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    importlib.invalidate_caches()
    if done.returncode == 0 and installed():
        return ""
    lines = (done.stderr or done.stdout).strip().splitlines()
    return lines[-1][:300] if lines else f"code {done.returncode}"
