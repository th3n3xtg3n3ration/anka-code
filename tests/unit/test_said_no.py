# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""After a refused change the console says that nothing changed, and only when that is true."""

from io import StringIO

import pytest
from rich.console import Console

from anka.agent.tools import ToolOutcome
from anka.cli.ui.agent_view import AgentView

SAID = "Nothing was changed: you said no."


@pytest.mark.parametrize(
    "steps, said",
    [
        ([("edit_file", {"path": "a.py"}, True)], True),
        ([("edit_file", {"path": "a.py"}, True), ("run_command", {"command": "x"}, False)], False),
        ([("run_command", {"command": "x"}, True)], False),
        ([("read_file", {"path": "a.py"}, False)], False),
    ],
)
def test_the_line_after_a_refusal(steps, said):
    console = Console(file=StringIO(), width=100, color_system=None)
    view = AgentView(console, None)
    for name, args, declined in steps:
        view.tool_finished(name, args, ToolOutcome("text", declined=declined))
    view.end()
    assert (SAID in console.file.getvalue()) is said
