# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The agent: a model that works on a project step by step with tools.

The names below load when first used: a part that needs one small module, such as the events,
does not load the engine and its tools with it, so the desktop window opens sooner.
"""

from importlib import import_module
from typing import Any

_WHERE = {
    "Agent": "anka.agent.engine",
    "TurnReport": "anka.agent.engine",
    "AgentEvents": "anka.agent.events",
    "Approval": "anka.agent.events",
    "Decision": "anka.agent.events",
    "Toolbox": "anka.agent.tools",
    "ToolOutcome": "anka.agent.tools",
}

__all__ = list(_WHERE)


def __getattr__(name: str) -> Any:
    if name not in _WHERE:
        raise AttributeError(name)
    value = getattr(import_module(_WHERE[name]), name)
    globals()[name] = value
    return value
