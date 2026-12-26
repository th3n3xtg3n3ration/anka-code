# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka Code. Writes code. Runs the tests. Fixes what broke."""

__version__ = "0.31.0"

import os

if os.name == "nt":
    # Windows looks for a program in the current folder first. That folder is the project,
    # which may come from a stranger and hold a git.exe of its own.
    os.environ.setdefault("NoDefaultCurrentDirectoryInExePath", "1")
