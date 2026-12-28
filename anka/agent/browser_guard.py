# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A helper process that ends a page's browser, and removes its profile, when Anka is gone.

Anka holds the write end of a pipe to this helper. The helper reads until the pipe closes: that
is when Anka ends, normally or by a crash or kill -9. Then it ends the browser (its process group
on macOS and Linux, its process tree on Windows) and removes the temporary profile, which holds
the cookies and passwords of the page. The helper runs apart from Anka's own process group, so a
Ctrl+C or a kill of the group does not end it before it has done its work.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import List

WINDOWS = os.name == "nt"
# Runs with -I and no import of Anka: it has to start fast and work when Anka's code is broken.
SCRIPT = r"""
import os, shutil, subprocess, sys, time
pid, folder = int(sys.argv[1]), sys.argv[2]
sys.stdin.read()  # Returns at the end of the file: Anka has closed the pipe, or it is gone.
if os.name == "nt":
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)
else:
    import signal
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
for _ in range(40):
    try:
        shutil.rmtree(folder)
        break
    except FileNotFoundError:
        break
    except OSError:
        time.sleep(0.25)
"""


def command(pid: int, folder: str) -> List[str]:
    return [sys.executable, "-I", "-c", SCRIPT, str(pid), folder]


def _detached() -> dict:
    if WINDOWS:
        # A new process group and no window: the helper must not share a console with Anka.
        return {"creationflags": 0x00000200 | 0x08000000}
    return {"start_new_session": True}


class Guard:
    """The helper's pipe. Closing it is the signal that the browser may end now."""

    def __init__(self, pid: int, folder: str) -> None:
        self.process = subprocess.Popen(
            command(pid, folder),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **_detached(),
        )

    def release(self, wait: float = 15.0) -> None:
        """Let the helper finish: it ends the browser (if still running) and removes the profile."""
        if self.process.stdin is not None:
            try:
                self.process.stdin.close()
            except OSError:
                pass
        try:
            self.process.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def start(pid: int, folder: str) -> Guard:
    return Guard(pid, folder)
