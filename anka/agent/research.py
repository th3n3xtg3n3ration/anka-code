# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Helpers that look into questions side by side, each in a conversation of its own.

What they read stays with them; the agent gets only their answers. That keeps
its context small, and independent questions do not wait for each other.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Union

from anka.agent.events import AgentEvents

MAX_QUESTIONS = 4
MAX_HELPER_STEPS = 30
HELPER_TOOLS = ("list_files", "read_file", "search", "code_map")
RESEARCH_SPEC: Dict[str, Any] = {
    "name": "research",
    "description": "Let helpers look into independent questions about this project at the same "
    "time, and return their answers. Use it when finding out means reading many files, for example "
    "how several parts work or where something is used. Helpers can only search and read; they "
    "know nothing about this conversation, so each question must be complete. For a single "
    "lookup, search yourself.",
    "parameters": {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "items": {"type": "string"},
                "description": f"One to {MAX_QUESTIONS} complete questions",
            }
        },
        "required": ["questions"],
    },
}


class HelperEvents(AgentEvents):
    """Show what a helper looks at; everything else about it stays quiet."""

    def __init__(self, number: Union[int, str], show: Callable[[str], None]) -> None:
        self.number = number
        self.show = show

    def tool_started(self, name: str, args: Dict[str, Any]) -> None:
        subject = (
            args.get("path")
            or args.get("pattern")
            or args.get("symbol")
            or args.get("command")
            or ""
        )
        self.show(f"{self.number} · {name.replace('_', ' ')} {subject}\n")


def read_questions(value: Any) -> List[str]:
    """Models sometimes send one question as plain text."""
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [text for item in items if (text := str(item).strip())]
