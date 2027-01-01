# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka CLI Presentation & UX Package

The names below load when first used, so a part that needs one small module (the desktop window
reads anka.cli.ui.style) does not load the whole terminal interface with it.
"""

from importlib import import_module
from typing import Any

_WHERE = {
    "PlanRenderer": "anka.cli.ui.plan",
    "ApprovalManager": "anka.cli.ui.approval",
    "ComposerState": "anka.cli.ui.composer",
    "InteractionMode": "anka.cli.ui.composer",
    "TerminalComposer": "anka.cli.ui.composer",
    "RunGuidanceRenderer": "anka.cli.ui.run",
}

__all__ = list(_WHERE)


def __getattr__(name: str) -> Any:
    if name not in _WHERE:
        raise AttributeError(name)
    value = getattr(import_module(_WHERE[name]), name)
    globals()[name] = value
    return value
