"""Sub-agents: one focused task each, in a conversation of its own.

A "read" sub-agent only searches and reads, and returns a summary. A "write"
sub-agent works on a copy of the project and returns its summary and the diff of
what it changed; nothing is applied, so the parent makes the same edits itself and
the user's approval applies them. Sub-agents cannot start sub-agents, and they keep
the parent's permission rules: they never get more than the parent has.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence

from anka.agent.research import HELPER_TOOLS
from anka.execution.changes import FileChange

MAX_SUBAGENTS_PER_TURN = 3
MAX_SUBAGENT_STEPS = 30
SUBAGENT_SECONDS = 300.0
# What the parent reads of a sub-agent's answer; the rest is left out, and said so.
MAX_REPORT_CHARS = 4_000
MAX_DIFF_CHARS = 8_000
MAX_TASK_CHARS = 200
MODES = ("read", "write")
READ_TOOLS = HELPER_TOOLS
WRITE_TOOLS = (
    "list_files",
    "read_file",
    "search",
    "code_map",
    "edit_file",
    "write_file",
    "delete_file",
    "rename_symbol",
)

DELEGATE_SPEC: Dict[str, Any] = {
    "name": "delegate",
    "description": "Give one focused task to a sub-agent and get its report back. It knows nothing "
    'about this conversation, so the task must be complete. mode "read": it only searches and '
    'reads, and returns a summary. mode "write": it works on a copy of the project and returns '
    "a summary and the diff of its changes; NOTHING is applied automatically, so make the same "
    "edits yourself with edit_file or write_file when they are right, and the user approves them. "
    f"At most {MAX_SUBAGENTS_PER_TURN} sub-agents per request.",
    "parameters": {
        "type": "object",
        "properties": {
            "task": {"type": "string", "description": "What to do, with all it must know"},
            "mode": {"type": "string", "enum": list(MODES), "description": "read or write"},
        },
        "required": ["task", "mode"],
    },
}


@dataclass
class SubAgent:
    """One sub-agent of this session, as ``/agents`` shows it."""

    number: int
    mode: str
    task: str
    # "running", "done", "failed", "timed out", or "budget" when the budget ran out.
    status: str = "running"
    changed: List[str] = field(default_factory=list)


class SubAgentLedger:
    """The sub-agents of one session, and how many started in the current request."""

    def __init__(self) -> None:
        self.items: List[SubAgent] = []
        self._this_request = 0

    def begin_request(self) -> None:
        self._this_request = 0

    def has_room(self) -> bool:
        return self._this_request < MAX_SUBAGENTS_PER_TURN

    def left_this_request(self) -> int:
        return MAX_SUBAGENTS_PER_TURN - self._this_request

    def start(self, mode: str, task: str) -> SubAgent:
        self._this_request += 1
        shown = " ".join(task.split())[:MAX_TASK_CHARS]
        item = SubAgent(len(self.items) + 1, mode, shown)
        self.items.append(item)
        return item

    def clear(self) -> None:
        self.items = []
        self._this_request = 0


def clip(text: str, limit: int) -> str:
    """Keep the start of a long text and say how much was left out."""
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n[... {len(text) - limit} characters left out ...]"


def diff_of(changes: Sequence[FileChange]) -> str:
    """Unified diffs of all changes, cut to a size the parent can read."""
    parts: List[str] = []
    for change in changes:
        if change.is_binary:
            parts.append(f"Binary file {change.path} changed\n")
            continue
        parts.append(
            "".join(
                difflib.unified_diff(
                    change.original.splitlines(keepends=True),
                    change.content.splitlines(keepends=True),
                    fromfile=f"a/{change.path}",
                    tofile=f"b/{change.path}",
                )
            )
        )
    return clip("".join(parts), MAX_DIFF_CHARS)
