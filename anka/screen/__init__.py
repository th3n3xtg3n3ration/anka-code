# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Screen: a read-only local panel that shows what Anka is doing.

The names are loaded on first use, so the console can write its live files
without starting the web server.
"""

from typing import Any

__all__ = ["ScreenData", "ScreenServer", "run_screen"]


def __getattr__(name: str) -> Any:
    if name == "ScreenData":
        from anka.screen.data import ScreenData

        return ScreenData
    if name in ("ScreenServer", "run_screen"):
        from anka.screen import server

        return getattr(server, name)
    raise AttributeError(f"module 'anka.screen' has no attribute {name!r}")
