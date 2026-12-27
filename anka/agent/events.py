# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What the agent tells its surroundings, and what it asks them."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from anka.execution.changes import FileChange


@dataclass
class Approval:
    """Something the user has to allow first."""

    kind: str  # Such as "edit", "command", "fetch", or "note"
    title: str
    detail: str = ""
    change: Optional[FileChange] = None
    # What "always" would allow from now on; empty when it cannot be remembered.
    rule: str = ""
    # The rule of the user or the project that wants this question each time.
    asked_by: str = ""
    # Only the user answers these: a deletion, a command outside the sandbox, a program, a tool
    # of another program, a click on a page, a note that stays. A hook of the user may refuse them, never allow them.
    needs_user: bool = False
    # Where the thing runs, when that is not the default of its kind; shown in its place.
    where: str = ""
    # Whether "always" may be kept at all: not for what cannot be taken back.
    remember: bool = True
    # The folder of the file, when "always in this folder" may be offered; empty otherwise.
    folder: str = ""
    # The rule for "for a few hours, every command in the sandbox", when it may be offered.
    wide: str = ""
    # Several files of one step, asked together; each is shown, the answer covers them all.
    changes: List[FileChange] = field(default_factory=list)


@dataclass
class Decision:
    """The user's answer."""

    allowed: bool
    always: bool = False
    # How long "always" lasts: "" for good, "hour", "day", or "chat" for this run of Anka.
    span: str = ""
    # The user said yes for every file in the folder of the request, from now on.
    folder: bool = False
    # The user said yes for a few hours to every command in the sandbox.
    wide: bool = False
    # Why the user said no, in their own words; the work goes on with it.
    reason: str = ""
    # "Ask about each file": the step is not allowed as a whole; each file is asked on its own.
    each: bool = False


class AgentEvents:
    """Hooks for a user interface. Without one nothing gets approved."""

    def stream(self, kind: str, fragment: str) -> None:
        """Model output as it arrives; see ``GatewayRequest.on_stream``."""

    def message(self, text: str) -> None:
        """A finished piece of text for the user."""

    def tool_started(self, name: str, args: Dict[str, Any]) -> None:
        """A tool begins to run."""

    def tool_output(self, fragment: str) -> None:
        """Live output of the running command."""

    def tool_finished(self, name: str, args: Dict[str, Any], outcome: Any) -> None:
        """A tool returned its ``ToolOutcome``."""

    def plan(self, steps: Sequence[Dict[str, str]]) -> None:
        """The agent's task list changed; each step has "step" and "status"."""

    def working(self, label: str) -> None:
        """What happens now, when it is neither the model nor a tool."""

    def free_wait(self, back_at: Optional[float]) -> None:
        """Every free source rests until ``back_at`` (seconds since 1970); None when the wait ends."""

    def notice(self, text: str) -> None:
        """Something the user should know."""

    def tests(self, report: Any, attempt: int) -> None:
        """The project's tests ran against the change."""

    def proof(self, proven: bool) -> None:
        """Whether the changed tests fail without the change to the code."""

    def kept_tests(self, results: Sequence[Any]) -> None:
        """The kept page tests of the project came to these results at the end of a turn."""

    def site_check(self, result: Dict[str, Any]) -> None:
        """The site check after a change: its head line, its problems and pictures, as data."""

    def untested(self, places: str) -> None:
        """New lines that no test runs, such as "a.py:3, 7-9"."""

    def untested_result(self, found: Dict[str, List[int]]) -> None:
        """The result of looking for untested lines, empty when every new line has a test."""

    async def approve(self, request: Approval) -> Decision:
        """Ask for permission."""
        return Decision(allowed=False)

    async def ask(self, question: str, options: Sequence[str]) -> Optional[str]:
        """Put the agent's question to the user; None means no answer."""
        return None

    def take_messages(self) -> List[str]:
        """Return what the user typed while the agent was working."""
        return []
